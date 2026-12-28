from __future__ import annotations

from collections.abc import Mapping

from tools.CheckCache.SelectFiles import MakeKey


# import cycles share one digest because each member can change the types of the others
def GroupCycles(Links: Mapping[str, set[str]]) -> list[list[str]]:
    Order: dict[str, int] = {}
    Oldest: dict[str, int] = {}
    Stack: list[str] = []
    Groups: list[list[str]] = []
    Visits = [(PathText, False) for PathText in sorted(Links, reverse=True)]
    while Visits:
        PathText, IsDone = Visits.pop()
        if not IsDone:
            if PathText in Order:
                continue
            Order[PathText] = Oldest[PathText] = len(Order)
            Stack.append(PathText)
            Visits.append((PathText, True))
            Visits.extend((Target, False) for Target in sorted(Links[PathText]))
            continue
        for Target in Links[PathText]:
            if Target in Oldest:
                Oldest[PathText] = min(Oldest[PathText], Oldest[Target])
        if Oldest[PathText] == Order[PathText]:
            Start = Stack.index(PathText)
            Groups.append(Stack[Start:])
            for Member in Stack[Start:]:
                del Oldest[Member]
            del Stack[Start:]
    return Groups


# nested digests cover the full import closure so any change below a file changes its key
def DigestImports(
    Links: Mapping[str, set[str]], Contents: Mapping[str, str]
) -> dict[str, str]:
    Digests: dict[str, str] = {}
    for Group in GroupCycles(Links):
        Members = set(Group)
        Outside = {Target for PathText in Group for Target in Links[PathText]} - Members
        GroupKey = MakeKey(
            *(f"{PathText} {Contents[PathText]}" for PathText in sorted(Members)),
            "Imports",
            *(f"{PathText} {Digests[PathText]}" for PathText in sorted(Outside)),
        )
        Digests.update(dict.fromkeys(Group, GroupKey))
    return Digests
