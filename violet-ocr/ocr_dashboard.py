"""Read-only loopback monitor for a Violet OCR batch."""

import argparse
import collections
import datetime
import json
import shutil
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf8"))
    except (ValueError, OSError):
        return default


def gpu():
    try:
        data = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            timeout=3,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return data.splitlines()[0].split(", ")
    except (OSError, subprocess.SubprocessError, IndexError):
        return None


def ready(url):
    try:
        with urllib.request.urlopen(url + "/health/ready", timeout=1) as r:
            return r.status == 200
    except OSError:
        return False


def engine_status():
    try:
        logs = subprocess.check_output(
            ["docker", "logs", "--timestamps", "--tail", "5000", "violet-turboocr"],
            stderr=subprocess.STDOUT,
            timeout=4,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).decode("utf8", "replace")
    except (OSError, subprocess.SubprocessError):
        return []
    stages = {}
    for line in logs.splitlines():
        if "Building TRT engine:" not in line and "Built: /" not in line:
            continue
        name = next((k for k in ("det", "rec", "cls") if "/" + k + "_" in line), None)
        if not name:
            continue
        stamp = datetime.datetime.fromisoformat(line.split()[0]).timestamp()
        if "Building TRT engine:" in line:
            stages[name] = {"name": name, "start": stamp}
        elif name in stages:
            stages[name]["end"] = stamp
    return list(stages.values())


def watch(folder, url):
    global snapshot
    counts = read(folder / "counts.json", {})
    sample = list(map(str, read(folder / "bench.json", [])))
    history = collections.deque(maxlen=120)
    recent = collections.deque(maxlen=12)
    done, fetched, failures = {}, set(), {}
    reused = {}
    pos = 0
    engines, updated = [], 0
    while True:
        try:
            events = folder / "events.jsonl"
            if events.exists():
                with events.open("rb") as f:
                    f.seek(pos)
                    for line in f:
                        if not line.endswith(b"\n"):
                            break
                        pos += len(line)
                        row = json.loads(line)
                        key = row["id"]
                        if key not in counts:
                            continue
                        if row["stage"] == "done":
                            done[key] = row
                            failures.pop(key, None)
                        elif row["stage"] == "failed":
                            failures[key] = row
                        elif row["stage"] == "download":
                            fetched.add(key)
                            if "cached" in row:
                                reused[key] = (row["cached"], row["duplicates"])
                        recent.appendleft(
                            {k: row[k] for k in ("id", "time", "stage", "pages")}
                        )
            state = read(folder / "state.json", {})
            if time.time() - state.get("time", 0) > 25 and state.get("phase") not in (
                "finished",
                "paused",
                "error",
            ):
                state = {"phase": "stale" if state else "sample"}
            active = state.get("download")
            partial = {}
            for key in (
                set(sample + state.get("downloads", [active] if active else []))
                - fetched
                - done.keys()
            ):
                if key not in counts:
                    continue
                path = folder / "images" / key
                if path.is_dir():
                    partial[key] = sum(
                        p.suffix in (".jpg", ".jpeg", ".png", ".webp", ".avif")
                        for p in path.iterdir()
                    )
                    if partial[key] == counts[key]:
                        fetched.add(key)
                        del partial[key]
            partial = {k: v for k, v in partial.items() if k not in fetched}
            fetched.update(done)
            dl = sum(counts[i] for i in fetched) + sum(partial.values())
            pages = sum(counts[i] for i in done)
            avoided = sum(a + b for a, b in reused.values())
            saved = sum(a + b for k, (a, b) in reused.items() if k in done)
            current = (
                pages
                - saved
                + sum(
                    max(0, v[0] - reused.get(k, (0, 0))[0])
                    for k, v in state.get("ocr", {}).items()
                    if k not in done
                )
            )
            now = time.time()
            online = ready(url)
            if now - updated > 12 and (
                not online or not updated or any("end" not in e for e in engines)
            ):
                engines = engine_status() or engines
                updated = now
            history.append((now, dl - avoided, current))
            first = next((r for r in history if r[0] >= now - 60), history[0])
            rates = [
                (v - first[i]) / max(1, now - first[0])
                for i, v in enumerate((dl - avoided, current), 1)
            ]
            snapshot = json.dumps(
                {
                    "ts": now,
                    "state": state,
                    "total": len(counts),
                    "pages": sum(counts.values()),
                    "fetched": len(fetched),
                    "dl": dl,
                    "reused": saved,
                    "allDownloads": True,
                    "completed": len(done),
                    "ocr": pages,
                    "sample": len(sample),
                    "sd": len(fetched.intersection(sample)),
                    "so": len(done.keys() & set(sample)),
                    "sp": sum(counts[i] for i in sample),
                    "failures": len(failures),
                    "errors": collections.Counter(
                        r["reason"] for r in failures.values()
                    ),
                    "recent": list(recent),
                    "rates": rates,
                    "history": list(history),
                    "dialogues": sum(r.get("dialogues", 0) for r in done.values()),
                    "gpu": gpu(),
                    "ready": online,
                    "engines": engines,
                    "free": round(shutil.disk_usage(folder).free / 2**30, 1),
                    "active": (
                        [active, partial.get(active, counts[active]), counts[active]]
                        if active
                        else None
                    ),
                }
            ).encode()
        except (ValueError, OSError, KeyError, TypeError) as exc:
            print(type(exc).__name__, str(exc), flush=True)
        time.sleep(2)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/":
            data = (ROOT / "ocr_dashboard.html").read_bytes()
            mime = "text/html; charset=utf-8"
        elif self.path == "/status":
            data = snapshot
            mime = "application/json"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--port", type=int, default=18700)
    parser.add_argument("--url", default="http://127.0.0.1:18000")
    args = parser.parse_args()
    snapshot = b"{}"
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    threading.Thread(target=watch, args=(args.folder, args.url), daemon=True).start()
    server.serve_forever()
