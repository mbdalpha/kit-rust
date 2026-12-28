"""Compare what `kit convert` refuses before a writer runs, in Python Kit and Blood Kit.

usage: CompareAdmission.py BLOOD_KIT [--part I/N] [--verbose] DOCUMENT.json...

Without a Fusion contract, only a document that goes to a SOLIDWORKS part gets past the test for readiness. The
documents are a small one with a single reference feature and those of the PATHs that get that far. They are changed one mark at a time, so that each check
between that test and the writer refuses some of them. Where Python Kit reaches
the writer, Blood Kit must say that this writer is not ported. It fails when it says anything else.
"""

import argparse
import collections
import copy
import json
import sys
import tempfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from CompareDecode import Describe
from CompareJson import Small
from PythonKit import RunCase, RunPython

KTargets = ("out.json", "out.FCStd", "out.CATPart", "out.CATProduct", "out.f3d", "out.sldprt")
KMetadata = [
    ("kit.filtered_payload_roles", {"$tuple": ["brep"]}), ("kit.filtered_payload_roles", {"$tuple": ["tessellation", "brep"]}),
    ("kit.filtered_payload_roles", {"$tuple": ["brep", "brep"]}), ("kit.filtered_payload_roles", {"$tuple": []}), ("kit.filtered_payload_roles", None),
    ("kit.filtered_payload_roles", ["brep"]), ("kit.research_read_status", "unqualified"), ("kit.research_read_status", "qualified"),
    ("solidworks.unresolvedEquationReferences", {"$tuple": ["a'b", 2]}), ("solidworks.unresolvedEquationReferences", {"$tuple": []}),
    ("solidworks.part_text_properties", {"status": "unsupported"}), ("solidworks.part_text_properties", {"status": "unsupported", "diagnostic": "why é"}),
    ("solidworks.part_text_properties", {"status": "ready", "diagnostic": "why"}), ("fusion.read_only", True), ("fusion.read_only", 1),
]
KParameter = [("unresolved_inch_dimension", True), ("unresolved_inch_dimension", 1), ("unresolved_equation_references", {"$tuple": ["D1@Sketch1"]})]
KSketch = [
    ("support_plane_native_id", 5), ("support_plane_source", "plane-reference"), ("support_plane_source", "guess"),
    ("unframed_support_plane_native_id", 7), ("unframed_support_plane_native_id", None),
]


def Items(Value: object) -> list[dict[str, object]]:
    """The records of a tuple field."""
    List = Value.get("$tuple", []) if isinstance(Value, dict) else Value or []
    return [Item for Item in List if isinstance(Item, dict)]


def Marked(Base: dict[str, object], Field: str, Key: str, Value: object) -> dict[str, object]:
    Result = copy.deepcopy(Base)
    for Item in [Result] if Field == "metadata" else Items(Result.get(Field)):
        Item.setdefault("metadata" if Field == "metadata" else "attributes", {})[Key] = Value
    return Result


def Bare() -> dict[str, object]:
    """A document whose history holds one reference feature and nothing to build."""
    Result = Small()
    for Name in ("sketches", "support_planes", "bodies", "meshes", "selections", "brep_payloads"):
        Result[Name] = {"$tuple": []}
    Result["feature_timeline"] = {"$tuple": [{
        "$type": "FeatureStep", "id": "step", "name": "Step", "kind": {"$enum": "FeatureKind", "value": "reference"}, "order": 0,
    }]}
    return Result


def Extras(Base: dict[str, object]) -> Iterator[dict[str, object]]:
    """Changes that only the bare document needs."""
    Material = {"$type": "MaterialRecord", "id": "m", "name": "Steel", "density": 7800.0, "color_value": {"$tuple": [0.5, 0.5, 0.5, 1.0]}}
    yield {**copy.deepcopy(Base), "materials": {"$tuple": [Material]}}
    yield {**copy.deepcopy(Base), "materials": {"$tuple": [Material]}, "metadata": {"fusion.read_only": True}}
    Item = copy.deepcopy(Base)
    Items(Item["feature_timeline"])[0]["operation"] = {"$enum": "BooleanOperation", "value": "native"}
    yield Item


