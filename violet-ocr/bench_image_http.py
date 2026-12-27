"""Compare image protocols on disjoint pages of three pending OCR works."""

import argparse
import json
import random
import subprocess
import threading
import time
from collections import Counter, defaultdict
from contextlib import ExitStack
from pathlib import Path

from ocr_batch import Batch, ROOT, turbo


ORDER = ("1.1", "2", "3", "2", "3", "1.1", "3", "1.1", "2")
PROTOCOL = {"1.1": "HTTP/1.1", "2": "HTTP/2.0", "3": "HTTP/3.0"}


def partition(offers, plans):
    """Balance origin and work across rounds, never fetch an image twice."""
    buckets = [{k: [] for k in plans} for _ in ORDER]
    rng = random.Random(42)
    offset = 0
    seen = set()
    for key, plan in plans.items():
        groups = defaultdict(list)
        for n in plan.needed:
            image = plan.keys[n - 1]
            if image in seen:
                raise ValueError("Choose works without overlapping uncached images")
            seen.add(image)
            groups[offers[key]["Hosts"][n - 1]].append(n)
        if len(plan.needed) < len(ORDER):
            raise ValueError(f"Too few uncached images for {key}")
        for group in groups.values():
            rng.shuffle(group)
            for n in group:
                buckets[offset % len(ORDER)][key].append(n)
                offset += 1
    return buckets


def send(proc, line):
    print(line, file=proc.stdin, flush=True)


def receive(proc, key):
    data = json.loads(proc.stdout.readline())
    if data["ID"] != key or data.get("Error"):
        raise RuntimeError(f"{key}: {data.get('Error') or 'wrong ID'}")
    return data


def compare(batch, args, stack, completed_rounds=0):
    workers = {}
    offers = {}
    rounds = []
    summary = defaultdict(Counter)
    path = batch.folder / "image-http.jsonl"
    for index, version in enumerate(ORDER):
        if index < completed_rounds:
            continue
        if (batch.folder / "STOP").exists():
            return "paused"
        args.image_http = version
        if version not in workers:
            workers[version] = {
                k: stack.enter_context(
                    subprocess.Popen(
                        [
                            str(args.exe),
                            "-stream",
                            "-page-plan",
                            "-image-http",
                            version,
                            "-tmp-dir",
                            str(batch.images),
                            "-file-workers",
                            "2",
                            "-file-retries",
                            str(args.file_retries),
                            "-max-pages",
                            "0",
                            "-spacing",
                            f"{args.spacing_ms}ms",
                        ],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        encoding="utf8",
                    )
                )
                for k in args.ids
            }
        clients = workers[version]
        for k, proc in clients.items():
            send(proc, k)
        for k, proc in clients.items():
            data = receive(proc, k)
            if len(data["Keys"]) != batch.counts[k] or data != offers.setdefault(
                k, data
            ):
                raise RuntimeError(f"Image list or host assignment changed for {k}")
        if not rounds:
            batch.plans = {k: batch.cache.plan(v["Keys"]) for k, v in offers.items()}
            rounds = partition(offers, batch.plans)
            for k in args.ids:
                have = {
                    p.name
                    for p in (batch.images / k).iterdir()
                    if p.name != ".batch-owned"
                }
                expected = {
                    f"{n:04d}." + batch.plans[k].keys[n - 1].split(".")[-1]
                    for group in rounds[:completed_rounds]
                    for n in group[k]
                }
                if have != expected:
                    raise RuntimeError(f"Unexpected prior files for {k}")
        pages = rounds[index]
        if (batch.folder / "STOP").exists():
            return "paused"
        # Start the three slots together after all metadata has arrived.
        start = time.perf_counter()
        for k, proc in clients.items():
            send(proc, json.dumps({"ID": k, "Pages": sorted(pages[k])}))
        results = {k: receive(proc, k) for k, proc in clients.items()}
        seconds = time.perf_counter() - start
        counts = Counter(seconds=seconds)
        delayed = False
        for k, result in results.items():
            net = result["Network"]
            if result["Files"] != len(pages[k]) or set(net["protocols"]) != {
                PROTOCOL[version]
            }:
                raise RuntimeError(f"Wrong file count or protocol for {k}")
            counts.update(net["status"])
            counts.update(
                files=result["Files"],
                bytes=result["Bytes"],
                headers_ms=net["header_ms_by_status"].get("200", 0),
            )
            delayed |= bool(net["retry_after_count"] or net["status"].get("429"))
        summary[version].update(counts)
        row = dict(
            round=index + 1,
            version=version,
            time=time.time(),
            spacing_ms=args.spacing_ms,
            seconds=seconds,
            results=results,
        )
        with path.open("a", encoding="utf8") as log:
            print(json.dumps(row), file=log)
        print("round", index + 1, version, dict(counts), flush=True)
        if delayed:
            raise RuntimeError("Server requested a delay, stopping benchmark")
    for v, counts in summary.items():
        print(
            "summary",
            v,
            dict(counts),
            "pages/s",
            round(counts["files"] / counts["seconds"], 3),
            flush=True,
        )
    for k in args.ids:
        plan = batch.plans[k]
        if not batch.complete(batch.images / k, k, plan):
            raise RuntimeError(f"Incomplete download for {k}")
        batch.event(k, "download", cached=len(plan.cached), duplicates=len(plan.copies))
        with batch.progress.lock:
            batch.active.pop(k)
    return "downloaded"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("ids", nargs=3)
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:18000")
    parser.add_argument("--page-cache", required=True)
    parser.add_argument("--spacing-ms", type=int, default=310)
    parser.set_defaults(
        workers=12,
        file_retries=9,
        stream=True,
        download_workers=3,
        file_workers=2,
        clean=True,
    )
    args = parser.parse_args()
    if (args.folder / "STOP").exists():
        return
    state = json.loads((args.folder / "state.json").read_text())
    if state["phase"] not in ("paused", "finished") or len(set(args.ids)) != 3:
        parser.error("Need an idle batch and three distinct pending works")
    batch = Batch(args)
    args.exe = args.exe or batch.downloader
    for k in args.ids:
        if k not in batch.counts or any(
            p.exists()
            for p in (ROOT / "raw" / (k + ".json"), batch.images / k, ROOT / "tmp" / k)
        ):
            parser.error(f"Not a fresh work: {k}")
    if not turbo["server_ready"](args.url):
        parser.error("OCR server is unavailable")
    for k in args.ids:
        (batch.images / k).mkdir(parents=True)
        (batch.images / k / ".batch-owned").touch()
    batch.active = dict.fromkeys(args.ids, time.time())
    batch.phase = "bench"
    heartbeat = threading.Thread(target=batch.heartbeat)
    heartbeat.start()
    try:
        with ExitStack() as stack:
            status = compare(batch, args, stack)
        if status == "downloaded":
            for k in args.ids:
                if (args.folder / "STOP").exists():
                    break
                if not batch.recognize(k, batch.images / k):
                    raise RuntimeError(f"OCR failed for {k}")
        batch.phase = "paused"
    except BaseException:
        batch.phase = "error"
        raise
    finally:
        batch.stop.set()
        heartbeat.join()


if __name__ == "__main__":
    main()
