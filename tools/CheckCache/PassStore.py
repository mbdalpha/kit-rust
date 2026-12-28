from __future__ import annotations

import subprocess as Subprocess
from collections.abc import Iterable
from pathlib import Path as FilePath

# a bounded store keeps loading fast because old keys rarely match again
KStoreLimit = 200_000


# only passing keys are remembered so a finding is always computed and shown again
class PassStore:

    # worktrees share one folder because their keys never contain an absolute path
    def __init__(self, RootPath: FilePath) -> None:
        super().__init__()
        FolderText = Subprocess.check_output(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=RootPath,
            text=True,
        )
        self.FolderPath = FilePath(FolderText.strip()) / "KitChecks"
        self.FolderPath.mkdir(exist_ok=True)

    # a damaged line is harmless because it cannot equal a complete key
    def LoadKeys(self, NameText: str) -> set[str]:
        StorePath = self.FolderPath / NameText
        return set(StorePath.read_text().split()) if StorePath.is_file() else set()

    # appending keeps parallel runs from losing the keys that another run just added
    def SaveKeys(self, NameText: str, KeyList: Iterable[str]) -> None:
        StorePath = self.FolderPath / NameText
        Known = StorePath.read_text().split() if StorePath.is_file() else []
        if len(Known) > KStoreLimit:
            PartPath = StorePath.with_suffix(".partial")
            _ = PartPath.write_text("\n".join(Known[-KStoreLimit // 2 :]) + "\n")
            _ = PartPath.replace(StorePath)
        with StorePath.open("a", encoding="ascii") as StoreFile:
            _ = StoreFile.write("".join(f"{KeyText}\n" for KeyText in KeyList))
