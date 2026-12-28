"""Run the same arguments through Python Kit and Blood Kit and compare every byte.

usage: CompareCli.py PYTHON_KIT BLOOD_KIT

Run this with the interpreter that has Python Kit installed.
"""

import json
import sys
import tempfile
from pathlib import Path

from PythonKit import RunCase, RunPython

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


def MainEntry() -> int:
    Python, Blood = sys.argv[1:3]
    with tempfile.TemporaryDirectory() as Name:
        Wanted = RunPython(KCases, Path(Name))
    Failures = 0
    for Index in (0, 1, 3, 39, 40, 41, 48):
        if RunCase(Python, KCases[Index]) != Wanted[Index]:
            Failures += 1
            print("FORK DIFFERS", KCases[Index])
    for Args, Want in zip(KCases, Wanted, strict=True):
        Got = RunCase(Blood, Args)
        if Got != Want:
            Failures += 1
            print("DIFF", json.dumps([Arg[:60] for Arg in Args]))
            for Name, Left, Right in zip(("exit", "stdout", "stderr"), Want, Got):
                if Left != Right:
                    print(f"  {Name}\n    python {Left!r:.400}\n    blood  {Right!r:.400}")
    print(f"{len(KCases)} cases, {Failures} failures")
    return 1 if Failures else 0


if __name__ == "__main__":
    raise SystemExit(MainEntry())
