from __future__ import annotations

import hashlib as HashLib
from collections.abc import Mapping

from tools.CheckCache.CheckSpec import CheckSpec
from tools.CheckCache.FileState import FileState


# folder names are compared whole because a file name may legitimately start with the same text
def IsSelected(SpecInfo: CheckSpec, PathText: str) -> bool:
    if not PathText.startswith(SpecInfo.Roots):
        return False
    if not PathText.endswith(SpecInfo.Suffixes):
        return False
    return not SpecInfo.Skips or not set(SpecInfo.Skips) & set(PathText.split("/")[:-1])


# absent files are left out because a sparse checkout has nothing to hand to the tool
def SelectFiles(SpecInfo: CheckSpec, States: Mapping[str, FileState]) -> list[str]:
    return [
        PathText
        for PathText, State in States.items()
        if State.Content and IsSelected(SpecInfo, PathText)
    ]


# length prefixes keep different lists apart so no two inputs can share a key by accident
def MakeKey(*PartList: str) -> str:
    Joined = "".join(f"{len(PartText)}:{PartText}" for PartText in PartList)
    return HashLib.sha256(Joined.encode("utf-8", "surrogateescape")).hexdigest()


# guards cover settings and checker code because either can change the verdict on any file
def MakeGuard(
    SpecInfo: CheckSpec, States: Mapping[str, FileState], EnvironText: str
) -> str:
    GuardList = [
        f"{PathText} {State.Content}"
        for PathText, State in States.items()
        if SpecInfo.Guards and PathText.startswith(SpecInfo.Guards)
    ]
    return MakeKey(repr(SpecInfo), EnvironText, *GuardList)


# a tree key covers index and working copies because these checks may read either
def MakeTreeKey(
    SpecInfo: CheckSpec, States: Mapping[str, FileState], GuardText: str
) -> str:
    return MakeKey(
        "Tree",
        GuardText,
        *(
            f"{PathText} {State.Index} {State.Content}"
            for PathText, State in States.items()
            if IsSelected(SpecInfo, PathText)
        ),
    )
