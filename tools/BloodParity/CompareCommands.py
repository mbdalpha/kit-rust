"""Run command lines that touch files and child processes through Python Kit and Blood Kit and compare the results.

usage: CompareCommands.py PYTHON_KIT BLOOD_KIT CORPUS [--only TEXT] [--part I/N] [--verbose]

Every case runs in two fresh copies of one small folder tree. The comparison covers the exit code, both outputs
and every file the command leaves behind, with its permissions. Names that Kit picks at random are masked.
The checkout for `compare`, `research` and `run` is a stub whose scripts print their arguments.
"""

import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

KRandom = re.compile(rb"\.kit-[a-z0-9_]{8}|[0-9a-f]{32}")
KEcho = """import json, os, sys
print(json.dumps([os.path.basename(sys.argv[0]), *sys.argv[1:]]), flush=True)
print(os.getsid(0) == os.getpid(), file=sys.stderr, flush=True)
"""
KVerify = 'import argparse\nP = argparse.ArgumentParser()\nP.add_argument("--native-verify", action="store_true")\n'
KScripts = {
    "SolidworksReader.py": KVerify,
    "FusionReader.py": "# add_argument('--native-verify')\n",
    "CodecPatch.py": "",
    "CompareDecoded.py": "",
    "UnifiedExports.py": "",
    "Corpus.py": "raise SystemExit(7)\n",
    "EncoderRoundTrip/Command.py": "",
    "Controller.py": "import signal\nos.kill(os.getpid(), signal.SIGTERM)\n",
    "Supervisor.py": "import signal, time\ndef Stop(N, F):\n    print('got', N, flush=True)\n    raise SystemExit(3)\nfor N in (1, 2, 3, 10, 12, 15):\n    signal.signal(N, Stop)\nopen('ready', 'w').close()\ntime.sleep(20)\n",
    "NativeAcceptance/ApiCommand.py": "raise ValueError('api')\n",
    "InferenceGrid/RunFeatureCatalogue.py": "",
}
KResult = tuple[int, bytes, bytes, dict[str, tuple[int, bytes]]]


def BuildTree(Root: Path, Corpus: Path) -> None:
    Checkout = Root / "checkout"
    for Name in (".git", "src/convert", "re/solidworks/PlannerCatalog/Sources", "re/Fusion/PlannerCatalog/Data"):
        (Checkout / Name).mkdir(parents=True)
    (Checkout / "re/solidworks/PlannerCatalog/Sources/FeaturePlan.json").write_text("{}")
    (Checkout / "re/Fusion/PlannerCatalog/Data/Catalog.sqlite").write_text("")
    for Name, Text in KScripts.items():
        Script = Checkout / "re/automation" / Name
        Script.parent.mkdir(parents=True, exist_ok=True)
        Script.write_text(KEcho + Text)
    for Name in ("home", "left/a", "right/a", "plain", "mixed", "empty"):
        (Root / Name).mkdir(parents=True)
    for Name in ("left/a/document.json", "right/a/document.json", "plain/one.json", "mixed/document.json", "mixed/other.json"):
        (Root / Name).write_text("{}")
    (Root / "left/a/receipt.json").write_text('{"b": 1}')
    (Root / "right/a/summary.JSON").write_text("{}")
    Examples = Corpus / "re"
    for Source, Name in (
        ("CadCampaign20261204/FusionAttributes/Corpus/01-ascii.f3d", "part.f3d"),
        ("NativePlacement2026/Cases/solidworks-000/control-after.SLDPRT", "part.SLDPRT"),
        ("catia/examples/.CATPart/BRK_PRS_Sensor.CATPart", "part.CATPart"),
    ):
        shutil.copyfile(Examples / Source, Root / Name)
    (Root / "bad.f3d").write_bytes(b"PK\x03\x04 nothing")
    (Root / "bad.sldprt").write_bytes(b"short")
    (Root / "doc.json").write_text('{"$type": "CadDocument"}')
    (Root / "locked.json").write_text("{}")
    (Root / "locked.json").chmod(0)
    (Root / "exists.json").write_text("old")
    (Root / "exists.json").chmod(0o640)
    (Root / "home/doc.json").write_text("[]")
    (Root / "link.json").symlink_to("exists.json")
    (Root / "loop").symlink_to("loop")
    os.link(Root / "part.CATPart", Root / "hard.CATPart")
    (Root / "soft.CATPart").symlink_to("part.CATPart")


