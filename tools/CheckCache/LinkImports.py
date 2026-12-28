from __future__ import annotations

from collections.abc import Mapping, Sequence

# configured roots are searched for every import because the type checker does the same
KSearchRoots = ("", "src/", "Cli/", "typings/")

# every spelling of a module counts because a new interface file would replace the source file
KModuleForms = (".py", ".pyi", "/__init__.py", "/__init__.pyi")


# parent folders are searched too because the type checker falls back to them
def ListBases(PathText: str, NameText: str) -> tuple[list[str], str]:
    Parts = PathText.split("/")[:-1]
    Plain = NameText.lstrip(".")
    Level = len(NameText) - len(Plain)
    if Level:
        KeptParts = Parts[: len(Parts) - Level + 1]
        return ["".join(f"{PartText}/" for PartText in KeptParts)], Plain
    Parents = [
        "".join(f"{PartText}/" for PartText in Parts[:Count])
        for Count in range(len(Parts) + 1)
    ]
    return [*KSearchRoots, *Parents], Plain


# every match is linked instead of the first so a changed search order cannot hide a file
def LinkImports(
    Imports: Mapping[str, Sequence[str]], Known: frozenset[str]
) -> dict[str, set[str]]:
    KnownTops = {
        "/".join(PathText.split("/")[:Count]).removesuffix(".pyi").removesuffix(".py")
        for PathText in Known
        for Count in range(1, PathText.count("/") + 2)
    }
    Links: dict[str, set[str]] = {}
    for PathText, NameList in Imports.items():
        Targets = Links.setdefault(PathText, set())
        for NameText in NameList:
            Bases, Plain = ListBases(PathText, NameText)
            Parts = Plain.split(".") if Plain else []
            for BaseText in Bases:
                if not Parts:
                    Targets.update(
                        {f"{BaseText}__init__.py", f"{BaseText}__init__.pyi"}
                    )
                elif BaseText + Parts[0] not in KnownTops:
                    continue
                for Count in range(1, len(Parts) + 1):
                    StemText = BaseText + "/".join(Parts[:Count])
                    Targets.update(StemText + FormText for FormText in KModuleForms)
        Targets &= Known
        Targets.discard(PathText)
    return Links
