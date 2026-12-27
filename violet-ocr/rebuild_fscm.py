"""Build an additive FSCM update using the existing v2 dialogue merge rules."""

import argparse
import hashlib
import json
import mmap
import os
import shutil
import struct
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from adjust_raw_dialogues import adjust_work

ROOT = Path(__file__).resolve().parent
SEARCH = ROOT.parent / "violet-message-search"
HEADER = struct.Struct("<8sIIQQ")
# Article ID, page, text offset, length, raw offset/length, confidence and box.
RECORD = struct.Struct("<IIQIQI20s")


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_index(path):
    """Fingerprint each work independently of its position in the text arena."""
    works = {}
    with (
        path.open("rb") as stream,
        mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data,
    ):
        if len(data) < HEADER.size:
            raise ValueError("Truncated FSCM header")
        magic, version, flags, count, size = HEADER.unpack_from(data)
        start = HEADER.size + count * RECORD.size
        if (magic, version, flags) != (b"FSCMMSG1", 1, 0) or start + size != len(data):
            raise ValueError("Expected a complete FSCM v1 index without raw text")
        previous, rows, digest = None, 0, hashlib.sha256()
        offset = 0
        for pos in range(HEADER.size, start, RECORD.size):
            key, page, begin, length, raw, raw_len, scores = RECORD.unpack_from(
                data, pos
            )
            if not length or begin != offset or begin + length > size or raw or raw_len:
                raise ValueError(f"Invalid text range at record offset {pos}")
            if key != previous:
                if previous is not None:
                    works[previous] = (rows, digest.digest())
                if key in works:
                    raise ValueError(f"Noncontiguous records for {key}")
                previous, rows, digest = key, 0, hashlib.sha256()
            # Ignore only absolute offsets. Include the page, text boundaries,
            # normalized message bytes, confidence and all four coordinates.
            digest.update(struct.pack("<II", page, length))
            digest.update(scores)
            digest.update(data[start + begin : start + begin + length])
            offset += length
            rows += 1
        if previous is not None:
            works[previous] = (rows, digest.digest())
        if offset != size:
            raise ValueError("Unreferenced FSCM text")
    return works


def stage_works(raw_dir, merged_dir, stage, previous):
    # The OCR writer atomically renames completed JSON files. Freeze the list
    # once so workers can continue publishing while the compressor is running.
    sources = sorted(raw_dir.glob("*.json"))
    ids = {int(p.stem) for p in sources if p.stem.isascii() and p.stem.isdigit()}
    if not ids or len(ids) != len(sources) or not previous.keys() <= ids:
        raise ValueError(
            "Expected unique numeric JSON files covering all indexed works"
        )
    expected = {key: entry[0] for key, entry in previous.items()}
    for source in sources:
        key = int(source.stem)
        target = stage / source.name
        merged = merged_dir / source.name
        if key in previous and merged.is_file():
            try:
                os.link(merged, target)
            except OSError:
                shutil.copyfile(merged, target)
            continue
        doc = json.loads(source.read_bytes())
        pages = doc["pages"]
        if (
            str(doc["articleId"]) != source.stem
            or len(pages) != doc["totalPages"]
            or any(p["page"] != i for i, p in enumerate(pages, 1))
        ):
            raise ValueError(f"Inconsistent OCR result for {source.name}")
        adjusted = adjust_work(doc)
        rows = sum(
            bool(line["text"].strip())
            for p in adjusted["pages"]
            for line in p["dialogues"]
        )
        if key not in previous and rows:
            expected[key] = rows
        target.write_text(json.dumps(adjusted, ensure_ascii=False), encoding="utf8")
    return expected


def rebuild(raw_dir, merged_dir, output, compressor, *, publish=False):
    if output.is_symlink() or output.suffix != ".fscm":
        raise ValueError("Use a local .fscm file as the output")
    if not compressor.is_file():
        raise FileNotFoundError(f"Build raw-compress first: {compressor}")
    original = checksum(output) if output.exists() else None
    previous = inspect_index(output) if original else {}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".rebuild-") as tmp:
        stage = Path(tmp) / "input"
        stage.mkdir()
        expected = stage_works(raw_dir, merged_dir, stage, previous)
        if not expected:
            raise ValueError("No searchable dialogues")
        subprocess.run(
            [
                str(compressor.resolve()),
                "--raw-dir",
                str(stage),
                "--output-dir",
                tmp,
                "--splits",
                "1",
            ],
            check=True,
        )
        candidate = Path(tmp) / "merged-0.fscm"
        current = inspect_index(candidate)
        if any(current.get(key) != value for key, value in previous.items()):
            raise ValueError("Rebuild changed or lost previously indexed dialogues")
        if {key: value[0] for key, value in current.items()} != expected:
            raise ValueError(
                "Rebuild does not match the expected work and dialogue counts"
            )
        digest = checksum(candidate)
        summary = dict(
            works=len(current),
            added=len(current) - len(previous),
            dialogues=sum(expected.values()),
            sha256=digest,
            published=False,
        )
        if not publish or digest == original:
            return summary
        if original:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            backup = output.with_suffix(f".before-{stamp}.fscm")
            temp_backup = Path(tmp) / "backup.tmp"
            with output.open("rb") as src, temp_backup.open("xb") as dst:
                shutil.copyfileobj(src, dst, 4 * 1024 * 1024)
                dst.flush()
                os.fsync(dst.fileno())
            if checksum(temp_backup) != original or checksum(output) != original:
                raise RuntimeError(
                    "Index changed during rebuild or backup failed verification"
                )
            if backup.exists():
                raise FileExistsError(backup)
            temp_backup.rename(backup)
            summary["backup"] = str(backup)
        elif output.exists():
            raise FileExistsError("Another process created the index during the build")
        os.replace(candidate, output)
        summary["published"] = True
        return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "raw")
    parser.add_argument("--merged-dir", type=Path)
    parser.add_argument("--output", type=Path, default=SEARCH / "data/merged-0.fscm")
    exe = "raw-compress.exe" if os.name == "nt" else "raw-compress"
    parser.add_argument(
        "--compressor", type=Path, default=SEARCH / "target/release" / exe
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Back up and replace the index after validation (default: check only)",
    )
    args = parser.parse_args()
    result = rebuild(
        args.raw_dir,
        args.merged_dir or args.raw_dir.parent / "raw-merged-v2",
        args.output,
        args.compressor,
        publish=args.publish,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
