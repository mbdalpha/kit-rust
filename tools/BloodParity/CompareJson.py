"""Decode generated and mutated interchange JSON with Python Kit and Blood Kit and compare every byte.

usage: CompareJson.py BLOOD_KIT [--count N] [--seed N] [--seconds N] [--convert SUFFIX] [--verbose] [PATH...]

Documents come from three places: raw texts that probe the JSON syntax, one valid value of every interchange
type built from its live type hints, and the PATHs, which are interchange documents or reports of `kit decode`.
Valid documents are then changed at random places. Python Kit stops at the time limit; the cases it finished
are compared. With --convert, both run `kit convert` to a file with that suffix instead, and Blood Kit fails when it
reaches a writer although Python Kit found the document not ready for conversion. Exit code 70 from Blood Kit counts as refused, and as expected when Python Kit crashes.
"""

import argparse
import base64
import collections
import copy
import dataclasses
import enum
import json
import random
import sys
import tempfile
import time
import types
import typing
from collections.abc import Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import interchange  # noqa: F401  registers every type
from CompareDecode import Describe
from interchange.serialization.EncodeData import ToData
from interchange.serialization.TypeRegistry import KTypeRegistry
from PythonKit import RunCase, RunPython

KTexts = [
    "", " ", "null", "[]", "{}", "1", "nul", "nullx", "tru", "-", "-x", "01", "1.", "1.e5", ".5", "1e", "1e+", "+1", "0x1", "NaN", "Infinity", "-Infinity", "Inf",
    '"', '"a', '"a\\', '"\\x"', '"\\u12"', '"\\u12g4"', '"\\ud800"', '"\\ud83d\\ude00"', '"\\ud83d\\u12"', '"\\ud83dx"', '"a\tb"', '"a\nb"', '"a\x7fb"',
    "[", "[1", "[1,", "[1,]", "[,1]", "[1 2]", "[1,,2]", "[1}", "{", "{1:2}", '{"a"', '{"a" 1}', '{"a":', '{"a":}', '{"a":1', '{"a":1,', '{"a":1,}', '{"a":1 "b":2}',
    "{,}", "{'a':1}", "[1] 2", "[1]]", "\ufeff{}", "\u00a0{}", '{"\u00e9": x}', '\n\n  {"a": [1,\n 2,\n x]}', '\r\n\r[\r\nx', "// c", "[1]\0", '{"$type": "CadDocument"}',
    '{"$type": "Nope"}', '{"$type": ""}', '{"$type": 5}', '{"$type": null, "a": 1}', '{"$enum": "UnitSystem", "value": "mm"}', '{"$enum": "UnitSystem", "value": "zz"}',
    '{"$enum": "UnitSystem"}', '{"$enum": "Nope", "value": 1}', '{"$enum": "", "value": 1}', '{"$enum": 3, "value": 1}', '{"$enum": "UnitSystem", "value": [1, {"a": null}, "q\'"]}',
    '{"$tuple": 1}', '{"$frozenset": 1}', '{"$set": "a"}', '{"$frozenset": [[1]]}', '{"$set": [{"a": 1}]}', '{"$set": [{"$tuple": [[1]]}]}', '{"$bytes": 1}',
    "1" * 4300, "1" * 4301, "-" + "1" * 4301, "[" * 5000, '{"a":' * 5000, "[" * 300 + "]" * 300, '{"$tuple":[' * 200 + "]}" * 200,
]
KBase64 = ["", "A", "AA", "AAA", "AAAA", "AA==", "AB==", "AAA=", "AAB=", "AA=", "A===", "=AAA", "====", "AA==AA==", "AA=A", "AAAA=", "AA===", "AAAAA", "AA A", "AA\n==", "A-_A", "AA*=", "\u00e9AAA", "AAAA====", "AA=="]
KNumbers = [0, -0.0, 1, -1, 2, 0.5, 1e-9, 1e308, 5e-324, 1e16, 1e22, 123456789012345678, 2**53 + 1, 2**63 - 1, 2**63, -(2**63), -(2**63) - 1, 10**30, float("nan"), float("inf"), -float("inf")]
KStrings = ["", " ", "\u00a0", "a", "x'y", 'x"y', "x'\"y", "\u00e9", "\U0001f600", "\ud800", "a\nb", "\u2028", "\x7f", "\\", "id-1", "id-2", "start", "end", "mm", "through_all", "assembly", "reference", "$type"]


