"""Decode the same files with Python Kit and Blood Kit and compare every byte.

usage: CompareDecode.py PYTHON_KIT BLOOD_KIT PATH...

A PATH is a CATIA file or a folder of them. Run this with the interpreter that has Python Kit
installed: it imports Kit once and forks for each case, which saves about a second per case. The
first few cases also run through PYTHON_KIT itself, to show that forking changes nothing.

When Python Kit crashes with a traceback, Blood Kit must refuse with exit code 70.
"""

import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

from PythonKit import RunCase, RunPython

KSuffixes = {".catpart", ".catproduct"}
KNotPorted = 70


def FindFiles(Paths: list[str]) -> Iterator[Path]:
    for Name in Paths:
        PathValue = Path(Name)
        Found = sorted(PathValue.rglob("*")) if PathValue.is_dir() else [PathValue]
        yield from (Item for Item in Found if Item.is_file() and Item.suffix.casefold() in KSuffixes)


def DamagedCases(Sample: Path, Folder: Path) -> Iterator[list[str]]:
    Data = Sample.read_bytes()
    Variants = {
        "empty": b"",
        "header": Data[:16],
        "truncated": Data[: len(Data) // 2],
        "extended": Data + b"\0",
        "end-marker": Data.replace(b"CB__END", b"CB__EN_"),
        "folder-magic": Data.replace(b"CATIA_V5 CB0001", b"CATIA_V5 CB0002"),
        "magic": b"V5_CFV3" + Data[7:],
        "outer-offset": Data[:8] + b"\xff\xff\xff\xff" + Data[12:],
    }
    for Name, Value in Variants.items():
        Target = Folder / f"{Name}{Sample.suffix}"
        _ = Target.write_bytes(Value)
        yield [str(Target), "--from", "catia.v5"]
    yield [str(Folder / "truncated.CATPart")]
    Plain = Folder / "no suffix"
    _ = Plain.write_bytes(Data)
    yield [str(Plain)]
    yield [str(Plain) + "/"]
    yield ["--from=CATIA.V5", "--partial", str(Plain)]
    Link = Folder / "caf\u00e9 link.CATPart"
    Link.symlink_to(Plain)
    yield [str(Link)]
    yield [str(Folder)]
    yield [str(Folder / "missing.CATPart")]


def Patched(Data: bytes, *Pairs: tuple[bytes, bytes]) -> bytes:
    for Old, New in Pairs:
        if len(Old) != len(New) or Old not in Data:
            raise ValueError(f"cannot patch {Old!r}")
        Data = Data.replace(Old, New)
    return Data


def RepeatedDeclaration(Data: bytes) -> bytes:
    """Make the second container declaration select the first one's stream."""
    Marker = b"\x03\x00\xf7\x00\x03\x00\x00\x00"
    First = Data.index(Marker) + len(Marker)
    Second = Data.index(Marker, First) + len(Marker)
    return Data[:Second] + Data[First : First + 16] + Data[Second + 16 :]


def HasFixtures(Files: list[Path]) -> bool:
    return any(Item.name == "Tilton_Set.CATProduct" for Item in Files)


def AssemblyCases(Files: list[Path], Folder: Path) -> Iterator[list[str]]:
    """Lay out assemblies that the sample files alone do not cover."""
    Named = {Item.name: Item.read_bytes() for Item in Files}
    if not HasFixtures(Files):
        return
    Tilton = Named["Tilton_Set.CATProduct"]
    Pedal = Named["Brake_Pedal_Assembly - Backup 2.CATProduct"]
    Layouts: dict[str, dict[str, bytes]] = {
        "ambiguous/x": {
            "a.CATProduct": Pedal, "nut.CATPart": Named["Nut_M6.CATPart"], "Nut.CATPart": Named["Nut_M6.CATPart"],
            "deep/er/washer.catpart": Named["Washer_6.CATPart"], "other.txt": b"text",
            "bad.CATPart": Named["Washer_8.CATPart"][:9000],
        },
        "lonely/.CATProduct": {"a.CATProduct": Tilton},
        "beside/CATProduct": {"a.CATProduct": Tilton, "../.CATPart/b.CATPart": Named["4784.CATPart"]},
        "blocked/.catproduct": {"a.CATProduct": Tilton, "../.CATPart": b""},
        "depth": {"a.CATProduct": Tilton, "1/2/3/4/5/6/7/8/9/b.CATPart": Named["4784.CATPart"]},
        "self": {"a.CATProduct": Patched(Tilton, (b"\x074876_1", b"\x07Tilton"))},
        "loop": {
            "a.CATProduct": Patched(Tilton, (b"\x074876_1", b"\x07Tiltob")),
            "b.CATProduct": Patched(Tilton, (b"\x07Tilton", b"\x07Tiltob"), (b"\x074876_1", b"\x07Tilton")),
        },
        "broken": {"a.CATProduct": Pedal, "nut.CATPart": RepeatedDeclaration(Named["Nut_M6.CATPart"])},
        "latin": {"a.CATProduct": Patched(Tilton, (b"\x054876", b"\x05\xe9\x8076"))},
        "utf8": {"a.CATProduct": Patched(Tilton, (b"\x054876", b"\x05\xc3\xa9\x7f6"))},
        "utf16le": {"a.CATProduct": Patched(Tilton, (b"\x054876", b"\x054\x008\x00"))},
        "utf16be": {"a.CATProduct": Patched(Tilton, (b"\x054876", b"\x05\x004\x048"))},
        "utf16bom": {"a.CATProduct": Patched(Tilton, (b"\x054876", b"\x05\xff\xfe\x41\x30"))},
        "surrogate": {"a.CATProduct": Patched(Tilton, (b"\x054876", b"\x054\x00\x00\xd8"))},
        "no reps": {"a.CATProduct": Patched(Tilton, (b"_Reps", b"_Repz"))},
        "no root": {"a.CATProduct": Patched(Tilton, (b"IsRoot", b"IsRoom"))},
        "no names": {"a.CATProduct": Patched(Tilton, (b"_InstanceName", b"_InstanceNote"))},
        "mismatch": {"a.CATPart": Tilton, "b.CATProduct": Named["Washer_6.CATPart"]},
    }
    for Name, Members in Layouts.items():
        Base = Folder / Name
        for Member, Value in Members.items():
            Target = Base / Member
            Target.parent.mkdir(parents=True, exist_ok=True)
            _ = Target.write_bytes(Value)
            if "/" not in Member and Target.suffix.casefold() in KSuffixes:
                yield [str(Target)]
                yield [str(Target), "--from", "catia.v5"]
    Base = Folder / "links"
    Base.mkdir()
    _ = (Base / "a.CATProduct").write_bytes(Tilton)
    (Base / "part.CATPart").symlink_to(Folder / "ambiguous/x/nut.CATPart")
    (Base / "folder").symlink_to(Folder / "ambiguous")
    (Base / "gone").symlink_to(Folder / "it's gone")
    yield [str(Base / "a.CATProduct")]


# Text that some Python result must contain, so the cases keep covering these branches.
KBranches = [
    b"component_source_ambiguous", b"component_cycle", b"component_decode_failed", b"component_sources_missing",
    b"reparse_point", b"unavailable_root", b"root_is_not_directory", b"the configured depth limit",
    b"native_tokens_retained", b"transforms_unresolved", b"native_graph_retained", b"PayloadRole", b"catia:plane:3",
    b'"latin-1"', b'"utf-16"', b'"utf-16le"', b'"utf-16be"', b"no _Reps boundary", b"content requires a .CATPart source", b"catia.cgr",
    b"duplicate streams", b"end marker is missing", b"magic is missing", b"no reader recognizes",
]

KUsageCases: list[list[str]] = [
    [], ["-h"], ["--help"], [""], ["a", "b"], ["--bogus"], ["a", "--bogus"], ["a", "--from"],
    ["a", "--from", "--partial"], ["a", "--partial=1"], ["--", "a"], ["a", "--", "b"], ["-5"], ["-a b"],
]


def Describe(Want: bytes, Got: bytes) -> str:
    At = next(
        (Index for Index, Pair in enumerate(zip(Want, Got)) if Pair[0] != Pair[1]),
        min(len(Want), len(Got)),
    )
    Start = max(0, At - 160)
    return f"at byte {At}\n    python {Want[Start:At + 120]!r}\n    blood  {Got[Start:At + 120]!r}"


def MainEntry() -> int:
    Python, Blood = sys.argv[1:3]
    Files = [Item.absolute() for Item in FindFiles(sys.argv[3:])]
    with tempfile.TemporaryDirectory() as Name:
        Folder = Path(Name).resolve()
        for Part in ("damaged", "assemblies", "python"):
            (Folder / Part).mkdir()
        Sample = min((Item for Item in Files if Item.suffix == ".CATPart"), key=lambda Item: Item.stat().st_size)
        Damaged = list(DamagedCases(Sample, Folder / "damaged"))
        Cases = Damaged + KUsageCases + [[str(Item)] for Item in Files]
        Cases += AssemblyCases(Files, Folder / "assemblies")
        Wanted = RunPython([["decode", *Args] for Args in Cases], Folder / "python")
        Checked = [0, 9, len(Damaged), len(Damaged) + len(KUsageCases)]
        Failures = Refused = 0
        for Index in Checked:
            if RunCase(Python, ["decode", *Cases[Index]]) != Wanted[Index]:
                Failures += 1
                print("FORK DIFFERS", Cases[Index])
        for Args, Want in zip(Cases, Wanted, strict=True):
            Got = RunCase(Blood, ["decode", *Args])
            if Got == Want:
                continue
            if Got[0] == KNotPorted and b"Traceback" in Want[2]:
                Refused += 1
                continue
            Failures += 1
            if Got[0] == KNotPorted:
                print("NOT PORTED", Args, Got[2].decode().strip())
                continue
            print("DIFF", Args, "exit", Want[0], Got[0])
            for Kind, Left, Right in zip(("stdout", "stderr"), Want[1:], Got[1:]):
                if Left != Right:
                    print(f"  {Kind} {Describe(Left, Right)}")
        Missing = [Text for Text in KBranches if not any(Text in Want[1] + Want[2] for Want in Wanted)]
        if not HasFixtures(Files):
            print("assembly cases and branch coverage skipped: no Tilton_Set.CATProduct among the inputs")
        elif Missing:
            Failures += 1
            print("NOT REACHED by any case:", *(Text.decode() for Text in Missing))
        Exits = {Code: sum(Want[0] == Code for Want in Wanted) for Code in sorted({Want[0] for Want in Wanted})}
    print(f"{len(Cases)} cases, {Failures} failures, {Refused} refused where Python crashes; Python exit codes {Exits}")
    return 1 if Failures else 0


if __name__ == "__main__":
    raise SystemExit(MainEntry())
