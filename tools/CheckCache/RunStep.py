from __future__ import annotations

import subprocess as Subprocess
import sys as System
import textwrap as TextWrap
from pathlib import Path as FilePath


# reading the script from the workflow keeps local results equal to continuous integration
def ReadScript(WorkflowPath: FilePath) -> str:
    Sections = WorkflowPath.read_text(encoding="utf-8").split("<<'PYTHON'\n")
    if len(Sections) != 2:
        raise ValueError(f"{WorkflowPath} does not hold exactly one Python script")
    Lines = Sections[1].splitlines(keepends=True)
    EndLines = [
        Index for Index, LineText in enumerate(Lines) if LineText.strip() == "PYTHON"
    ]
    return TextWrap.dedent("".join(Lines[: EndLines[0]]))


# a separate interpreter keeps the script isolated exactly as the workflow runs it
def MainRun() -> int:
    WorkflowPath = FilePath(".github/workflows") / f"{System.argv[1]}.yml"
    ScriptText = ReadScript(WorkflowPath)
    return Subprocess.run(
        [System.executable, "-"], input=ScriptText, text=True, check=False
    ).returncode


if __name__ == "__main__":
    raise SystemExit(MainRun())
