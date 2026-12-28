"""Run Python Kit on many argument lists, importing it once and forking for each one."""

import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zlib
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

KRoot = Path(__file__).resolve().parents[2]
KWorkers = 2
KEnviron = {"COLUMNS": "80", "NO_COLOR": "1", "LC_ALL": "C.UTF-8"}
KResult = tuple[int, bytes, bytes]


def RunCase(Program: str, Args: list[str]) -> KResult:
    Result = subprocess.run([Program, *map(os.fsencode, Args)], capture_output=True, env={**os.environ, **KEnviron}, timeout=50, check=False)
    return Result.returncode, Result.stdout, Result.stderr


def RunForked(Args: list[str], Folder: Path, ModuleFile: Path | None = None) -> int:
    """Start Python Kit in a forked child whose output goes to files in Folder."""
    Folder.mkdir()
    Child = os.fork()
    if Child:
        return Child
    Code = 1
    try:
        for Number, Name in ((1, "out"), (2, "err")):
            os.dup2(os.open(Folder / Name, os.O_WRONLY | os.O_CREAT), Number)
        from KitCli.MainEntry import MainEntry as KitEntry

        os.environ.update(KEnviron)
        sys.argv[:] = ["kit", *Args]
        try:
            Code = KitEntry()
        except SystemExit as Stop:
            Code = Stop.code if isinstance(Stop.code, int) else int(Stop.code is not None)
        except BaseException:
            sys.excepthook(*sys.exc_info())
        if ModuleFile is not None:
            _ = ModuleFile.write_text(json.dumps(sorted(sys.modules)))
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(Code)


def ReadForked(Child: int, Folder: Path) -> KResult:
    _, Status = os.waitpid(Child, 0)
    return os.waitstatus_to_exitcode(Status), (Folder / "out").read_bytes(), (Folder / "err").read_bytes()


def RunPython(Cases: list[list[str]], Folder: Path) -> list[KResult]:
    ModuleFile = Folder / "modules.json"
    _ = ReadForked(RunForked(Cases[0], Folder / "warm", ModuleFile), Folder / "warm")
    for Name in json.loads(ModuleFile.read_text()):
        if Name.partition(".")[0] in {"KitCli", "convert", "interchange"}:
            _ = importlib.import_module(Name)
    Results: list[KResult] = []
    Running: list[tuple[int, Path]] = []
    for Index, Args in enumerate(Cases):
        if len(Running) == KWorkers:
            Results.append(ReadForked(*Running.pop(0)))
        Target = Folder / str(Index)
        Running.append((RunForked(Args, Target), Target))
    return Results + [ReadForked(*Item) for Item in Running]


def SourceHash() -> str:
    Digest = hashlib.sha256()
    for Folder in ("src", "Cli"):
        for Item in sorted((KRoot / Folder).rglob("*.py")):
            Digest.update(str(Item.relative_to(KRoot)).encode() + b"\0" + Item.read_bytes())
    return Digest.hexdigest()


@contextmanager
def CaseFolder(Name: str) -> Iterator[Path]:
    """Give the generated inputs a fixed place when results are cached, because Kit prints their paths."""
    if Cache := os.environ.get("KIT_PARITY_CACHE"):
        Folder = Path(Cache).resolve() / f"Cases-{Name}"
        shutil.rmtree(Folder, ignore_errors=True)
        Folder.mkdir(parents=True)
        try:
            yield Folder
        finally:
            shutil.rmtree(Folder)
        return
    with tempfile.TemporaryDirectory() as Text:
        yield Path(Text).resolve()


def InputHash(Cases: list[list[str]], Folder: Path, Files: Sequence[Path]) -> str:
    Source = os.environ.get("KIT_SOURCE_HASH") or SourceHash() + sys.version
    Digest = hashlib.sha256(Path(__file__).read_bytes() + Source.encode())
    Digest.update(json.dumps(Cases).encode())
    for Item in [*sorted(Folder.rglob("*")), *Files]:
        Content = os.fsencode(Item.readlink()) if Item.is_symlink() else Item.read_bytes() if Item.is_file() else b"/"
        Digest.update(json.dumps([str(Item), hashlib.sha256(Content).hexdigest()]).encode())
    return Digest.hexdigest()


def RunReference(
    Program: str, Cases: list[list[str]], Checked: Sequence[int], Folder: Path, Files: Sequence[Path] = ()
) -> tuple[list[KResult], int]:
    """Return Python Kit's results and how many of the Checked cases differ when Kit runs without forking.

    With KIT_PARITY_CACHE set, a comparison whose source, arguments and input files are unchanged reads
    its results from there. PROGRAM may then be "-", which refuses to run Python Kit at all. CI sets
    KIT_SOURCE_HASH to the git trees and Python version, so it need not check the source out.
    """
    Cache = os.environ.get("KIT_PARITY_CACHE")
    Entry = Path(Cache) / f"{InputHash(Cases, Folder, Files)}.json.z" if Cache else None
    if Entry is not None and Entry.is_file():
        Stored = json.loads(zlib.decompress(Entry.read_bytes()))
        return [(Code, Out.encode("latin-1"), Err.encode("latin-1")) for Code, Out, Err in Stored], 0
    if Program == "-":
        raise SystemExit("these Python results are not cached")
    with tempfile.TemporaryDirectory() as Text:
        Results = RunPython(Cases, Path(Text))
    Failures = 0
    for Index in Checked:
        if RunCase(Program, Cases[Index]) != Results[Index]:
            Failures += 1
            print("FORK DIFFERS", Cases[Index])
    if Entry is not None and not Failures:
        Partial = Entry.with_suffix(".partial")
        Plain = [(Code, Out.decode("latin-1"), Err.decode("latin-1")) for Code, Out, Err in Results]
        _ = Partial.write_bytes(zlib.compress(json.dumps(Plain).encode(), 1))
        _ = Partial.replace(Entry)
    return Results, Failures
