from __future__ import annotations

import os as OsLib
import platform as Platform
import sys as System

# these prefixes name every setting that can change a finding without changing a file
KSettingPrefixes = (
    "BLACK_",
    "FLAKE8",
    "KIT_",
    "LANG",
    "LC_",
    "MYPY",
    "PYRIGHT_",
    "PYTEST_",
    "PYTHON",
    "RUFF_",
    "ZIZMOR_",
)


# installed tool versions belong in every key because a new release can report new findings
def ReadEnviron() -> str:
    Lines = [System.version, Platform.platform(), str(System.flags.optimize)]
    for FolderText in System.path:
        if not FolderText.endswith("-packages") or not OsLib.path.isdir(FolderText):
            continue
        with OsLib.scandir(FolderText) as Entries:
            Lines.extend(
                f"{EntryInfo.name} {EntryInfo.stat().st_mtime_ns}"
                for EntryInfo in sorted(Entries, key=str)
                if EntryInfo.name.endswith((".dist-info", ".pth"))
            )
    Lines.extend(
        f"{NameText}={ValueText}"
        for NameText, ValueText in sorted(OsLib.environ.items())
        if NameText.startswith(KSettingPrefixes)
        and NameText != "PYTHONDONTWRITEBYTECODE"
    )
    return "\n".join(Lines)
