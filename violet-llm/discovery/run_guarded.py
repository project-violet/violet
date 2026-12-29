"""Retry a resumable local OCR stage after a low-memory stop. Never run two servers."""
import argparse
import time

from ocr_runtime import memory, warm_headroom


def now():
    return time.strftime("%H:%M:%S")


def available():
    f, pages, swap = memory()
    return f >= 16.75 and f + pages >= 50, f, f + pages, swap


def run(stage, log):
    if stage == 'terms':
        from scale import main, TURBO_DEST
        from export_review import export
        from ocr_runtime import local_classifier
        with local_classifier('turbo', stats=log) as local:
            main(local)
        export(TURBO_DEST)
    elif stage == 'full':
        from full_works import process
        process(log)
    elif stage == 'quality':
        from quality_audit import process
        process(log)
    elif stage == 'merge':
        from reconcile import process
        process(log)
    else:
        from tag_works import process
        process(log)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=['terms','works','full','merge','quality'])
    parser.add_argument('--check-residency', action='store_true',
                        help='For work tagging, also account for cached GGUF pages on macOS')
    args=parser.parse_args()
    if args.check_residency and args.stage not in ('works','full','merge','quality'):
        parser.error('--check-residency applies to work tagging only')
    start=time.monotonic()
    cooldown=0
    last_report=-60
    while True:
        if time.monotonic() - start > 4*3600:
            raise TimeoutError('Resume later from the request cache')
        ok, f, total, swap=available()
        if not ok and args.check_residency:
            ok=warm_headroom(f,total)
        if not ok or cooldown:
            if time.monotonic()-last_report>=60:
                print(now(), 'Waiting for memory', round(f,1), round(total,1), 'GiB, swapouts', swap, flush=True)
                last_report=time.monotonic()
            time.sleep(5)
            if ok:
                cooldown=max(0, cooldown-1)
            else:
                cooldown=2
            continue
        status={'check_residency':args.check_residency}
        print(now(), 'Starting stage', args.stage, 'swapouts', swap, flush=True)
        try:
            run(args.stage, status)
        except Exception as e:
            if memory()[2] != swap:
                raise RuntimeError('Swap activity detected. Stopping for inspection.') from e
            if status.get('guard')!='memory limit' and 'Insufficient memory for model startup' not in str(e):
                raise
            print(now(), 'Resuming from cache when memory recovers',flush=True)
            cooldown=4
            continue
        print(now(),'Finished', args.stage, 'swapouts', memory()[2]-swap, flush=True)
        return


if __name__ == '__main__':
    main()
