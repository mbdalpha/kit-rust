import subprocess as Subprocess
import sys as System
import sysconfig as SysConfig
from json import loads as LoadJson
from os import environ as KEnvironment
from pathlib import Path as FilePath
from typing import cast as CastValue

from pytest import mark as TestMark

from tests.Policy.ShardPlanTests import RunGit, WriteSuite
from tests.Policy.Shards.ChildSuite import KChildSuite

# child interpreters must resolve the same tracked tools as the parent session
KRootPath = FilePath(__file__).resolve().parents[3]


# a private environment lets the start hook be installed without touching the one that runs this test
def MakePython(WorkPath: FilePath) -> str:
    EnvPath = WorkPath / "Env"
    MakeArgs = [System.executable, "-m", "venv", "--without-pip", str(EnvPath)]
    _ = Subprocess.run(MakeArgs, check=True, timeout=60)
    Python = str(EnvPath / "bin" / "python")
    Folders = {SysConfig.get_paths()["purelib"], SysConfig.get_paths()["platlib"]}
    SiteText = "import site; print(site.getsitepackages()[0])"
    SiteInfo = Subprocess.run([Python, "-c", SiteText], check=True, capture_output=True)
    LinkPath = FilePath(SiteInfo.stdout.decode().strip()) / "Parent.pth"
    _ = LinkPath.write_text("\n".join(sorted(Folders)) + "\n", encoding="utf-8")
    return Python


# the arguments match the queue so the recorded files have the same form
def ListTestArgs(Python: str, ReportPath: FilePath) -> list[str]:
    TestArgs = [Python, "-m", "pytest", "-p", "no:cacheprovider", "--numprocesses", "2"]
    TestArgs += ["-p", "tools.TestShards.Reuse.Track.TrackHooks"]
    return [
        *TestArgs,
        f"--test-deps={ReportPath}",
        f"--report-log={ReportPath}/Shard.jsonl",
    ]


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
    TestArgs = ListTestArgs(Python, ReportPath)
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
    VerifyCanary(TmpPath, sorted(Modules))


# a complete match must still run one module because an empty matrix would prove nothing
def VerifyCanary(WorkPath: FilePath, ModKeys: list[str]) -> None:
    Collected = WorkPath / "Collected.txt"
    TestIds = [f"{ModKey}::{ModKey.removesuffix('.py')}" for ModKey in ModKeys]
    CountText = f"{len(TestIds)} tests collected in 0.10s"
    _ = Collected.write_text("\n".join([*TestIds, "", CountText]) + "\n")
    PlanPath = WorkPath / "Reuse.json"
    PlanArgs = [str(WorkPath / "Env/bin/python"), "-m", "tools.TestShards.PlanShards"]
    PlanArgs += ["--collected", str(Collected), "--max-tests", "100"]
    PlanArgs += ["--cache", str(WorkPath / "Cache.json")]
    PlanArgs += ["--tree", str(WorkPath / "Tree.bin"), "--output", str(PlanPath)]
    Planned = Subprocess.run(PlanArgs, cwd=KRootPath, capture_output=True, text=True)
    assert Planned.returncode == 0, Planned.stdout + Planned.stderr
    PlanData = LoadJson(PlanPath.read_text())
    assert [Shard["TestIds"] for Shard in PlanData["Shards"]] == [TestIds[:1]]
    assert sorted(PlanData["Reused"]["Outcomes"]) == TestIds[1:]


# entry sections are maps so their keys are the recorded names
def ReadNames(
    Modules: dict[str, dict[str, object]], ModKey: str, Section: str
) -> list[str]:
    Members = Modules[ModKey][Section]
    assert isinstance(Members, dict)
    return list(CastValue(dict[str, object], Members))


# an environment without the start hook must keep the former rule for every process
@TestMark.skipif(System.platform == "win32", reason="the queue tracks only on Linux")
def CheckNoHook(TmpPath: FilePath) -> None:
    assert sorted(RecordSuite(TmpPath, IsHooked=False)) == ["test_cleans.py"]
