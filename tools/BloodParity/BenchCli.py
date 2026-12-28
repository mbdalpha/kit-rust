"""Time the same command in Python Kit and Blood Kit.

usage: BenchCli.py PYTHON_KIT BLOOD_KIT -- ARGS...
"""

import statistics
import subprocess
import sys
import time


def Measure(Command: list[str], Runs: int) -> list[float]:
    Times: list[float] = []
    for _ in range(Runs):
        Start = time.perf_counter()
        subprocess.run(Command, stdout=subprocess.DEVNULL, check=True)
        Times.append((time.perf_counter() - Start) * 1000)
    return Times


def MainEntry() -> int:
    Python, Blood, _, *Args = sys.argv[1:]
    Measure([Python, *Args], 1)
    Old, New = Measure([Python, *Args], 9), Measure([Blood, *Args], 500)
    for Name, Times in (("python", Old), ("blood", New)):
        Middle = statistics.median(Times)
        print(f"{Name}: median {Middle:.3f} ms, min {min(Times):.3f}, max {max(Times):.3f}, n={len(Times)}")
    print(f"ratio of medians: {statistics.median(Old) / statistics.median(New):.0f}x")
    return 0


if __name__ == "__main__":
    raise SystemExit(MainEntry())
