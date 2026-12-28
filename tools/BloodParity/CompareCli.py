"""Run the same arguments through Python Kit and Blood Kit and compare every byte.

usage: CompareCli.py PYTHON_KIT BLOOD_KIT
"""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

KCases: list[list[str]] = [
    ["formats"],
    ["formats", "--json"],
    ["formats", "--json", "--json"],
    ["formats", "f3d"],
    ["formats", "--json", "F3D"],
    ["formats", "CATIA.V5"],
    ["formats", "freecad.fc\ufb06d"],
    ["formats", "\u017folidworks.\u017fldprt"],
    ["formats", "solidwor\u212as.sldasm", "--json"],
    ["formats", ".F3D"],
    ["formats", ""],
    ["formats", "n\u00e9"],
    ["formats", "\U0001f600"],
    ["formats", "it's"],
    ["formats", "it's \"both\""],
    ["formats", "back\\slash"],
    ["formats", "-5"],
    ["formats", "-5."],
    ["formats", "-.5"],
    ["formats", "-"],
    ["formats", "-a b"],
    ["formats", "--"],
    ["formats", "--", "f3d"],
    ["formats", "--", "--json"],
    ["formats", "f3d", "--"],
    ["formats", "a", "b"],
    ["formats", "a", "b", "c", "--json"],
    ["formats", "--bogus"],
    ["formats", "--bogus", "f3d"],
    ["formats", "--js"],
    ["formats", "--json=1"],
    ["formats", "--json="],
    ["formats", "--help"],
    ["formats", "nope", "-h"],
    ["formats", "tab\there"],
    ["formats", "no\u00a0break"],
    ["formats", "\u200b"],
    ["formats", "x" * 4096],
    ["formats", "x" * 4097],
    ["formats", "\udcff"],
    [],
    ["--help"],
    ["-h", "formats"],
    ["--version"],
    ["--version", "formats"],
    ["--bogus"],
    ["--bogus", "formats"],
    ["--json", "formats", "f3d"],
    ["bogus"],
    ["Formats"],
    ["it's"],
    ["--", "formats"],
    ["--", "formats", "--json"],
    ["--", "formats", "--", "f3d"],
    ["--", "--", "formats"],
    ["--", "--bogus"],
    ["--"],
    ["formats", "-5x"],
    ["formats", "-."],
    ["formats", "\ufffd"],
]


def RunCase(Program: str, Args: list[str]) -> tuple[int, bytes, bytes]:
    Environ = {**os.environ, "COLUMNS": "80", "NO_COLOR": "1", "LC_ALL": "C.UTF-8"}
    Result = subprocess.run(
        [Program, *(Arg.encode("utf-8", "surrogateescape") for Arg in Args)],
        capture_output=True, env=Environ, timeout=50, check=False,
    )
    return Result.returncode, Result.stdout, Result.stderr


def MainEntry() -> int:
    Python, Blood = sys.argv[1:3]
    with ThreadPoolExecutor(2) as Pool:
        Wanted = list(Pool.map(lambda Args: RunCase(Python, Args), KCases))
    Failures = 0
    for Args, Want in zip(KCases, Wanted, strict=True):
        Got = RunCase(Blood, Args)
        if Got != Want:
            Failures += 1
            print("DIFF", json.dumps([Arg[:60] for Arg in Args]))
            for Name, Left, Right in zip(("exit", "stdout", "stderr"), Want, Got):
                if Left != Right:
                    print(f"  {Name}\n    python {Left!r:.400}\n    blood  {Right!r:.400}")
    print(f"{len(KCases) - Failures}/{len(KCases)} cases identical")
    return 1 if Failures else 0


if __name__ == "__main__":
    raise SystemExit(MainEntry())
