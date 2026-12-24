"""執行測試：python tools/run_tests.py [檔名片段…]

每個測試檔各開一個程序同時跑（預設最多 3 個，不佔滿電腦）。
test_device_*.py 會用到真實的麥克風、喇叭與螢幕，要明確指定才跑：python tools/run_tests.py device
"""
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TESTS = Path(__file__).resolve().parent.parent / "tests"


def run(f):
    t = time.monotonic()
    r = subprocess.run([sys.executable, "-B", "-m", "unittest", f.stem], cwd=TESTS, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8", "MEETING_RECORDER_LANG": os.environ.get("MEETING_RECORDER_LANG", "zh-Hant")})
    return f.stem, r.returncode, r.stderr + r.stdout, time.monotonic() - t


def main():
    want = sys.argv[1:]
    files = [f for f in sorted(TESTS.glob("test_*.py"))
             if (any(w in f.stem for w in want) if want else not f.stem.startswith("test_device"))]
    bad = 0
    with ThreadPoolExecutor(int(os.environ.get("TEST_JOBS", "3"))) as ex:
        for name, code, out, sec in ex.map(run, files):
            lines = [x for x in out.strip().splitlines() if x.strip()]
            summary = " ".join(x for x in lines[-2:] if x.startswith(("Ran", "OK", "FAILED")))
            print(f"{'通過' if code == 0 else '失敗'}  {name}  {summary}  （{sec:.0f} 秒）", flush=True)
            if code:
                bad += 1
                print(out)
    print(f"共 {len(files)} 個測試檔，{bad} 個失敗")
    sys.exit(1 if bad or not files else 0)


if __name__ == "__main__":
    main()
