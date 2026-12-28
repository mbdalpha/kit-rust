import subprocess as Subprocess
import sys as System
import sysconfig as SysConfig
from json import loads as LoadJson
from os import environ as KEnvironment
from pathlib import Path as FilePath

from pytest import mark as TestMark

from tests.Policy.ShardPlanTests import RunGit, WriteSuite

# child interpreters must resolve the same tracked tools as the parent session
KRootPath = FilePath(__file__).resolve().parents[3]

# each module starts processes in one way that tracking must either follow completely or refuse
KChildSuite = """
=== .gitignore
__pycache__/
=== pytest.ini
[pytest]
=== SampleHelper.py
VALUE = 4
=== cases/one.txt
1
=== StartTool.py
import subprocess, sys
def start(*words, **named):
    subprocess.run([sys.executable, *words], check=True, **named)
=== test_reads.py
from StartTool import start
def test_reads():
    start("-c", "assert open('cases/one.txt').read()")
=== test_imports.py
from StartTool import start
def test_imports():
    start("-c", "import SampleHelper")
=== test_nested.py
from StartTool import start
def test_nested():
    start("-c", "import subprocess, sys; subprocess.run([sys.executable, '-c', 'import os; os.listdir(\\"cases\\")'], check=True)")
=== test_forks.py
from StartTool import start
def test_forks():
    start("-c", "import os\\npid = os.fork()\\nif not pid:\\n open('cases/one.txt').read(); os._exit(0)\\nos.waitpid(pid, 0)")
=== test_cleans.py
import os, tempfile
def test_cleans():
    with tempfile.TemporaryDirectory() as folder:
        os.makedirs(os.path.join(folder, "nested", "deeper"))
=== test_isolated.py
import subprocess, sys
def test_isolated():
    subprocess.run([sys.executable, "-I", "-S", "-c", "open('cases/one.txt').read()"], check=True)
=== test_cleared.py
import subprocess, sys
def test_cleared():
    subprocess.run([sys.executable, "-c", "open('cases/one.txt').read()"], check=True, env={})
=== test_foreign.py
import subprocess
def test_foreign():
    subprocess.run(["git", "--version"], check=True)
=== test_masked.py
import multiprocessing, subprocess, sys
def test_masked():
    worker = multiprocessing.get_context("spawn").Process(target=print)
    worker.start()
    worker.join()
    subprocess.run([sys.executable, "-S", "-c", "open('cases/one.txt').read()"], check=True)
=== test_deep_foreign.py
import subprocess, sys
def test_deep_foreign():
    subprocess.run([sys.executable, "-c", "import subprocess; subprocess.run(['git', '--version'], check=True)"], check=True)
=== test_lingers.py
import subprocess, sys
def test_lingers():
    child = subprocess.Popen([sys.executable, "-c", "print(flush=True); import time; time.sleep(8)"], stdout=subprocess.PIPE)
    child.stdout.read(1)
"""


# a private environment lets the start hook be installed without touching the one that runs this test
def MakePython(WorkPath: FilePath) -> str:
    EnvPath = WorkPath / "Env"
    MakeArgs = [System.executable, "-m", "venv", "--without-pip", str(EnvPath)]
    _ = Subprocess.run(MakeArgs, check=True, timeout=60)
    Python = str(EnvPath / "bin" / "python")
    Folders = {SysConfig.get_paths()["purelib"], SysConfig.get_paths()["platlib"]}
    SiteText = "import site; print(site.getsitepackages()[0])"
    Site = Subprocess.run([Python, "-c", SiteText], check=True, capture_output=True)
    LinkPath = FilePath(Site.stdout.decode().strip()) / "Parent.pth"
    _ = LinkPath.write_text("\n".join(sorted(Folders)) + "\n", encoding="utf-8")
    return Python


