"""Compare Python Kit and Blood Kit on many files, keeping Python's results on disk.

usage: CompareCorpus.py PYTHON_KIT BLOOD_KIT|- CACHE [--args "decode --partial"] [--suffix .f3d,.json]
                        [--match TEXT] [--seconds N] [--only refused|failed] PATH...

Python results are cached under a hash of Kit's Python source, the arguments, and each file's bytes,
so a second run only runs Blood Kit. With "-" for BLOOD_KIT it just fills the cache, and stops
cleanly after N seconds, so call it again to continue. FILE in --args stands for the input path; it
goes last when absent. Exit code 70 from Blood Kit counts as refused, not as a failure.
"""

import argparse
import collections
import hashlib
import json
import shlex
import sys
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from CompareDecode import Describe
from PythonKit import KResult, RunCase, RunPython

KRoot = Path(__file__).resolve().parents[2]


def SourceHash() -> str:
    Digest = hashlib.sha256()
    for Folder in ("src", "Cli"):
        for Item in sorted((KRoot / Folder).rglob("*.py")):
            Digest.update(str(Item.relative_to(KRoot)).encode() + b"\0" + Item.read_bytes())
    return Digest.hexdigest()


def Arguments(Pattern: str, Item: Path) -> list[str]:
    Words = shlex.split(Pattern)
    return [str(Item) if Word == "FILE" else Word for Word in Words] + ([] if "FILE" in Words else [str(Item)])


def Load(Entry: Path) -> KResult:
    Head, _, Body = zlib.decompress(Entry.read_bytes()).partition(b"\n")
    Code, Size = json.loads(Head)
    return Code, Body[:Size], Body[Size:]


def Store(Entry: Path, Result: KResult) -> None:
    Data = json.dumps([Result[0], len(Result[1])]).encode() + b"\n" + Result[1] + Result[2]
    Partial = Entry.with_suffix(".partial")
    _ = Partial.write_bytes(zlib.compress(Data, 1))
    _ = Partial.replace(Entry)


def Fill(Missing: list[tuple[list[str], Path]], Seconds: float) -> int:
    """Run Python Kit for the missing results until the time is up. Returns how many are left."""
    Start = time.monotonic()
    while Missing and time.monotonic() - Start < Seconds:
        # Two at a time, so that a slow file cannot cost the results of many others.
        Batch, Missing = Missing[:2], Missing[2:]
        with tempfile.TemporaryDirectory() as Name:
            for (_, Entry), Result in zip(Batch, RunPython([Args for Args, _ in Batch], Path(Name)), strict=True):
                Store(Entry, Result)
    return len(Missing)


def MainEntry() -> int:
    Parser = argparse.ArgumentParser()
    for Name in ("python", "blood", "cache"):
        _ = Parser.add_argument(Name)
    _ = Parser.add_argument("--args", default="decode")
    _ = Parser.add_argument("--suffix", default="")
    _ = Parser.add_argument("--match", default="")
    _ = Parser.add_argument("--seconds", type=float, default=50)
    _ = Parser.add_argument("--only", choices=["refused", "failed"])
    _ = Parser.add_argument("paths", nargs="+")
    Options = Parser.parse_args()
    Suffixes = tuple(Part.casefold() for Part in Options.suffix.split(",") if Part)
    Files: list[Path] = []
    for Name in Options.paths:
        Base = Path(Name).absolute()
        Files += sorted(Base.rglob("*")) if Base.is_dir() else [Base]
    Files = [Item for Item in Files if Item.is_file() and Options.match in str(Item) and Item.name.casefold().endswith(Suffixes or ("",))]
    Folder = Path(Options.cache) / SourceHash()[:16]
    Folder.mkdir(parents=True, exist_ok=True)
    Cases = []
    for Item in Files:
        Args = Arguments(Options.args, Item)
        Key = hashlib.sha256("\0".join(Args).encode() + b"\0" + hashlib.sha256(Item.read_bytes()).digest())
        Cases.append((Args, Folder / Key.hexdigest()[:32]))
    Left = Fill([Case for Case in Cases if not Case[1].exists()], Options.seconds)
    Cases = [Case for Case in Cases if Case[1].exists()]
    if Options.blood == "-":
        print(f"{len(Cases)} Python results cached, {Left} left")
        return 0
    Refused: collections.Counter[str] = collections.Counter()
    Matched = Failed = 0
    with ThreadPoolExecutor(2) as Pool:
        for (Args, Entry), Got in zip(Cases, Pool.map(lambda Case: RunCase(Options.blood, Case[0]), Cases), strict=True):
            Want = Load(Entry)
            if Got == Want:
                Matched += 1
            elif Got[0] == 70:
                Refused[Got[2].decode().strip()] += 1
                if Options.only == "refused":
                    print("REFUSED", shlex.join(Args), Got[2].decode().strip())
            else:
                Failed += 1
                if Failed <= 10 or Options.only == "failed":
                    print("DIFF", shlex.join(Args), "exit", Want[0], Got[0])
                    for Kind, Left_, Right in zip(("stdout", "stderr"), Want[1:], Got[1:]):
                        if Left_ != Right:
                            print(f"  {Kind} {Describe(Left_, Right)}")
    for Text, Count in Refused.most_common(25):
        print(f"{Count:6} refused: {Text}")
    print(f"{len(Cases)} cases: {Matched} match, {sum(Refused.values())} refused, {Failed} failed; {Left} without a Python result yet")
    return 1 if Failed or Left else 0


if __name__ == "__main__":
    raise SystemExit(MainEntry())
