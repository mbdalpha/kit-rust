import subprocess as Subprocess
import sys as System
from json import loads as LoadJson
from os import environ as KEnvironment
from pathlib import Path as FilePath

from pytest import mark as TestMark

from tests.Policy.ShardPlanTests import RunGit

# the real workflow scripts are the boundary under test
KScripts = FilePath(__file__).resolve().parents[3] / ".github/scripts/History"

# shell and git behavior differ on windows while the queue scans only on linux
KLinuxOnly = TestMark.skipif(
    System.platform == "win32", reason="the queue scans only on Linux"
)


# one commit per call keeps every history step visible in the scenario
def Commit(RepoPath: FilePath, NameText: str, Token: str = "") -> str:
    _ = (RepoPath / NameText).write_text(
        f"{NameText}\ntoken={Token}\n" if Token else NameText
    )
    _ = RunGit(["add", "-A"], RepoPath)
    _ = RunGit(["commit", "-q", "-m", NameText], RepoPath)
    return RunGit(["rev-parse", "HEAD"], RepoPath).decode().strip()


# every scan reports its output and the exact commits that reached the scanner
def RunScan(
    RepoPath: FilePath,
    RecordPath: FilePath,
    KeyText: str = "key",
    **Extra: str,
) -> tuple[Subprocess.CompletedProcess[str], list[str]]:
    WorkPath = RepoPath.parent
    LogPath = WorkPath / "Scanned.txt"
    _ = LogPath.write_text("")
    ToolPath = WorkPath / "Scanner"
    FakePath = FilePath(__file__).with_name("FakeScanner.sh")
    _ = ToolPath.write_text(f'#!/usr/bin/env bash\nexec bash "{FakePath}" "$@"\n')
    ToolPath.chmod(0o755)
    Words = ["bash", str(KScripts / "ScanVerified.sh"), str(ToolPath), KeyText]
    Result = Subprocess.run(
        [*Words, str(RecordPath), str(WorkPath / "Next.json")],
        cwd=RepoPath,
        env={**KEnvironment, "SCAN_LOG": str(LogPath), **Extra},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    return Result, LogPath.read_text().split()


# a fresh repository starts with one candidate so later runs always have something to check again
def StartRepo(TmpPath: FilePath) -> tuple[FilePath, FilePath, str]:
    RepoPath = TmpPath / "Repo"
    RepoPath.mkdir()
    _ = RunGit(["init", "-q", "-b", "main"], RepoPath)
    _ = Commit(RepoPath, "First")
    Holder = Commit(RepoPath, "Holder", "one")
    _ = Commit(RepoPath, "Third")
    Result, Scanned = RunScan(RepoPath, TmpPath / "Missing.json")
    assert Result.returncode == 0, Result.stderr
    assert len(set(Scanned)) == 3
    RecordPath = (TmpPath / "Next.json").rename(TmpPath / "Record.json")
    return RepoPath, RecordPath, Holder


# known commits stay unscanned while each known candidate is still checked against the outside world
@KLinuxOnly
def CheckKnown(TmpPath: FilePath) -> None:
    RepoPath, RecordPath, Holder = StartRepo(TmpPath)
    Result, Scanned = RunScan(RepoPath, RecordPath)
    assert Result.returncode == 0 and Scanned == [Holder], Result.stderr
    assert "verified" not in Result.stdout
    Revived, _ = RunScan(RepoPath, RecordPath, LIVE_TOKEN="one")
    assert f"Found verified Fixture secret in commit {Holder}" in Revived.stdout


# new commits on any branch must reach the scanner and produce the same record as a complete scan
@KLinuxOnly
def CheckNewHistory(TmpPath: FilePath) -> None:
    RepoPath, RecordPath, Holder = StartRepo(TmpPath)
    _ = RunGit(["checkout", "-q", "-b", "side", "HEAD~2"], RepoPath)
    SideCommit = Commit(RepoPath, "Side", "two")
    _ = RunGit(["checkout", "-q", "main"], RepoPath)
    MainCommit = Commit(RepoPath, "Fourth", "one")
    Result, Scanned = RunScan(RepoPath, RecordPath)
    assert Result.returncode == 0, Result.stderr
    assert {SideCommit, MainCommit} <= set(Scanned) and Holder not in Scanned
    Partial = LoadJson((TmpPath / "Next.json").read_text())
    _ = RunScan(RepoPath, TmpPath / "Missing.json")
    assert Partial == LoadJson((TmpPath / "Next.json").read_text())


# a changed key or a failing scanner must never pass on the strength of an old record
@KLinuxOnly
def CheckRefused(TmpPath: FilePath) -> None:
    RepoPath, RecordPath, _ = StartRepo(TmpPath)
    Changed, Scanned = RunScan(RepoPath, RecordPath, "other")
    assert Changed.returncode == 0 and len(set(Scanned)) == 3
    (TmpPath / "Next.json").unlink()
    Broken, _ = RunScan(RepoPath, RecordPath, BROKEN_SCANNER="1")
    assert Broken.returncode != 0
    assert not (TmpPath / "Next.json").exists()


# the commit list trusts only a record whose tip is an ancestor and whose rules are identical
@KLinuxOnly
def CheckCommitList(TmpPath: FilePath) -> None:
    RepoPath, _, Holder = StartRepo(TmpPath)
    RecordPath = TmpPath / "Tip.json"
    OutputPath = TmpPath / "Commits"
    Words = ["bash", str(KScripts / "ListCommits.sh")]
    for KeyText, TipCommit, Expected in (
        ("key", Holder, 1),
        ("other", Holder, 3),
        ("key", "0" * 40, 3),
    ):
        _ = RecordPath.write_text(f'{{"Version":1,"Key":"key","Tip":"{TipCommit}"}}')
        _ = Subprocess.run(
            [*Words, KeyText, str(RecordPath), str(OutputPath)],
            cwd=RepoPath,
            check=True,
        )
        assert len(OutputPath.read_text().split()) == Expected


# a scanner that reports an error but exits cleanly must fail because it may have read nothing
@KLinuxOnly
@TestMark.parametrize(
    "LogText,IsPassing", (("INF 1 commits scanned.", True), ("ERR stderr", False))
)
def CheckScanError(TmpPath: FilePath, LogText: str, IsPassing: bool) -> None:
    RepoPath, _, Holder = StartRepo(TmpPath)
    ToolPath = TmpPath / "Leaks"
    _ = ToolPath.write_text(f'#!/usr/bin/env bash\necho "3:40AM {LogText}" >&2\n')
    ToolPath.chmod(0o755)
    _ = (TmpPath / "Commits").write_text(Holder + "\n")
    Words = ["bash", str(KScripts / "ScanCommits.sh"), str(ToolPath), "Config"]
    Result = Subprocess.run([*Words, str(TmpPath / "Commits")], cwd=RepoPath)
    assert (Result.returncode == 0) is IsPassing


# a partial clone must hold every needed file version before a scanner reads it offline
@KLinuxOnly
def CheckPartial(TmpPath: FilePath) -> None:
    RepoPath, RecordPath, _ = StartRepo(TmpPath)
    for NameText in ("uploadpack.allowFilter", "uploadpack.allowAnySHA1InWant"):
        _ = RunGit(["config", NameText, "true"], RepoPath)
    Fresh = Commit(RepoPath, "Fresh", "two")
    ClonePath = TmpPath / "Partial"
    CloneArgs = ["clone", "-q", "--filter=blob:none", "--no-checkout"]
    _ = RunGit([*CloneArgs, RepoPath.as_uri(), str(ClonePath)], TmpPath)
    Result, Scanned = RunScan(ClonePath, RecordPath)
    assert Result.returncode == 0, Result.stderr
    assert Fresh in Scanned
    Record = LoadJson((TmpPath / "Next.json").read_text())
    assert len(Record["Candidates"]) == 2