def Snapshot(Root: Path) -> dict[str, tuple[int, bytes]]:
    Found: dict[str, tuple[int, bytes]] = {}
    for Item in sorted(Root.rglob("*")):
        Name = KRandom.sub(b"RANDOM", os.fsencode(Item.relative_to(Root))).decode()
        Mode = Item.lstat().st_mode
        try:
            Data = os.fsencode(os.readlink(Item)) if Item.is_symlink() else Item.read_bytes() if Item.is_file() else b""
        except PermissionError:
            Data = b"unreadable"
        Found[Name] = (Mode, Data)
    return Found


def SendWhenReady(Number: int) -> Callable[[subprocess.Popen[bytes], Path], None]:
    def Send(Process: subprocess.Popen[bytes], Root: Path) -> None:
        for _ in range(400):
            if (Root / "ready").exists():
                break
            time.sleep(0.02)
        Process.send_signal(Number)

    return Send


KDecode = [
    ["decode"], ["decode", "-o"], ["decode", "-o", "x"], ["decode", "--layer"], ["decode", "--layer", "bogus", "part.f3d"], ["decode", "--layer=bogus"], ["decode", "--out", "x", "part.f3d"],
    ["decode", "-ox.json", "part.CATPart"], ["decode", "-o=x.json", "part.CATPart"], ["decode", "--output=x.json", "part.CATPart"], ["decode", "-hx"], ["decode", "-h=1"], ["decode", "--overwrite=1", "a"],
    ["decode", "part.CATPart", "extra", "--bogus"], ["--bogus", "decode", "part.CATPart", "--other"], ["decode", "--", "-x"], ["decode", "-1"], ["decode", "--stream", "-5", "part.f3d"], ["decode", "--stream", "--", "part.f3d"],
    ["decode", "part.CATPart", "-o", "exists.json"], ["decode", "part.CATPart", "-o", "exists.json", "--overwrite"], ["decode", "part.CATPart", "-o", "link.json", "--overwrite"], ["decode", "part.CATPart", "-o", "new.json", "--overwrite"],
    ["decode", "part.CATPart", "-o", "nowhere/x.json"], ["decode", "part.CATPart", "-o", "exists.json/x.json"], ["decode", "part.CATPart", "-o", "empty"], ["decode", "part.CATPart", "-o", "empty", "--overwrite"], ["decode", "part.CATPart", "-o", ""],
    ["decode", "part.CATPart", "-o", "part.CATPart"], ["decode", "part.CATPart", "-o", "./empty/../part.CATPart", "--overwrite"], ["decode", "part.CATPart", "-o", "hard.CATPart"], ["decode", "part.CATPart", "-o", "soft.CATPart", "--overwrite"],
    ["decode", "part.CATPart", "-o", "loop"], ["decode", "part.CATPart", "-o", "~/x.json"], ["decode", "part.CATPart", "-o", "it's.json"], ["decode", "missing.CATPart", "-o", "x.json"], ["decode", "bad.f3d", "-o", "x.json"],
    ["decode", "~/doc.json"], ["decode", "~"], ["decode", "~/missing"], ["decode", "locked.json"], ["decode", "locked.json", "--from", "interchange.json"], ["decode", "locked.json", "--from", "catia.v5"], ["decode", "locked.json", "--layer", "container", "--from", "f3d"],
    ["decode", "loop"], ["decode", ""], ["decode", "."], ["decode", "part.CATPart/."], ["decode", ".//part.CATPart"], ["decode", "empty/../part.CATPart"], ["decode", "part.CATPart/../part.CATPart"],
    ["decode", "part.CATPart", "--from", "bogus"], ["decode", "part.CATPart", "--from", ""], ["decode", "part.CATPart", "--from", "it's"], ["decode", "part.CATPart", "--configuration", "x"], ["decode", "part.CATPart", "--configuration", ""], ["decode", "doc.json", "--configuration", "x"], ["decode", "doc.json"],
    ["decode", "part.f3d", "--layer", "container"], ["decode", "part.f3d", "--layer", "container", "-o", "x.json"], ["decode", "part.SLDPRT", "--layer", "container"], ["decode", "part.SLDPRT", "--layer", "container", "--from", "SLDASM"], ["decode", "bad.sldprt", "--layer", "container"], ["decode", "bad.f3d", "--layer", "container"],
    ["decode", "part.f3d", "--layer", "container", "--from", "sldprt"], ["decode", "part.CATPart", "--layer", "container"], ["decode", "part.CATPart", "--layer", "container", "--from", "f3d"], ["decode", "part.f3d", "--layer", "container", "--stream", "nope"], ["decode", "part.SLDPRT", "--layer", "container", "--stream", "nope"],
    ["decode", "part.f3d", "--layer", "container", "--stream", ""], ["decode", "part.SLDPRT", "--layer", "container", "--stream", "Header2"], ["decode", "part.SLDPRT", "--layer", "container", "--stream", "Contents/Config-0"],
    ["decode", "part.f3d", "--stream", "x"], ["decode", "part.f3d", "--partial", "--layer", "container"], ["decode", "part.f3d", "--configuration", "", "--layer", "container"], ["decode", "part.f3d", "--partial", "--layer", "native", "--stream", "x"], ["decode", "part.f3d", "--layer", "native", "--stream", "x"],
    ["decode", "part.CATPart", "--layer", "native"], ["decode", "missing", "--layer", "native", "--partial"],
]
KHelp = [[Name, Flag] for Name in ("convert", "decode", "compare", "prepare-fusion", "publish-fusion", "research", "run") for Flag in ("-h", "--help", "--bogus")] + [
    ["--", "compare", "-h"], ["--", "compare"], ["--", "compare", "a", "b"], ["--bogus", "compare"], ["convert"], ["convert", "a"], ["prepare-fusion", "a"], ["publish-fusion", "a", "b"], ["prepare-fusion", "a", "b", "--finish-mode", "x"], ["convert", "a", "b", "c"],
    ["convert", "doc.json", "x.bogus"], ["convert", "doc.json", "x"], ["convert", "doc.json", "x.sldasm"], ["convert", "doc.json", "x.json"], ["convert", "doc.json", "x.FCStd"], ["convert", "doc.json", "x.f3d"], ["convert", "doc.json", "x.SLDPRT"],
    ["convert", "doc.json", "x.catpart"], ["convert", "doc.json", "x", "--to", "bogus"], ["convert", "doc.json", "x", "--to", "f3d"], ["convert", "doc.json", "x", "--to", "SLDPRT"], ["convert", "doc.json", "x", "--to", ""], ["convert", "doc.json", "x.json", "--from", "bogus"],
    ["convert", "doc.json", "x.json", "--from", ""], ["convert", "doc.json", "x.json", "--from", "catia.v5"], ["convert", "doc.json", "x.json", "--configuration", "x"], ["convert", "doc.json", "exists.json"], ["convert", "bad.f3d", "x.json"], ["convert", "bad.sldprt", "x.FCStd"],
    ["convert", "part.CATPart", "x.FCStd"], ["convert", "part.CATPart", "x.SLDPRT"], ["convert", "part.SLDPRT", "x.SLDPRT"], ["convert", "part.SLDPRT", "x.f3d"], ["convert", "part.f3d", "x.json"], ["convert", "part.f3d", "x.f3d", "--native-measurement", "doc.json"],
    ["convert", "part.SLDPRT", "y.SLDPRT", "--native-measurement", "missing"], ["convert", "part.SLDPRT", "y.SLDPRT", "--native-measurement", "./y.SLDPRT"], ["convert", "part.SLDPRT", "y.SLDPRT", "--native-measurement", "bad.f3d"], ["convert", "part.SLDPRT", "y.FCStd", "--native-measurement", "doc.json"],
    ["convert", "missing", "b"], ["convert", "part.CATPart", "hard.CATPart"], ["prepare-fusion", "missing", "b"], ["publish-fusion", "missing", "b", "c", "d", "--evidence", "e"], ["publish-fusion", "doc.json", "b", "c", "doc.json", "--evidence", "e"],
]
KRoot = ["--root", "checkout"]
KResearch = [
    ["research"], ["research", "solidworks"], ["research", "--root"], ["research", *KRoot], ["research", *KRoot, "bogus"], ["research", "--root", "empty", "solidworks"], ["research", "--root", "empty", "compare"], ["research", "--root", "~", "solidworks"], ["research", "--root", "", "api"],
    ["research", *KRoot, "solidworks"], ["research", *KRoot, "solidworks", "a", "-b", "--c=d", "--", "e"], ["research", *KRoot, "--offline", "solidworks", "x"], ["research", *KRoot, "solidworks", "--help"], ["research", *KRoot, "solidworks", "--ro=x"], ["research", *KRoot, "solidworks", "--root", "x"],
    ["research", *KRoot, "--offline", "solidworks", "--native-verify"], ["research", *KRoot, "--offline", "solidworks", "--nat=1"], ["research", *KRoot, "--offline", "corpus"], ["research", *KRoot, "fusion"], ["research", *KRoot, "fusion", "-h"], ["research", *KRoot, "--offline", "fusion"], ["research", *KRoot, "codec-patch", "--root", "x"],
    ["research", *KRoot, "compare", "a", "b"], ["research", *KRoot, "corpus"], ["research", *KRoot, "encoder-round-trip", "q"], ["research", *KRoot, "controller"], ["research", *KRoot, "api"], ["research", *KRoot, "--", "codec-patch", "--", "x"], ["research", *KRoot, "codec-patch", "--", "x", "--", "y"],
    ["run"], ["run", "auto"], ["run", *KRoot, "auto", "x"], ["run", *KRoot, "--offline", "auto"], ["run", *KRoot, "fusion", "x"], ["run", *KRoot, "solidworks", "--programme", "x"], ["run", *KRoot, "solidworks", "x"], ["run", "solidworks"], ["run", "fusion"], ["run", "solidworks", "--help"], ["run", "fusion", "--input", "x"],
    ["run", "solidworks", "--directory", "d"], ["run", "solidworks", "--catalogue=x"], ["run", "fusion", "--fusion-catalogue", "x", "y"], ["compare"], ["compare", "a"], ["compare", "left", "right", "extra"], ["compare", "left", "right", "--unit", "yd"], ["compare", "left", "right", "--u", "mm"], ["compare", "left", "right", "--le", "mm"],
    ["compare", "left", "right"], ["compare", "left", "right", *KRoot], ["compare", "left", "right", *KRoot, "-o", "out"], ["compare", "plain", "plain", *KRoot, "-oout", "--unit=in"], ["compare", "left", "mixed", *KRoot], ["compare", "left", "missing", *KRoot], ["compare", "left", "/", *KRoot], ["compare", "left", "doc.json", *KRoot],
    ["compare", "left", "right", *KRoot, "--left-unit", "mm"], ["compare", "left", "right", *KRoot, "--left-unit", "mm", "--right-unit", "in"], ["compare", "left", "right", *KRoot, "--left-unit", "mm", "--right-unit", "in", "--unit", "mm"], ["compare", "x", "y", *KRoot, "--pattern", "*.j", "--tolerances", "t//u"], ["compare", "empty", "empty", *KRoot],
]
KDefaults = [
    "", "[]", "{", "{}", '{"schema_version": 1}', '{"schema_version": true, "formats": {}}', '{"schema_version": 1, "formats": []}', '{"schema_version": 1, "formats": {}}', '{"schema_version": 1, "formats": {"solidworks": null}}', '{"schema_version": 1, "formats": {"solidworks": 1}}',
    '{"schema_version": 1, "formats": {"solidworks": {"root": "ROOT", "output_root": "~/runs", "options": {"--catalogue": "~/c", "--fast": true, "--slow": false, "--n": "5"}}}}', '{"schema_version": 1, "formats": {"solidworks": {"root": "checkout", "output_root": "/x", "options": {}}}}',
    '{"schema_version": 1, "formats": {"solidworks": {"root": "ROOT", "output_root": "~x/y", "options": {}}}}', '{"schema_version": 1, "formats": {"solidworks": {"root": "ROOT", "output_root": "/x/", "options": {"-x": "1"}}}}', '{"schema_version": 1, "formats": {"solidworks": {"root": "ROOT", "output_root": "/x/", "options": {"--root": "1"}}}}',
    '{"schema_version": 1, "formats": {"solidworks": {"root": "ROOT", "output_root": "/x/", "options": {"--a": 1}}}}', '{"schema_version": 1, "formats": {"solidworks": {"root": "ROOT", "output_root": "/x/", "options": {"--a": ""}}}}', " " * 65537,
]