# the tracked run and the cache step use the commands that the merge queue uses
def RecordSuite(WorkPath: FilePath, IsHooked: bool) -> dict[str, dict[str, object]]:
    SuitePath = WorkPath / "Suite"
    SuitePath.mkdir()
    _ = RunGit(["init", "-q"], SuitePath)
    WriteSuite(SuitePath, KChildSuite)
    _ = RunGit(["add", "-A"], SuitePath)
    _ = RunGit(["commit", "-q", "-m", "suite"], SuitePath)
    TreePath = WorkPath / "Tree.bin"
    _ = TreePath.write_bytes(RunGit(["ls-tree", "-r", "-z", "HEAD"], SuitePath))
    Python = MakePython(WorkPath)
    ShardEnv = {**KEnvironment, "PYTHONPATH": str(KRootPath)}
    HookArgs = [Python, "-m", "tools.TestShards.Reuse.Child.InstallHook"]
    if IsHooked:
        _ = Subprocess.run(HookArgs, cwd=KRootPath, env=ShardEnv, check=True)
    ReportPath = WorkPath / "Reports"
    TestArgs = [Python, "-m", "pytest", "-p", "no:cacheprovider", "--numprocesses", "2"]
    TestArgs += ["-p", "tools.TestShards.Reuse.Track.TrackHooks"]
    TestArgs += [f"--test-deps={ReportPath}", f"--report-log={ReportPath}/Shard.jsonl"]
    Tested = Subprocess.run(
        TestArgs,
        cwd=SuitePath,
        env=ShardEnv,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert Tested.returncode == 0, Tested.stdout + Tested.stderr
    PlanPath = WorkPath / "Plan.json"
    Names = ListTests(Tested.stdout, SuitePath)
    PlanText = '{"Shards":[{"Index":1,"Estimate":1.0,"TestIds":[%s]}]}' % ",".join(
        f'"{NameText}.py::{NameText}"' for NameText in Names
    )
    _ = PlanPath.write_text(PlanText, encoding="utf-8")
    CachePath = WorkPath / "Cache.json"
    CacheArgs = [Python, "-m", "tools.TestShards.Reuse.Cache.BuildCache"]
    CacheArgs += ["--plan", str(PlanPath), "--reports", str(ReportPath)]
    CacheArgs += ["--tree", str(TreePath), "--run", "1", "--output", str(CachePath)]
    Built = Subprocess.run(
        CacheArgs, cwd=KRootPath, env=ShardEnv, capture_output=True, text=True
    )
    assert Built.returncode == 0 and CachePath.is_file(), Built.stdout + Built.stderr
    Modules: dict[str, dict[str, object]] = LoadJson(CachePath.read_text())["Modules"]
    return Modules


# the roster comes from the files so a module that silently vanished cannot pass unnoticed
def ListTests(OutputText: str, SuitePath: FilePath) -> list[str]:
    Names = sorted(ItemPath.stem for ItemPath in SuitePath.glob("test_*.py"))
    assert f"{len(Names)} passed" in OutputText
    return Names


# complete records become reusable while every way to hide a process keeps its module fresh
@TestMark.skipif(System.platform == "win32", reason="the queue tracks only on Linux")
def CheckChildReads(TmpPath: FilePath) -> None:
    Modules = RecordSuite(TmpPath, IsHooked=True)
    assert sorted(Modules) == [
        "test_cleans.py",
        "test_forks.py",
        "test_imports.py",
        "test_nested.py",
        "test_reads.py",
    ]
    assert "cases/one.txt" in ReadNames(Modules, "test_reads.py", "Files")
    assert "cases/one.txt" in ReadNames(Modules, "test_forks.py", "Files")
    assert "SampleHelper.py" in ReadNames(Modules, "test_imports.py", "Files")
    assert "cases" in ReadNames(Modules, "test_nested.py", "Folders")


# entry sections are maps so their keys are the recorded names
def ReadNames(
    Modules: dict[str, dict[str, object]], ModKey: str, Section: str
) -> list[str]:
    Members = Modules[ModKey][Section]
    assert isinstance(Members, dict)
    return [str(NameText) for NameText in Members]


# an environment without the start hook must keep the former rule for every process
@TestMark.skipif(System.platform == "win32", reason="the queue tracks only on Linux")
def CheckMissingHook(TmpPath: FilePath) -> None:
    assert sorted(RecordSuite(TmpPath, IsHooked=False)) == ["test_cleans.py"]