class Maker:
    """Builds plain data for a type from its hints. Most text comes from a small pool, so references often resolve."""

    def __init__(self, Seed: int) -> None:
        self.Random = random.Random(Seed)
        self.Hints: dict[type, dict[str, object]] = {}

    def Record(self, Type: type, Depth: int) -> dict[str, object]:
        Hints = self.Hints.get(Type)
        if Hints is None:
            Hints = self.Hints[Type] = typing.get_type_hints(Type)
        Name = next(Key for Key, Value in KTypeRegistry.items() if Value is Type)
        Result: dict[str, object] = {"$type": Name}
        for Field in dataclasses.fields(Type):
            Optional = Field.default is not dataclasses.MISSING or Field.default_factory is not dataclasses.MISSING
            if Optional and (Depth > 3 or self.Random.random() < 0.5):
                continue
            from interchange.serialization.Wire import GetWireField

            Result[GetWireField(Field.name, Type)] = self.Value(Hints[Field.name], Depth + 1)
        return Result

    def Value(self, Hint: object, Depth: int) -> object:
        Origin, Args = typing.get_origin(Hint), typing.get_args(Hint)
        if Origin in (typing.Union, types.UnionType):
            Choices = [Item for Item in Args if Item is not type(None)] if Depth < 4 else list(Args)
            return self.Value(self.Random.choice(Choices or list(Args)), Depth)
        if Origin is typing.Literal:
            return self.Random.choice(Args)
        if Origin is tuple:
            if len(Args) == 2 and Args[1] is Ellipsis:
                Count = 0 if Depth > 4 else self.Random.choice([0, 1, 1, 2, 3])
                return {"$tuple": [self.Value(Args[0], Depth + 1) for _ in range(Count)]}
            return {"$tuple": [self.Value(Item, Depth + 1) for Item in Args]}
        if Origin is frozenset:
            return {"$frozenset": [self.Value(Args[0], Depth + 1)]}
        if Origin is not None and isinstance(Origin, type) and issubclass(Origin, Mapping):
            return {"b": 1, "a": {"$tuple": [1.5, None]}} if self.Random.random() < 0.3 else {}
        if Hint is type(None):
            return None
        if Hint is bool:
            return self.Random.random() < 0.5
        if Hint is int:
            return self.Random.randrange(4)
        if Hint is float:
            return self.Random.choice([0.0, 1.0, 1.0, 2.5, -0.25])
        if Hint is str:
            return self.Random.choice(["id-1", "id-2", "id-3", "id-4", "start", "mm"])
        if Hint is bytes:
            return {"$bytes": self.Random.choice(["AA==", "", "AQID"])}
        if isinstance(Hint, type) and issubclass(Hint, enum.Enum):
            return ToData(self.Random.choice(list(Hint)))
        if isinstance(Hint, type) and dataclasses.is_dataclass(Hint):
            Choices = [Item for Item in KTypeRegistry.values() if issubclass(Item, Hint)]
            return self.Record(self.Random.choice(Choices), Depth) if Choices else None
        if isinstance(Hint, type) and Hint is not object:
            Choices = [Item for Item in KTypeRegistry.values() if issubclass(Item, Hint) and dataclasses.is_dataclass(Item)]
            if Choices:
                return self.Record(self.Random.choice(Choices), Depth)
        return self.Random.choice([None, 1, "id-1", True, 2.5])


def Places(Value: object) -> Iterator[tuple[object, object]]:
    """Every container and key in plain data."""
    if isinstance(Value, dict):
        for Key in Value:
            yield Value, Key
            yield from Places(Value[Key])
    elif isinstance(Value, list):
        for Index in range(len(Value)):
            yield Value, Index
            yield from Places(Value[Index])