class Case:
    def __init__(self, Args: list[str], Prepare: Callable[[Path], None] | None = None, Environ: dict[str, str] | None = None, Folder: str = ".", During: Callable[[subprocess.Popen[bytes], Path], None] | None = None) -> None:
        self.Args, self.Prepare, self.Environ, self.Folder, self.During = Args, Prepare, Environ or {}, Folder, During


def WriteDefaults(Text: str) -> Callable[[Path], None]:
    def Write(Root: Path) -> None:
        (Root / "home/.kit").mkdir()
        (Root / "home/.kit/RunDefaults.json").write_text(Text.replace("ROOT", str(Root / "checkout")))

    return Write


def Cases() -> Iterator[Case]:
    for Args in [*KDecode, *KHelp, *KResearch]:
        yield Case(Args)
    for Text in KDefaults:
        yield Case(["run", "solidworks", "x"], WriteDefaults(Text))
    for Args in (["run", "solidworks"], ["run", "fusion", "--slow", "1"], ["compare", "../left", "../right"], ["compare", "re", "src"]):
        yield Case(Args, Folder="checkout")
    for Value in ("checkout", "ROOT/checkout", "/usr", "empty", "~/x", ""):
        yield Case(["run", "solidworks", "x"], Environ={"KIT_RESEARCH_CHECKOUT": Value})
    for Value in ("/etc/passwd", "~/none.json", "home/doc.json", ""):
        yield Case(["run", "solidworks", "x"], Environ={"KIT_RUN_DEFAULTS": Value})
    for Number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT, signal.SIGUSR1, signal.SIGUSR2):
        yield Case(["research", *KRoot, "supervisor"], During=SendWhenReady(Number))


