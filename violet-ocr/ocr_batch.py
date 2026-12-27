"""Process a fixed manifest, with bounded parallel downloads and a read-only dashboard."""

import argparse
import json
import os
import runpy
import shutil
import subprocess
import threading
import time
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

import fast_dl_runner
import ocr_common
from page_cache import PageCache
import work_plan

ROOT = Path(__file__).resolve().parent
turbo = runpy.run_path(str(ROOT / "run-works-turbo.py"))


class Batch:
    def __init__(self, args):
        self.args = args
        self.folder = args.folder.resolve()
        self.counts = json.loads((self.folder / "counts.json").read_text())
        if not self.counts or not all(
            k.isascii() and k.isdigit() and type(v) is int and v > 0
            for k, v in self.counts.items()
        ):
            raise ValueError(
                "Expected a map of numeric work IDs to positive page counts"
            )
        self.images = self.folder / "images"
        self.downloader = self.folder / (
            "fast-dl.exe" if os.name == "nt" else "fast-dl"
        )
        self.priority = set()
        path = self.folder / "priority_ids.json"
        if not getattr(args, "sample", False) and path.is_file():
            ids = json.loads(path.read_text(encoding="utf8"))
            if not isinstance(ids, list) or not all(
                str(i).isascii() and str(i).isdigit() for i in ids
            ):
                raise ValueError("Expected an array of numeric priority IDs")
            self.priority = set(map(str, ids)).intersection(self.counts)
        redirects = self.folder / "priority_redirects.json"
        self.allowed_redirects = {}
        self.promoted = {}
        if self.priority and redirects.is_file():
            pairs = json.loads(redirects.read_text(encoding="utf8"))
            if not isinstance(pairs, dict) or not all(
                isinstance(v, list) for v in pairs.values()
            ):
                raise ValueError("Expected a map of work IDs to arrays of approved IDs")
            self.allowed_redirects = {
                key: set(map(str, targets)).intersection(self.counts)
                for key, targets in pairs.items()
            }
        self.priority_done = {
            k for k in self.priority if (ROOT / "raw" / (k + ".json")).is_file()
        }
        sample = self.folder / "bench.json"
        self.sample = []
        if sample.is_file():
            ids = json.loads(sample.read_text(encoding="utf8"))
            if not isinstance(ids, list) or not set(map(str, ids)).issubset(
                self.counts
            ):
                raise ValueError("Expected an array of known sample IDs")
            self.sample = list(dict.fromkeys(map(str, ids)))
        if getattr(args, "sample", False) and not self.sample:
            raise ValueError("--sample requires a non-empty bench.json")
        self.progress = work_plan.Progress(len(self.counts), len(self.counts))
        self.config = turbo["TurboOcrConfig"](
            args.url, "pixels", "auto", 1, 0.5, 300, 5, 0.2, False, False, False
        )
        self.phase = "waiting"
        self.active = {}
        self.network = deque(maxlen=20)
        self.local = threading.local()
        self.clients = []
        self.report_activity = getattr(args, "report_activity", False)
        self.inflight = Counter()
        self.peak = 0
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.plans = {}
        self.cache = None
        self.reused = {}
        if getattr(args, "page_cache", None):
            if not args.stream:
                raise ValueError("--page-cache requires --stream")
            self.cache = PageCache(self.folder / "pages.sqlite", args.page_cache)
            events = self.folder / "events.jsonl"
            if events.exists():
                with events.open(encoding="utf8") as log:
                    for row in map(json.loads, log):
                        if row["stage"] == "download" and "cached" in row:
                            self.reused[row["id"]] = row["cached"] + row["duplicates"]

    def follow_priority_redirect(self, key, row):
        # A matching title alone cannot change priority. Require the resolver
        # to identify an approved destination, and fetch it under its own ID.
        if key not in self.priority or row.get("reason") != "gallery id mismatch":
            return
        prefix = f"gallery ID mismatch: requested {key}, got "
        error = row.get("error", "")
        target = error[len(prefix) :] if error.startswith(prefix) else None
        if target not in self.allowed_redirects.get(key, ()):
            return
        self.promoted[key] = target
        self.priority = (self.priority - {key}) | {target}
        self.priority_done.discard(key)
        if (ROOT / "raw" / (target + ".json")).is_file():
            self.priority_done.add(target)

    def event(self, key, stage, **fields):
        item = dict(
            id=key, stage=stage, time=time.time(), pages=self.counts[key], **fields
        )
        line = json.dumps(item, ensure_ascii=False)
        with self.lock:
            if stage == "failed":
                self.follow_priority_redirect(key, item)
            if stage == "done" and key in self.priority:
                self.priority_done.add(key)
            if stage == "download" and "cached" in fields:
                self.reused[key] = fields["cached"] + fields["duplicates"]
            if fields.get("network"):
                self.network.append(fields["network"]["status"] or {})
            with (self.folder / "events.jsonl").open("a", encoding="utf8") as f:
                print(line, file=f)
            print(line, flush=True)

    def heartbeat(self):
        comparison = self.folder / "comparison.json"
        rates = json.loads(comparison.read_text()) if comparison.is_file() else None
        while True:
            stopping = self.stop.is_set()
            with self.lock:
                statuses = sum((Counter(v) for v in self.network), Counter())
                avoided = sum(self.reused.values())
                activity = dict(active=self.inflight.total(), peak=self.peak)
                priority = self.priority
                saved_priority = len(self.priority_done)
            with self.progress.lock:
                state = {
                    "statuses": statuses,
                    "avoided": avoided,
                    "spacingMs": getattr(self.args, "spacing_ms", 0),
                    "activity": activity if self.report_activity else None,
                    "ocrWorkers": self.args.workers,
                    "fileRetries": self.args.file_retries,
                    "imageHTTP": getattr(self.args, "image_http", "default"),
                    "fileWorkers": self.args.file_workers,
                    "workWorkers": self.args.download_workers,
                    "comparison": rates,
                    "queued": getattr(self, "backlog", 0),
                    "time": time.time(),
                    "phase": self.phase,
                    "download": next(iter(self.active), None),
                    "downloads": list(self.active),
                    "ocr": self.progress.ocr_active.copy(),
                    "pid": os.getpid(),
                }
            if priority:
                state["priority"] = {
                    "total": len(priority),
                    "done": saved_priority,
                    "active": sorted(
                        priority.intersection(state["downloads"] + list(state["ocr"]))
                    ),
                }
            state["live"] = {
                k: [work_plan.count_images(str(self.images / k)), self.counts[k]]
                for k in state["downloads"]
            }
            path = self.folder / "state.tmp"
            try:
                path.write_text(json.dumps(state))
                path.replace(self.folder / "state.json")
            except PermissionError:
                pass
            if stopping:
                break
            self.stop.wait(1)

    def complete(self, folder, key, plan=None):
        if not folder.is_dir():
            return False
        images = ocr_common.get_sorted_images(str(folder))
        expected = plan.needed if plan else range(1, self.counts[key] + 1)
        return len(images) == len(expected) and all(
            n == i and os.path.getsize(p) > 0 for i, (n, p) in zip(expected, images)
        )

    def select_pages(self, key, dest, keys):
        if len(keys) != self.counts[key]:
            return []
        owned = (dest / ".batch-owned").is_file()
        manifest = dest / ".page-keys.json"
        existing = ocr_common.get_sorted_images(str(dest))
        if existing:
            # A paused batch may already have every unique image. Only reuse
            # the sparse plan when its saved order still matches the resolver.
            if not owned or not manifest.is_file():
                return list(range(1, len(keys) + 1))
            if json.loads(manifest.read_text(encoding="utf8")) != keys:
                raise ValueError(f"Image list changed while resuming {key}")
        plan = self.cache.plan(keys)
        if existing and not set(n for n, _ in existing).issubset(plan.needed):
            # Cache contents changed during the pause, existing files must
            # still be counted by the ordinary full-directory resume path.
            return list(range(1, len(keys) + 1))
        if owned and not existing and (plan.cached or plan.copies):
            temp = dest / ".page-keys.tmp"
            temp.write_text(json.dumps(keys), encoding="utf8")
            temp.replace(manifest)
        self.plans[key] = plan
        return plan.needed

    def read_result(self, proc):
        while True:
            data = json.loads(proc.stdout.readline())
            if "Active" not in data:
                return data
            with self.lock:
                self.inflight[proc] = data["Active"]
                self.peak = max(self.peak, self.inflight.total())

    def stream_fetch(self, key, dest):
        proc = getattr(self.local, "proc", None)
        if proc is None or proc.poll() is not None:
            proc = subprocess.Popen(
                [
                    str(self.downloader),
                    "-stream",
                    *(["-report-activity"] if self.report_activity else []),
                    *(
                        ["-image-http", self.args.image_http]
                        if getattr(self.args, "image_http", "default") != "default"
                        else []
                    ),
                    *(["-page-plan"] if self.cache else []),
                    "-resume",
                    "-tmp-dir",
                    str(self.images),
                    "-file-workers",
                    str(self.args.file_workers),
                    "-file-retries",
                    str(self.args.file_retries),
                    "-max-pages",
                    "0",
                    "-spacing",
                    f"{self.args.spacing_ms}ms",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                encoding="utf8",
                bufsize=1,
            )
            self.local.proc = proc
            with self.lock:
                self.clients.append(proc)
        start = time.monotonic()
        try:
            print(key, file=proc.stdin, flush=True)
            data = self.read_result(proc)
            if self.cache and data.get("ID") == key and "Keys" in data:
                selection_error = None
                try:
                    selection = self.select_pages(key, dest, data["Keys"])
                except ValueError as exc:
                    # Finish the request/response handshake without writing
                    # any pages. Keep other works on this client usable.
                    selection = []
                    selection_error = str(exc)
                print(
                    json.dumps({"ID": key, "Pages": selection}),
                    file=proc.stdin,
                    flush=True,
                )
                data = self.read_result(proc)
                if selection_error:
                    data["Error"] = selection_error
            if data["ID"] != key:
                raise RuntimeError("out of order downloader response")
        except (BrokenPipeError, ValueError, OSError) as exc:
            if proc.poll() is None:
                try:
                    proc.stdin.close()
                except BrokenPipeError:
                    pass
            with self.lock:
                self.inflight.pop(proc, None)
            self.local.proc = None
            raise RuntimeError(f"downloader stopped on {key}") from exc
        plan = self.plans.get(key)
        expected = len(plan.needed) if plan else self.counts[key]
        return work_plan.DownloadResult(
            work_id=key,
            ok=not data["Error"]
            and data["Expected"] == self.counts[key]
            and data["Files"] == expected,
            skipped=False,
            directory=str(dest),
            files=data["Files"],
            expected_files=expected,
            elapsed=time.monotonic() - start,
            returncode=int(bool(data["Error"])),
            error=data["Error"],
            metrics=data["Network"],
        )

    def close_clients(self):
        for proc in self.clients:
            if proc.stdin and not proc.stdin.closed:
                try:
                    proc.stdin.close()
                except BrokenPipeError:
                    pass
            proc.wait()
            proc.stdout.close()

    def fetch(self, key):
        with self.progress.lock:
            self.active[key] = time.time()
        metrics = {}
        try:
            old = ROOT / "tmp" / key
            dest = self.images / key
            if self.complete(old, key):
                dest = old
            elif not self.complete(dest, key):
                # Only clean up pages from directories created by this batch.
                if not dest.exists():
                    dest.mkdir(parents=True)
                    (dest / ".batch-owned").touch()
                r = (
                    self.stream_fetch(key, dest)
                    if self.args.stream
                    else fast_dl_runner.download_work_go(
                        key,
                        str(self.downloader),
                        "",
                        str(self.images),
                        self.counts[key],
                        False,
                        self.args.file_workers,
                        self.args.file_retries,
                        0,
                        self.progress,
                        resume=True,
                    )
                )
                metrics = {
                    "seconds": round(r.elapsed, 3),
                    "workers": self.args.file_workers,
                    "network": r.metrics,
                    "bytes": sum(
                        p.stat().st_size
                        for p in dest.iterdir()
                        if p.is_file() and not p.name.startswith(".")
                    ),
                }
                plan = self.plans.get(key)
                if plan:
                    metrics.update(cached=len(plan.cached), duplicates=len(plan.copies))
                if not r.ok or not self.complete(dest, key, plan):
                    self.plans.pop(key, None)
                    error = r.error or "page count mismatch"
                    if r.returncode == 0:
                        reason = "page count mismatch"
                        error = f"expected {r.expected_files}, found {r.files} pages"
                    else:
                        message = error.split("METRICS ")[0].lower()
                        reason = next(
                            (
                                v
                                for v in (
                                    "gallery id mismatch",
                                    "404",
                                    "503",
                                    "429",
                                    "timeout",
                                )
                                if v in message
                            ),
                            "download",
                        )
                    self.event(
                        key, "failed", reason=reason, error=error[:300], **metrics
                    )
                    return None
            self.event(key, "download", **metrics)
            return dest
        finally:
            with self.progress.lock:
                self.active.pop(key, None)

    def recognize(self, key, dest):
        plan = self.plans.pop(key, None)
        result = turbo["ocr_work_turbo"](
            key,
            str(dest),
            str(ROOT / "raw"),
            self.config,
            self.args.workers,
            self.progress,
            page_plan=plan,
        )
        self.progress.finish_ocr(result)
        if not result.ok:
            self.event(key, "failed", reason="OCR", error=str(result.error)[:300])
            return False
        data = json.loads(Path(result.output_path).read_text(encoding="utf8"))
        if (
            str(data["articleId"]) != key
            or len(data["pages"]) != self.counts[key]
            or data["totalPages"] != self.counts[key]
            or any(p["page"] != n for n, p in enumerate(data["pages"], 1))
        ):
            raise ValueError("Output validation failed: " + key)
        if plan:
            self.cache.publish(plan, data["pages"])
        self.event(
            key, "done", dialogues=result.dialogues, seconds=round(result.elapsed, 3)
        )
        if (
            self.args.clean
            and key not in self.sample
            and dest.resolve() == self.folder / "images" / key
            and (dest / ".batch-owned").is_file()
        ):
            for _, path in ocr_common.get_sorted_images(str(dest)):
                Path(path).unlink()
            (dest / ".page-keys.json").unlink(missing_ok=True)
            (dest / ".batch-owned").unlink()
            if not any(dest.iterdir()):
                dest.rmdir()
        return True

    def pending_keys(self):
        keys = (
            self.sample
            if self.args.sample
            else sorted(self.counts, key=int, reverse=True)
        )
        keys = [key for key in keys if not (ROOT / "raw" / (key + ".json")).exists()]
        if (
            getattr(self.args, "skip_unavailable", False)
            and (self.folder / "events.jsonl").exists()
        ):
            with (self.folder / "events.jsonl").open(encoding="utf8") as log:
                last = {}
                for row in map(json.loads, log):
                    last[row["id"]] = row.get("reason")
                    if self.allowed_redirects and row["stage"] == "failed":
                        with self.lock:
                            self.follow_priority_redirect(row["id"], row)
            keys = [
                k for k in keys if last.get(k) not in ("404", "gallery id mismatch")
            ]
        # Stable sorting keeps the existing order within each priority tier.
        if not self.args.sample:
            keys.sort(
                key=lambda k: (
                    k not in self.priority,
                    not (
                        self.complete(ROOT / "tmp" / k, k)
                        or self.complete(self.images / k, k)
                    ),
                )
            )
        return keys

    def run(self):
        while not turbo["server_ready"](self.args.url):
            if (self.folder / "STOP").exists():
                return "paused"
            time.sleep(3)
        self.phase = "bench" if self.args.sample else "running"
        keys = self.pending_keys()
        failed = 0
        slots = max(1, getattr(self.args, "download_workers", 1))
        remaining = deque(keys)
        pending = {}
        ready = deque()
        priority_ready = deque()
        processing = None
        self.backlog = 0
        with ThreadPoolExecutor(slots) as downloads, ThreadPoolExecutor(1) as ocr:
            while True:
                if (self.folder / "STOP").exists() or shutil.disk_usage(
                    self.folder
                ).free < 20 * 2**30:
                    return "paused"
                if processing is None and (priority_ready or ready):
                    item = (priority_ready or ready).popleft()
                    processing = ocr.submit(self.recognize, *item)
                self.backlog = len(ready) + len(priority_ready)
                # Replenish downloads on completion even during a long OCR job.
                # Bound the number of works staged on disk when OCR falls behind.
                while (
                    remaining
                    and len(pending) < slots
                    and len(pending) + self.backlog < 2 * slots
                ):
                    key = remaining.popleft()
                    pending[downloads.submit(self.fetch, key)] = key
                waiting = set(pending)
                if processing is not None:
                    waiting.add(processing)
                if not waiting:
                    break
                completed, _ = wait(waiting, return_when=FIRST_COMPLETED)
                for future in completed:
                    if future is processing:
                        failed = 0 if future.result() else failed + 1
                        processing = None
                    else:
                        key = pending.pop(future)
                        dest = future.result()
                        if dest:
                            target = priority_ready if key in self.priority else ready
                            target.append((key, dest))
                        else:
                            target = self.promoted.get(key)
                            if target and target in remaining:
                                remaining.remove(target)
                                remaining.appendleft(target)
                            failed += 1
                if failed >= 5:
                    if not turbo["server_ready"](self.args.url):
                        return "error"
                    time.sleep(30)
                    failed = 0
        return "finished"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:18000")
    parser.add_argument("--sample", action="store_true")
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Remove batch downloads after validated OCR, except sample",
    )
    parser.add_argument("--stream", action="store_true")
    parser.add_argument(
        "--preset",
        choices=("8x32",),
        help="Stream eight works with 32 file workers each and 64 OCR workers",
    )
    parser.add_argument(
        "--july-workers",
        action="store_const",
        const="8x32",
        dest="preset",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--report-activity",
        action="store_true",
        help="Include active HTTP request counts in stream mode",
    )
    parser.add_argument(
        "--image-http", choices=("default", "1.1", "2", "3"), default="default"
    )
    parser.add_argument(
        "--page-cache",
        metavar="PROFILE",
        help="Reuse OCR by hash within this model and settings profile",
    )
    parser.add_argument("--skip-unavailable", action="store_true")
    parser.add_argument("--spacing-ms", type=int, default=0)
    parser.add_argument("--file-retries", type=int)
    parser.add_argument("--workers", type=int)
    parser.add_argument("--download-workers", type=int)
    parser.add_argument("--file-workers", type=int)
    args = parser.parse_args(argv)
    if args.preset == "8x32":
        args.stream = args.report_activity = True
        defaults = (8, 32, 64, 100)
    else:
        defaults = (1, 3, 8, 6)
    for key, default in zip(
        ("download_workers", "file_workers", "workers", "file_retries"), defaults
    ):
        if getattr(args, key) is None:
            setattr(args, key, default)
    if min(args.download_workers, args.file_workers, args.workers) < 1:
        parser.error("worker counts must be positive")
    if args.file_retries < 0 or args.spacing_ms < 0:
        parser.error("retry count and request spacing cannot be negative")
    if args.stream and args.file_workers > 256:
        parser.error("stream mode supports at most 256 file workers per work")
    if (args.report_activity or args.spacing_ms or args.page_cache) and not args.stream:
        parser.error(
            "--report-activity, --spacing-ms and --page-cache require --stream"
        )
    if args.image_http != "default" and not args.stream:
        parser.error("--image-http requires --stream")
    return args


if __name__ == "__main__":
    batch = Batch(parse_args())
    thread = threading.Thread(target=batch.heartbeat)
    thread.start()
    try:
        batch.phase = batch.run()
    except BaseException:
        batch.phase = "error"
        raise
    finally:
        batch.stop.set()
        thread.join()
        batch.close_clients()