def Mutate(Source: object, Random: random.Random, Build: Maker) -> str:
    """One changed copy as JSON text."""
    Value = copy.deepcopy(Source)
    Twice = None
    for _ in range(Random.choice([1, 1, 1, 2, 3])):
        Spots = list(Places(Value))
        if not Spots:
            break
        Box, Key = Random.choice(Spots)
        Action = Random.randrange(12)
        if Action == 0:
            del Box[Key]
        elif Action == 1 and isinstance(Box, dict):
            Name = str(Key)
            New = Random.choice([Name.title().replace("_", ""), Name + "x", Name[1:], Name.upper(), "Is" + Name.title(), "extra", Name.replace("_", "")])
            Box[New] = Box.pop(Key)
        elif Action == 2:
            Box[Key] = Random.choice(KNumbers)
        elif Action == 3:
            Box[Key] = Random.choice(KStrings)
        elif Action == 4:
            Box[Key] = Random.choice([None, True, False, [], {}, {"$tuple": []}, {"$frozenset": []}, [1, "a"], {"$set": [1, 1.0, True, "b", "a"]}, {"a": 1}])
        elif Action == 5:
            Box[Key] = {"$bytes": Random.choice(KBase64)}
        elif Action == 6:
            Other = Random.choice(Spots)
            Box[Key] = copy.deepcopy(Other[0][Other[1]])
        elif Action == 7 and isinstance(Box, list):
            Box.insert(Random.randrange(len(Box) + 1), copy.deepcopy(Box[Key]))
        elif Action == 8 and isinstance(Box, dict):
            Twice = str(Key)
        elif Action == 9:
            Box[Key] = Build.Record(Random.choice([Item for Item in KTypeRegistry.values() if dataclasses.is_dataclass(Item)]), 2)
        elif isinstance(Box[Key], str):
            Box[Key] = Random.choice(["id-1", "id-2", "id-3", "", Box[Key] + "x"])
        elif isinstance(Box[Key], (int, float)):
            Box[Key] = Random.choice([Box[Key] + 1, -Box[Key], Box[Key] * 1e-10, 0])
    Text = json.dumps(Value, indent=Random.choice([None, 2]), ensure_ascii=Random.random() < 0.5)
    if Twice is not None:
        Mark = json.dumps(Twice) + ": "
        Text = Text.replace(Mark, Mark + Random.choice(["null", '"id-2"', "1", "[]"]) + ", " + Mark, 1)
    return Text


def Documents(Paths: list[str]) -> Iterator[object]:
    for Name in Paths:
        Value = json.loads(Path(Name).read_bytes())
        yield Value["document"] if isinstance(Value, dict) and "document" in Value and "$type" not in Value else Value


def Small() -> dict[str, object]:
    """The smallest document that Python Kit accepts."""
    Point = {"$type": "Vector3", "x": 0.0, "y": 0.0, "z": 0.0}
    return {
        "$type": "CadDocument",
        "source": {"$type": "CadSource", "path": "a.json", "format_id": "x", "application_version": "", "container_version": "", "sha256": ""},
        "configurations": {"$tuple": [{"$type": "Configuration", "id": "id-1", "name": "Default"}]},
        "parameters": {"$tuple": [{"$type": "Parameter", "id": "id-2", "name": "p", "value": {"$type": "ParameterValue", "kind": {"$enum": "ValueKind", "value": "length"}, "value": 5.0, "unit": "mm"}, "role": {"$enum": "ParameterRole", "value": "driving"}}]},
        "metadata": {"point": Point},
    }