def RunOne(Program: str, Item: Case, Base: Path, Corpus: Path, Python: str) -> KResult:
    # Both programs see the same path, one after the other, so that messages with paths agree.
    shutil.rmtree(Base, ignore_errors=True)
    Base.mkdir()
    BuildTree(Base, Corpus)
    if Item.Prepare:
        Item.Prepare(Base)
    Environ = {Key: Value for Key, Value in os.environ.items() if not Key.startswith("KIT_")}
    Environ |= {"COLUMNS": "80", "NO_COLOR": "1", "LC_ALL": "C.UTF-8", "HOME": str(Base / "home"), "KIT_PYTHON": Python, "PYTHONDONTWRITEBYTECODE": "1"}
    Environ |= {Key: Value.replace("ROOT", str(Base)) for Key, Value in Item.Environ.items()}
    with subprocess.Popen([Program, *Item.Args], cwd=Base / Item.Folder, env=Environ, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as Process:
        if Item.During:
            Item.During(Process, Base)
        Out, Err = Process.communicate(timeout=50)
    return Process.returncode, KRandom.sub(b"RANDOM", Out), KRandom.sub(b"RANDOM", Err), Snapshot(Base)


def Differences(Want: KResult, Got: KResult) -> Iterator[str]:
    for Name, Left, Right in zip(("exit", "stdout", "stderr"), Want, Got):
        if Left != Right:
            yield f"  {Name}\n    python {Left!r:.500}\n    blood  {Right!r:.500}"
    for Name in sorted(Want[3].keys() | Got[3].keys()):
        if Want[3].get(Name) != Got[3].get(Name):
            yield f"  file {Name}\n    python {Want[3].get(Name)!r:.200}\n    blood  {Got[3].get(Name)!r:.200}"


def MainEntry() -> int:
    Parser = argparse.ArgumentParser()
    for Name in ("Python", "Blood", "Corpus"):
        Parser.add_argument(Name, type=Path)
    Parser.add_argument("--only", default="")
    Parser.add_argument("--part", default="1/1")
    Parser.add_argument("--verbose", action="store_true")
    Options = Parser.parse_args()
    Chosen = [Item for Item in Cases() if Options.only in " ".join(Item.Args)]
    Part, Parts = map(int, Options.part.split("/"))
    Chosen = Chosen[Part - 1 :: Parts]
    Interpreter = str(Path(sys.prefix) / "bin/python")
    Counts = {"match": 0, "refused": 0, "refused where Python crashes": 0, "failed": 0}
    with tempfile.TemporaryDirectory() as Name:

        def RunBoth(Index: int) -> tuple[KResult, KResult]:
            Base = Path(Name) / str(Index)
            Want = RunOne(str(Options.Python.absolute()), Chosen[Index], Base, Options.Corpus, Interpreter)
            return Want, RunOne(str(Options.Blood.absolute()), Chosen[Index], Base, Options.Corpus, Interpreter)

        with ThreadPoolExecutor(2) as Pool:
            Results = list(Pool.map(RunBoth, range(len(Chosen))))
    for Item, (Want, Got) in zip(Chosen, Results):
        Crashed = b"Traceback (most recent call last)" in Want[2] and Item.Args[-1] != "api"
        State = "match" if Want == Got else "failed"
        if Got[0] == 70:
            State = "refused where Python crashes" if Crashed else "refused"
        Counts[State] += 1
        if State == "failed" or (State == "refused" and Options.verbose):
            print(State.upper(), Item.Args, Item.Environ or "", Item.Folder if Item.Folder != "." else "")
            print("\n".join(Differences(Want, Got)) if State == "failed" else f"  {Got[2]!r}\n  python {Want[:3]!r:.300}")
    print(f"{len(Chosen)} cases: " + ", ".join(f"{Value} {Key}" for Key, Value in Counts.items()))
    return 1 if Counts["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(MainEntry())
