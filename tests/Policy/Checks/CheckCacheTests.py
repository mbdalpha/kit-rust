import subprocess as Subprocess
import sys as System
from os import environ as KEnvironment
from pathlib import Path as FilePath

from pytest import mark as TestMark

from tests.Policy.ShardPlanTests import RunGit, WriteSuite

# child programs must load the real checkers while they inspect the sample repository
KRootPath = FilePath(__file__).resolve().parents[3]

# the sample script logs each run and can edit the tree to imitate a busy author
KSampleTree = """
=== .gitignore
__pycache__/
=== uv.lock
one
=== .github/scripts/VerifySkills.sh
echo ran >> "$RUN_LOG"
if [ -n "$EDIT_FILE" ]; then echo "VALUE = 9" > "$EDIT_FILE"; fi
=== src/First.py
VALUE = 1
=== src/Second.py
from First import VALUE
OTHER = VALUE + 1
=== src/Third.py
THIRD = 3
=== data/used.txt
1
=== tests/ReadTests.py
def test_reads():
    assert open("data/used.txt").read()
=== tests/PlainTests.py
def test_plain():
    assert True
"""


# a real commit lets the runner read the same git state as in a normal checkout
def MakeTree(TmpPath: FilePath) -> FilePath:
    TreePath = TmpPath / "Tree"
    TreePath.mkdir()
    _ = RunGit(["init", "-q"], TreePath)
    WriteSuite(TreePath, KSampleTree)
    _ = RunGit(["add", "-A"], TreePath)
    _ = RunGit(["commit", "-q", "-m", "tree"], TreePath)
    return TreePath


# the public command is the boundary because authors and automation both start it
def RunCheck(
    TreePath: FilePath, ArgList: list[str], EditFile: str = ""
) -> tuple[int, str]:
    Result = Subprocess.run(
        [System.executable, "-m", "tools.CheckCache.RunChecks", *ArgList],
        cwd=TreePath,
        env={
            **KEnvironment,
            "PYTHONPATH": str(KRootPath),
            "RUN_LOG": str(TreePath.parent / "Runs"),
            "EDIT_FILE": EditFile,
        },
        stdout=Subprocess.PIPE,
        stderr=Subprocess.STDOUT,
        text=True,
        check=False,
        timeout=120,
    )
    return Result.returncode, Result.stdout


# an edit may only repeat its own file while a finding must return on every run
def CheckFileReuse(TmpPath: FilePath) -> None:
    TreePath = MakeTree(TmpPath)
    FirstPath = TreePath / "src/First.py"
    assert RunCheck(TreePath, ["Replays"]) == (0, "Replays: passed, 3 of 3 files\n")
    assert "nothing changed" in RunCheck(TreePath, ["Replays"])[1]
    _ = FirstPath.write_text("VALUE = 2\n")
    _ = (TreePath / "src/New.py").write_text("NEW = 1\n")
    assert RunCheck(TreePath, ["Replays"]) == (0, "Replays: passed, 2 of 4 files\n")
    _ = FirstPath.write_text("VALUE = (\n")
    for _ in range(2):
        Status, Output = RunCheck(TreePath, ["Replays"])
        assert Status == 1
        assert "First.py" in Output
        assert "FAILED, 1 of 4 files" in Output
    _ = FirstPath.write_text("VALUE = 2\n")
    assert RunCheck(TreePath, ["Replays"])[0] == 0
    _ = (TreePath / "uv.lock").write_text("two\n")
    assert RunCheck(TreePath, ["Replays"]) == (0, "Replays: passed, 4 of 4 files\n")


# a result measured during an edit describes neither version so it must not be kept
@TestMark.skipif(System.platform == "win32", reason="the sample check is a bash script")
def CheckBusyEdit(TmpPath: FilePath) -> None:
    TreePath = MakeTree(TmpPath)
    FirstPath = TreePath / "src/First.py"
    LogPath = TmpPath / "Runs"
    assert RunCheck(TreePath, ["Skills"], str(FirstPath))[0] == 0
    _ = FirstPath.write_text("VALUE = 1\n")
    assert RunCheck(TreePath, ["Skills"])[0] == 0
    assert LogPath.read_text().count("ran") == 2
    assert "nothing changed" in RunCheck(TreePath, ["Skills"])[1]
    assert LogPath.read_text().count("ran") == 2


# a changed definition must reach every file that imports it because types travel with it
def CheckImports(TmpPath: FilePath) -> None:
    TreePath = MakeTree(TmpPath)
    assert "5 of 5 files" in RunCheck(TreePath, ["Pyright"])[1]
    _ = (TreePath / "src/Third.py").write_text("THIRD = 4\n")
    assert "passed, 1 of 5 files" in RunCheck(TreePath, ["Pyright"])[1]
    _ = (TreePath / "src/First.py").write_text("VALUE = 'text'\n")
    Status, Output = RunCheck(TreePath, ["Pyright"])
    assert Status == 1
    assert "src/Second.py:2" in Output
    assert "FAILED, 2 of 5 files" in Output


# a test module may be skipped only while every file that it read is unchanged
def CheckTestReuse(TmpPath: FilePath) -> None:
    TreePath = MakeTree(TmpPath)
    TestArgs = ["--tests", "tests"]
    _ = (TreePath / "pytest.ini").write_text(
        "[pytest]\npython_files = *Tests.py\npythonpath = .\n"
    )
    assert "0 modules reused, 2 run" in RunCheck(TreePath, TestArgs)[1]
    assert RunCheck(TreePath, TestArgs) == (
        0,
        "Tests: passed, 2 modules reused, 0 run\n",
    )
    UsedPath = TreePath / "data/used.txt"
    _ = UsedPath.write_text("2\n")
    assert "1 modules reused, 1 run" in RunCheck(TreePath, TestArgs)[1]
    _ = UsedPath.write_text("")
    for _ in range(2):
        Status, Output = RunCheck(TreePath, TestArgs)
        assert Status == 1
        assert "FAILED, 1 modules reused, 1 run" in Output