def Variants(Base: dict[str, object]) -> Iterator[dict[str, object]]:
    yield Base
    for Key, Value in KMetadata:
        yield Marked(Base, "metadata", Key, Value)
    for Key, Value in KParameter:
        yield Marked(Base, "parameters", Key, Value)
    for Key, Value in KSketch:
        yield Marked(Base, "sketches", Key, Value)
    yield {**copy.deepcopy(Base), "metadata": {"fusion.authoring": 1}}
    for Caps in (["assembly_mates"], ["tessellation", "roundtrip_metadata"], ["parameters"]):
        Item = {**copy.deepcopy(Base), "metadata": {"fusion.authoring": 1}}
        Item["capabilities"] = {"$frozenset": [{"$enum": "Capability", "value": Name} for Name in Caps]}
        yield Item
    for Path_ in ("", None, "SOLIDWORKS.sldprt"):
        Item = Marked(Base, "metadata", "kit.research_read_status", "unqualified")
        Item["source"]["format_id" if Path_ else "path"] = Path_
        yield Item
    Item = copy.deepcopy(Base)
    for Sketch in Items(Item.get("sketches")):
        Sketch["closed_profile_entity_ids"] = {"$tuple": [{"$tuple": ["gone'"]}]}
    yield Item
    for Field, Value in (("kind", {"$enum": "ConstraintKind", "value": "native"}), ("references", {"$tuple": []}), ("parameter_id", None)):
        Item = copy.deepcopy(Base)
        for Sketch in Items(Item.get("sketches")):
            for Rule in Items(Sketch.get("constraints")):
                Rule[Field] = Value
        yield Item
    Item = copy.deepcopy(Base)
    for Sketch in Items(Item.get("sketches")):
        for Entity in Items(Sketch.get("entities")):
            Entity["kind"] = {"$enum": "GeometryKind", "value": "native"}
    yield Item
    for Field in ("end_condition", "second_end_condition", "length"):
        Item = copy.deepcopy(Base)
        for Step in Items(Item.get("feature_timeline")):
            Definition = Step.get("definition")
            if isinstance(Definition, dict) and Field in Definition:
                Definition[Field] = None if Field == "length" else {"$enum": "ExtrusionEndCondition", "value": "native"}
        yield Item


def MainEntry() -> int:
    Parser = argparse.ArgumentParser()
    _ = Parser.add_argument("blood")
    _ = Parser.add_argument("--part", default="1/1")
    _ = Parser.add_argument("--verbose", action="store_true")
    _ = Parser.add_argument("paths", nargs="+")
    Options = Parser.parse_args()
    Part, Parts = map(int, Options.part.split("/"))
    Counts: collections.Counter[str] = collections.Counter()
    Messages: collections.Counter[str] = collections.Counter()
    with tempfile.TemporaryDirectory() as Name:
        Folder = Path(Name).resolve()
        Probe = [["convert", Item, str(Folder / f"probe-{Index}.sldprt")] for Index, Item in enumerate(Options.paths)]
        (Folder / "probe").mkdir()
        Ready = [Args[1] for Args, Want in zip(Probe, RunPython(Probe, Folder / "probe"), strict=True) if b"conversion-ready" not in Want[2] and b"does not support the destination" in Want[2] or Want[0] == 0]
        print(f"{len(Ready)} of {len(Options.paths)} documents are ready for conversion", flush=True)
        Cases: list[list[str]] = []
        Bases = [Bare(), *(json.loads(Path(Source).read_text()) for Source in Ready)]
        for Index, Base in enumerate(Bases):
            for Number, Item in enumerate([*Variants(Base), *(Extras(Base) if Index == 0 else ())]):
                Target = Folder / f"{Index}-{Number}.json"
                _ = Target.write_text(json.dumps(Item))
                for Place, Output in enumerate(KTargets):
                    if Output == "out.sldprt" or (Number + Index + Place) % 11 == 0:
                        Cases.append(["convert", str(Target), str(Folder / f"{Index}-{Number}-{Output}")])
            Exists = Folder / f"{Index}-exists.sldprt"
            _ = Exists.write_text("x")
            Cases.append(["convert", str(Folder / f"{Index}-0.json"), str(Exists)])
        Cases = Cases[Part - 1 :: Parts]
        (Folder / "python").mkdir()
        # Python Kit writes for real, so its outputs go before Blood Kit looks at the same destination.
        Wanted = RunPython(Cases, Folder / "python") if Cases else []
        for Args in Cases:
            if not Args[2].endswith("-exists.sldprt"):
                Path(Args[2]).unlink(missing_ok=True)
        with ThreadPoolExecutor(2) as Pool:
            for Args, Want, Got in zip(Cases, Wanted, Pool.map(lambda Item: RunCase(Options.blood, Item), Cases), strict=True):
                Written = Got[0] == 70 and Got[2].startswith(b"kit: converting to ")
                if Got == Want:
                    Kind = "match"
                    Messages[json.loads(Want[2])["message"].partition(":")[0][:70] if Want[2] else "written"] += 1
                elif Written and Want[0] == 0:
                    Kind = "reach the writer in both"
                elif Written:
                    Kind = "reach the writer in Blood, refused by Python"
                elif Got[0] == 70 and b"Traceback" in Want[2]:
                    Kind = "refused where Python crashes"
                elif Got[0] == 70:
                    Kind = "refused"
                else:
                    Kind = "failed"
                Counts[Kind] += 1
                if Kind in {"failed", "refused"} or (Kind.startswith("reach the writer in Blood") and Options.verbose):
                    print(Kind.upper(), Path(Args[1]).name, Path(Args[2]).name, "exit", Want[0], Got[0], Describe(Want[2], Got[2]), flush=True)
                elif Kind.startswith("reach the writer in Blood"):
                    print("WRITER ONLY", Path(Args[2]).suffix, Want[2].decode()[:170].strip(), flush=True)
    for Text, Number in Messages.most_common():
        print(f"{Number:6} match: {Text}")
    print(f"{len(Cases)} cases: " + ", ".join(f"{Number} {Kind}" for Kind, Number in Counts.items()))
    return 1 if Counts["failed"] or not Cases else 0


if __name__ == "__main__":
    sys.exit(MainEntry())