def Build(Paths: list[str], Count: int, Seed: int) -> list[str]:
    Random = random.Random(Seed)
    Make = Maker(Seed)
    Texts = [*KTexts]
    Texts += [json.dumps({"$type": "CadDocument", "metadata": {"data": {"$bytes": Item}}}) for Item in KBase64]
    Base = Small()
    Seeds = [Base, *Documents(Paths)]
    Texts += [json.dumps(Item, indent=2) for Item in Seeds]
    Records = [Item for Item in KTypeRegistry.values() if dataclasses.is_dataclass(Item)]
    for Type in Records:
        for _ in range(4):
            Item = copy.deepcopy(Base)
            Item["metadata"] = {"value": Make.Record(Type, 1)}
            Texts.append(json.dumps(Item))
            Seeds.append(Item)
    Document = KTypeRegistry["CadDocument"]
    # An enum value of the wrong kind is shown with Python's `repr`, so this covers the repr of every record.
    Shown = [Make.Record(Type, Level) for Type in Records for Level in (0, 1)]
    Shown += [{"$bytes": base64.b64encode(Item).decode()} for Item in (b"a'b", b"a'\"b", b'"', b"\\\t\n\r\x00\x7f\xff~ ")]
    Shown += [{"$set": []}, {"$frozenset": ["a'"]}, {"$set": [1.5]}, {"$tuple": [{"$enum": "ValueKind", "value": "length"}]}, {"a": {"$tuple": []}}]
    Texts += [json.dumps({"$type": "CadDocument", "metadata": {"a": {"$enum": "ValueKind", "value": Item}}}) for Item in Shown]
    # Text, bytes and mappings can stand where a tuple belongs, and Python loops over them.
    for Key in ("features", "parameters", "sketches", "configurations", "bodies", "meshes", "payloads", "selections", "planes"):
        for Item in ("aé", {"$bytes": "AAE="}, {"b": 1, "a": 2}, {"$set": ["x"]}, ""):
            Texts.append(json.dumps({**copy.deepcopy(Base), Key: Item}))
    for _ in range(max(40, Count // 20)):
        Item = Make.Record(Document, 0)
        Texts.append(json.dumps(Item))
        Seeds.append(Item)
    Texts += [Mutate(Random.choice(Seeds[:1 + len(Paths)] if Random.random() < 0.5 else Seeds), Random, Make) for _ in range(Count)]
    return Texts


def MainEntry() -> int:
    Parser = argparse.ArgumentParser()
    _ = Parser.add_argument("blood")
    _ = Parser.add_argument("--count", type=int, default=1200)
    _ = Parser.add_argument("--seed", type=int, default=1)
    _ = Parser.add_argument("--seconds", type=float, default=40)
    _ = Parser.add_argument("--convert", metavar="SUFFIX", help="compare `kit convert` to this suffix, such as .FCStd")
    _ = Parser.add_argument("--verbose", action="store_true")
    _ = Parser.add_argument("--keep", help="folder for the inputs of failed and refused cases")
    _ = Parser.add_argument("paths", nargs="*")
    Options = Parser.parse_args()
    Refused: collections.Counter[str] = collections.Counter()
    Matched = Crashed = Failed = Done = 0
    Exits: collections.Counter[int] = collections.Counter()
    with tempfile.TemporaryDirectory() as Name:
        Folder = Path(Name).resolve()
        Cases: list[list[str]] = []
        for Index, Text in enumerate(Build(Options.paths, Options.count, Options.seed)):
            Target = Folder / f"{Index}.json"
            _ = Target.write_bytes(Text.encode("utf-8", "surrogatepass"))
            Cases.append(["convert", str(Target), str(Folder / f"{Index}-out{Options.convert}")] if Options.convert else ["decode", str(Target)])
            if Index % 10 == 0:
                Cases[-1] += ["--configuration", ["Default", "id-1", "nope'"][Index // 10 % 3]]
        for Index, Bad in enumerate((b"\xff", b'{"a": "\xc3("}', b'"\xe2\x82', b'"\xed\xa0\x80"', b'"\xf4\x90\x80\x80"', b'"\xe2\x82"', b"\xc0\x80")):
            Target = Folder / f"bad-{Index}.json"
            _ = Target.write_bytes(Bad)
            Cases.append(["decode", str(Target)])
        Start = time.monotonic()
        with ThreadPoolExecutor(2) as Pool:
            while Done < len(Cases) and time.monotonic() - Start < Options.seconds:
                Batch = Cases[Done : Done + 100]
                Work = Folder / f"python-{Done}"
                Work.mkdir()
                Wanted = RunPython(Batch, Work)
                for Args, Want, Got in zip(Batch, Wanted, Pool.map(lambda Item: RunCase(Options.blood, Item), Batch), strict=True):
                    Exits[Want[0]] += 1
                    if Options.convert:
                        for Item in Folder.glob("*-out*"):
                            Item.unlink()
                    if Got == Want:
                        Matched += 1
                        continue
                    if Got[0] == 70 and b"Traceback" in Want[2]:
                        Crashed += 1
                        continue
                    if Options.keep:
                        Path(Options.keep).mkdir(exist_ok=True)
                        _ = (Path(Options.keep) / Path(Args[1]).name).write_bytes(Path(Args[1]).read_bytes())
                    if Got[0] == 70 and not (Got[2].startswith(b"kit: converting to ") and b"conversion-ready" in Want[2]):
                        Refused[Got[2].decode().strip()] += 1
                        continue
                    Failed += 1
                    if Failed <= 12 or Options.verbose:
                        print("DIFF", *Args[1:], "exit", Want[0], Got[0], flush=True)
                        for Kind, Left, Right in zip(("stdout", "stderr"), Want[1:], Got[1:]):
                            if Left != Right:
                                print(f"  {Kind} {Describe(Left, Right)}", flush=True)
                Done += len(Batch)
    for Text, Number in Refused.most_common(40):
        print(f"{Number:6} refused: {Text}")
    print(
        f"{Done} of {len(Cases)} cases: {Matched} match, {Crashed} refused where Python crashes, "
        f"{sum(Refused.values())} refused, {Failed} failed; Python exit codes {dict(sorted(Exits.items()))}"
    )
    return 1 if Failed or Done < len(Cases) else 0


if __name__ == "__main__":
    raise SystemExit(MainEntry())
