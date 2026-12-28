from __future__ import annotations

import hashlib as HashLib
import os as OsLib
import subprocess as Subprocess
from pathlib import Path as FilePath

from tools.CheckCache.FileState import FileState

# ignored sources still reach type checkers and imports so these folders are listed without ignore rules
KSourceRoots = ("src", "Cli", "tests", "tools", "typings", ".github")

# bytecode and environments are excluded because the environment has its own fingerprint
KOutputs = ("--exclude=__pycache__", "--exclude=.venv")


# git object identities let edited files compare equal to the same committed bytes
def HashContent(TargetPath: FilePath) -> str:
    if TargetPath.is_symlink():
        DataBytes = OsLib.fsencode(TargetPath.readlink())
    elif TargetPath.is_file():
        DataBytes = TargetPath.read_bytes()
    else:
        return ""
    HeaderBytes = b"blob %d\0" % len(DataBytes)
    return HashLib.sha1(HeaderBytes + DataBytes, usedforsecurity=False).hexdigest()


# a parallel start matters because every cached run waits for these listings
def StartList(RootPath: FilePath, ArgList: tuple[str, ...]) -> Subprocess.Popen[bytes]:
    return Subprocess.Popen(
        ["git", "ls-files", "-z", *ArgList], cwd=RootPath, stdout=Subprocess.PIPE
    )


# a failed listing must stop the run because missing names would look like unchanged files
def FinishList(Listing: Subprocess.Popen[bytes]) -> list[str]:
    DataBytes = Listing.communicate()[0]
    if Listing.returncode:
        raise OSError("git could not list the repository files")
    return [OsLib.fsdecode(LineText) for LineText in DataBytes.split(b"\0") if LineText]


# one snapshot gives all checks the same view so a result never mixes two versions of the tree
def ReadState(RootPath: FilePath) -> dict[str, FileState]:
    IndexList = StartList(RootPath, ("-s", "-v"))
    EditList = StartList(RootPath, ("-m",))
    OtherList = StartList(RootPath, ("-o", "--exclude-standard"))
    SourceList = StartList(RootPath, ("-o", *KOutputs, "--", *KSourceRoots))
    States: dict[str, FileState] = {}
    Edited = set(FinishList(EditList))
    for LineText in FinishList(IndexList):
        Header, _, PathText = LineText.partition("\t")
        TagText, ModeText, BlobId, Stage = Header.split(" ")
        if TagText in "sS":
            ContentId = ""
        elif TagText != "H" or Stage != "0":
            ContentId = HashContent(RootPath / PathText)
        else:
            ContentId = BlobId
        States[PathText] = FileState(f"{ModeText} {BlobId} {Stage}", ContentId)
    for PathText in Edited:
        IndexText = States[PathText].Index
        States[PathText] = FileState(IndexText, HashContent(RootPath / PathText))
    for PathText in {*FinishList(OtherList), *FinishList(SourceList)}:
        States[PathText] = FileState("", HashContent(RootPath / PathText))
    return dict(sorted(States.items()))
