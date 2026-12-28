"""Write many small FreeCAD files for comparing Python Kit and Blood Kit.

usage: GenerateFreecad.py FOLDER [--count N] [--seed TEXT]

The same arguments always write the same files. Shapes come from Python Kit's own writer, and the
rest is built the way FreeCAD stores it, with some values left out or malformed on purpose.
"""

import argparse
import functools
import io
import math
import random
import re
import struct
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from convert.adapters.freecad import Protocol
from convert.adapters.freecad.Adapter import FreeCadAdapter
from convert.adapters.freecad.Brep import BrepModelBrep
from convert.Formats.Fusion.Revolves.JoinRevModels import JoinRevModels
from convert.Geometry.Extrude.Polygon.PolygonExtrude import BuildPrism
from convert.Geometry.Extrude.Trimmed.TrimPrism import BuildTrimPrism
from convert.Geometry.Revolve.FullPolySweep import BuildFullSweep
from convert.Geometry.Revolve.PolygonSweep import BuildPolySweep
from interchange import CadDocument, CadSource, Configuration, Parameter, ParameterValue, ValueKind
from interchange.geometry.Models.GeometryCurves import ArcGeometry, LineGeometry
from interchange.geometry.Models.Transform import KAxisX, KAxisZ, KOriginZero, KTransformIdentity
from interchange.geometry.Models.VectorPlane import PlaneVector
from interchange.geometry.Models.VectorSpace import SpaceVector

KNode = ElementTree.Element
KObject = tuple[str, str, list[str], list[KNode], dict[str, object]]
KNumbers = ("0", "1", "-2.5", "25", "1e-7", "1E3", "0.1", "7.0000000000000000", "3.3333333333333335", "1_0", " 4 ", "+5", ".5", "6.")
KBadNumbers = ("", "abc", "nan", "inf", "-inf", "1e999", "0x10", "1,5", "--1")
KLabels = ("Part", "Bauteil Ä", "部品", "a \"quoted\" & <name>", "", "😀 pad", "tab\there")


def Prop(Name: str, Type: str, Tag: str = "", **Fields: str) -> KNode:
    Node = KNode("Property", {"name": Name, "type": Type})
    if Tag:
        _ = ElementTree.SubElement(Node, Tag, Fields)
    return Node


def Text(Name: str, Value: str) -> KNode:
    return Prop(Name, "App::PropertyString", "String", value=Value)


def Flag(Name: str, Value: object) -> KNode:
    return Prop(Name, "App::PropertyBool", "Bool", value=str(Value).lower())


def Links(Name: str, Values: list[str]) -> KNode:
    Node = Prop(Name, "App::PropertyLinkList", "LinkList", count=str(len(Values)))
    for Value in Values:
        _ = ElementTree.SubElement(Node[0], "Link", {"value": Value})
    return Node


def ExternalLink(Name: str, Target: str, Parts: tuple[str, ...] = (), File: str = "") -> KNode:
    Node = Prop(Name, "App::PropertyXLink", "XLink", file=File, stamp="", name=Target, count=str(len(Parts)))
    for Part in Parts:
        _ = ElementTree.SubElement(Node[0], "Sub", {"value": Part})
    return Node


def Enumeration(Name: str, Index: int, Choices: tuple[str, ...] = ()) -> KNode:
    Node = Prop(Name, "App::PropertyEnumeration", "Integer", value=str(Index))
    if Choices:
        Listed = ElementTree.SubElement(Node, "CustomEnumList", {"count": str(len(Choices))})
        for Choice in Choices:
            _ = ElementTree.SubElement(Listed, "Enum", {"value": Choice})
    return Node


def Formulas(Pairs: list[tuple[str, str]]) -> KNode:
    Node = Prop("ExpressionEngine", "App::PropertyExpressionEngine", "ExpressionEngine", count=str(len(Pairs)))
    for Path_, Source in Pairs:
        _ = ElementTree.SubElement(Node[0], "Expression", {"path": Path_, "expression": Source})
    return Node


def Pack(Root: KNode, Entries: dict[str, bytes], Method: int = zipfile.ZIP_DEFLATED) -> bytes:
    Stream = io.BytesIO()
    with zipfile.ZipFile(Stream, "w", Method) as Archive:
        Xml = ElementTree.tostring(Root, encoding="utf-8", xml_declaration=True)
        for Name, Data in {"Document.xml": Xml, **Entries}.items():
            Archive.writestr(zipfile.ZipInfo(Name, (2026, 1, 1, 0, 0, 0)), Data, Method)
    return Stream.getvalue()


def Tree(Objects: list[KObject], Root: dict[str, str] | None = None) -> KNode:
    Document = KNode("Document", Root or {"SchemaVersion": "4", "ProgramVersion": "1.1R1", "FileVersion": "1"})
    Declared = ElementTree.SubElement(Document, "Objects", {"Count": str(len(Objects)), "Dependencies": "1"})
    for Name, _, Needs, _, _ in Objects:
        Row = ElementTree.SubElement(Declared, "ObjectDeps", {"Name": Name, "Count": str(len(Needs))})
        for Need in Needs:
            _ = ElementTree.SubElement(Row, "Dep", {"Name": Need})
    for Index, (Name, Type, _, _, More) in enumerate(Objects, 1):
        Fields = {"type": Type, "name": Name, "id": str(Index)}
        if More.get("touched"):
            Fields["Touched"] = "1"
        _ = ElementTree.SubElement(Declared, "Object", Fields)
    Stored = ElementTree.SubElement(Document, "ObjectData", {"Count": str(len(Objects))})
    for Name, _, _, Props, More in Objects:
        Row = ElementTree.SubElement(Stored, "Object", {"name": Name})
        Extensions = More.get("extensions", ())
        if isinstance(Extensions, tuple) and Extensions:
            Group = ElementTree.SubElement(Row, "Extensions", {"Count": str(len(Extensions))})
            for Extension in Extensions:
                _ = ElementTree.SubElement(Group, "Extension", {"type": Extension, "name": Extension})
        Transient = int(bool(More.get("transient")))
        Held = ElementTree.SubElement(Row, "Properties", {"Count": str(len(Props)), "TransientCount": str(Transient)})
        if Transient:
            _ = ElementTree.SubElement(Held, "_Property", {"name": "Cache", "type": "App::PropertyBool"})
        Held.extend(Props)
    return Document


class Maker:
    """One seeded source of choices for every generated file."""

    def __init__(self, Seed: str) -> None:
        self.Random = random.Random(Seed)
        self.Shapes = MakeShapes()

    def Number(self, Bad: float = 0.03) -> str:
        if self.Random.random() < Bad:
            return self.Random.choice(KBadNumbers)
        if self.Random.random() < 0.5:
            return self.Random.choice(KNumbers)
        return repr(round(self.Random.uniform(-40, 40), self.Random.choice((0, 1, 3, 16))))

    def Placement(self, Name: str = "Placement") -> KNode:
        Kind = self.Random.randrange(5)
        Turn = ("0", "0", "0", "1")
        if Kind == 1:
            Turn = ("0.7071067811865475", "0", "0", "0.7071067811865476")
        if Kind == 2:
            Turn = tuple(repr(self.Random.uniform(-1, 1)) for _ in range(4))
        if Kind == 3:
            Turn = ("0", "0", "0", "0")
        Fields = dict(zip(("Px", "Py", "Pz"), (self.Number() if Kind else "0" for _ in range(3)), strict=True))
        return Prop(Name, "App::PropertyPlacement", "PropertyPlacement", **Fields, **dict(zip(("Q0", "Q1", "Q2", "Q3"), Turn, strict=True)))

    def Label(self) -> list[KNode]:
        return [] if self.Random.random() < 0.2 else [Text("Label", self.Random.choice(KLabels))]

    def Chance(self, Share: float) -> bool:
        return self.Random.random() < Share

    def Scalar(self, Name: str) -> KNode:
        Type = self.Random.choice(sorted(Protocol.KScalarPropKinds))
        Tag = Protocol.KScalarPropKinds[Type][2]
        Value = self.Number()
        if Tag == "Integer":
            Value = self.Random.choice(("0", "3", "-7", "1_2", "x", "2.5"))
        elif Tag == "Bool":
            Value = self.Random.choice(("true", "false", "1", "YES", "no"))
        elif Tag in ("String", "Path", "Uuid"):
            Value = self.Random.choice(KLabels)
        return Prop(Name, Type, Tag, value=Value)

    def Shape(self, Name: str, Entries: dict[str, bytes], Property: str = "Shape") -> KNode:
        File = f"{Name}.{Property}.brp"
        Entries[File] = self.Random.choice(self.Shapes)
        Node = Prop(Property, "Part::PropertyPartShape", "Part", file=File, ElementMap="", HasherIndex="0")
        if self.Chance(0.2):
            Entries[f"{Name}.map.txt"] = b"element map"
            _ = ElementTree.SubElement(Node, "ElementMap2", {"file": f"{Name}.map.txt"})
        return Node

    def Feature(self, Name: str, Type: str, Before: list[str], Sketch: str, Entries: dict[str, bytes]) -> KObject:
        Props = self.Label()
        for Item in ("Length", "Length2", "Size", "Size2", "Radius", "Angle", "Offset", "Offset2", "TaperAngle", "TaperAngle2", "Value", "LengthFwd", "LengthRev"):
            if self.Chance(0.35):
                Kind = "App::PropertyAngle" if "Angle" in Item else "App::PropertyLength"
                Props.append(Prop(Item, Kind, "Float", value=self.Number()))
        for Item in ("Reversed", "Midplane", "Suppressed", "Symmetric", "Solid", "UseCustomVector", "AlongSketchNormal"):
            if self.Chance(0.25):
                Props.append(Flag(Item, self.Random.choice(("true", "false", "1", "0", "yes"))))
        for Item, Most in (("Type", 7), ("Type2", 7), ("SideType", 3), ("ChamferType", 4), ("Mode", 2), ("Occurrences", 5), ("DirMode", 3)):
            if self.Chance(0.35):
                Props.append(Enumeration(Item, self.Random.randrange(-1, Most), self.Random.choice(((), ("One", "Two", "Three")))))
        for Item in ("Direction", "Dir"):
            if self.Chance(0.3):
                Props.append(Prop(Item, "App::PropertyVector", "PropertyVector", valueX=self.Number(), valueY="0", valueZ="1"))
        if self.Chance(0.2):
            Props.append(Text("FeatureKind", self.Random.choice(("extrusion", "Hole", "native", "nothing", "fillet"))))
        if self.Chance(0.2):
            Props.append(Text("Operation", self.Random.choice(("cut", "JOIN", "create", "custom", "intersect"))))
        Props += [self.Scalar(f"Extra{Index}") for Index in range(self.Random.randrange(3))]
        if Sketch and self.Chance(0.7):
            Props.append(Prop(self.Random.choice(("Profile", "Base")), "App::PropertyLinkSub", "LinkSub", value=Sketch, count="0"))
        if Before and self.Chance(0.6):
            Target = self.Random.choice(Before)
            Listed = Prop(self.Random.choice(("Edges", "Axis", "UpToFace", "UpToShape")), "App::PropertyLinkSub", "LinkSub", value=Target, count="2")
            for Part in ("Edge1", self.Random.choice(("Face3", "Vertex2", ";g1;SKT.Edge4", ""))):
                _ = ElementTree.SubElement(Listed[0], "Sub", {"value": Part})
            Props.append(Listed)
        if Before and self.Chance(0.2):
            Many = Prop("Refs", "App::PropertyLinkSubList", "LinkSubList", count="1")
            _ = ElementTree.SubElement(Many[0], "Link", {"obj": self.Random.choice(Before), "sub": "Face2"})
            Props.append(Many)
        if self.Chance(0.5):
            Props.append(self.Shape(Name, Entries))
        if self.Chance(0.3):
            Held = [Node.get("name", "") for Node in Props]
            Pairs = [(self.Random.choice(Held), self.Random.choice(("Sheet.Depth", "Sheet.Missing", "Sketch.Constraints.Width / 2", "1 mm + 2 mm"))) for _ in range(2)]
            Props.append(Formulas([*Pairs, (self.Random.choice((".Odd path[1]", "Odd path{1}", "éé")), "a.b")]))
        self.Random.shuffle(Props)
        Needs = [Item for Item in Before if self.Chance(0.5)] + ([Sketch] if Sketch else [])
        More = {"touched": self.Chance(0.1), "transient": self.Chance(0.1), "extensions": ("Part::AttachExtension",) if self.Chance(0.2) else ()}
        return Name, Type, Needs, Props, More

    def Curve(self, Listed: KNode, Index: int) -> None:
        Kind = self.Random.choice(("LineSegment", "Circle", "ArcOfCircle", "Point", "Ellipse", "ArcOfEllipse", "ArcOfHyperbola", "ArcOfParabola", "BSplineCurve", "BezierCurve", "OffsetCurve"))
        Node = ElementTree.SubElement(Listed, "Geometry", {"type": f"Part::Geom{Kind}", "id": str(Index + 1), "migrated": "1"})
        Center = {"CenterX": self.Number(), "CenterY": self.Number(), "CenterZ": "0"}
        Major = {"MajorRadius": "8", "MinorRadius": "3", "AngleXU": self.Number(), "StartAngle": "0.5", "EndAngle": self.Number()}
        if self.Chance(0.5):
            Major |= {"MajorAxisX": self.Number(), "MajorAxisY": self.Number()}
        if Kind == "LineSegment":
            _ = ElementTree.SubElement(Node, Kind, {"StartX": self.Number(), "StartY": self.Number(), "StartZ": "0", "EndX": self.Number(), "EndY": self.Number(), "EndZ": "0"})
        elif Kind == "Point":
            _ = ElementTree.SubElement(Node, "GeomPoint", {"X": self.Number(), "Y": self.Number(), "Z": "0"})
        elif Kind in ("Circle", "ArcOfCircle"):
            _ = ElementTree.SubElement(Node, Kind, {**Center, "Radius": self.Number(), "StartAngle": self.Number(), "EndAngle": self.Number(), "AngleXU": "0"})
        elif Kind in ("BSplineCurve", "BezierCurve"):
            Spline = ElementTree.SubElement(Node, Kind, {"Degree": "2", "Periodic": self.Random.choice(("0", "1", "true", "false"))})
            for _ in range(self.Random.randrange(1, 5)):
                _ = ElementTree.SubElement(Spline, "Pole", {"X": self.Number(), "Y": self.Number(), "Z": "0", "Weight": self.Random.choice(("1", "0.5"))})
            for Value in ("0", "1")[: self.Random.randrange(3)]:
                _ = ElementTree.SubElement(Spline, "Knot", {"Value": Value, "Mult": "3"})
        elif Kind != "OffsetCurve":
            _ = ElementTree.SubElement(Node, Kind.replace("ArcOf", "ArcOf"), {**Center, **Major, "Focal": "2"})
        if self.Chance(0.6):
            _ = ElementTree.SubElement(Node, "Construction", {"value": self.Random.choice(("0", "1", "true"))})

    def Outline(self, Listed: KNode) -> None:
        """A closed ring of lines and arcs, in shuffled order and direction."""
        Width, Height = self.Random.choice(((10, 5), (3.3, 7.7), (20, 20)))
        Corners = [(0, 0), (Width, 0), (Width, Height), (0, Height)]
        Rows = []
        for Index, (Start, End) in enumerate(zip(Corners, Corners[1:] + Corners[:1], strict=True)):
            if self.Chance(0.4):
                Start, End = End, Start
            Rows.append((Index, Start, End))
        self.Random.shuffle(Rows)
        for Index, Start, End in Rows:
            Node = ElementTree.SubElement(Listed, "Geometry", {"type": "Part::GeomLineSegment", "id": str(Index + 1)})
            _ = ElementTree.SubElement(Node, "LineSegment", {"StartX": str(Start[0]), "StartY": str(Start[1]), "EndX": str(End[0]), "EndY": str(End[1])})
            _ = ElementTree.SubElement(Node, "Construction", {"value": "0"})

    def Rules(self, Count: int) -> KNode:
        Node = Prop("Constraints", "Sketcher::PropertyConstraintList", "ConstraintList")
        Codes = [self.Random.randrange(0, 21) for _ in range(self.Random.randrange(1, 9))]
        for Index, Code in enumerate(Codes):
            Fields = {"Name": self.Random.choice(("", "Width", f"Size{Index}")), "Type": self.Random.choice((str(Code), str(Code), "x")) if self.Chance(0.05) else str(Code)}
            Fields |= {"Value": self.Number(), "IsDriving": self.Random.choice(("1", "1", "0")), "IsActive": self.Random.choice(("1", "1", "1", "0"))}
            if self.Chance(0.3):
                Fields |= {"ElementIds": f"{self.Random.randrange(-3, Count + 1)} 1 -2000", "ElementPositions": "1 2 0"}
            for Slot in ("First", "Second", "Third"):
                Fields |= {Slot: self.Random.choice((str(self.Random.randrange(-2, Count + 1)), "-2000")), f"{Slot}Pos": str(self.Random.randrange(5))}
            _ = ElementTree.SubElement(Node[0], "Constrain", Fields)
        Node[0].set("count", str(len(Codes)))
        return Node

    def Sketch(self, Name: str, Support: str) -> KObject:
        Props = self.Label()
        Listed = Prop("Geometry", "Part::PropertyGeometryList", "GeometryList")
        if self.Chance(0.6):
            self.Outline(Listed[0])
        for _ in range(self.Random.randrange(4)):
            self.Curve(Listed[0], len(Listed[0]))
        Props.append(Listed)
        if self.Chance(0.8):
            Props.append(self.Rules(len(Listed[0])))
        if Support:
            Attached = Prop(self.Random.choice(("AttachmentSupport", "Support")), "App::PropertyLinkSubList", "LinkSubList", count="1")
            _ = ElementTree.SubElement(Attached[0], "Link", {"obj": Support, "sub": ""})
            Props.append(Attached)
        if self.Chance(0.8):
            Props.append(self.Placement())
        if self.Chance(0.4):
            Props.append(self.Placement("AttachmentOffset"))
        if self.Chance(0.4):
            Props.append(Enumeration("MapMode", self.Random.randrange(4), ("Deactivated", "ObjectXY", "FlatFace")))
        if self.Chance(0.3):
            Props.append(Formulas([("Constraints[0]", "Sheet.Depth"), ("Constraints.Width", "Sheet.Width")]))
        for Item in ("FullyConstrained", "Visibility", "SourceSuppressed", "Suppressed"):
            if self.Chance(0.3):
                Props.append(Flag(Item, self.Chance(0.5)))
        if self.Chance(0.2):
            Props.append(Prop("ExternalGeometry", "App::PropertyLinkSubList", "LinkSubList", count="0"))
        return Name, "Sketcher::SketchObject", [Support] if Support else [], Props, {}

    def Sheet(self, Name: str = "Sheet") -> KObject:
        Node = Prop("cells", "Spreadsheet::PropertySheet")
        Cells = ElementTree.SubElement(Node, "Cells", {"Count": "0"})
        if self.Chance(0.7):
            _ = ElementTree.SubElement(Cells, "XLinks", {"count": self.Random.choice(("0", "0", "0", "1"))})
        Rows = [("A1", "", "Title"), ("B1", "Depth", self.Random.choice(("25 mm", "=25 mm", "2.5cm", "1 in", "25", "0.5 rad", "90 deg", "=A1*2", "1e400", "-0")))]
        if self.Chance(0.6):
            Rows.append(("C3", self.Random.choice(("Width", "Depth", "mm", "A1", "bad name")), self.Number()))
        for Address, Alias, Content in Rows:
            _ = ElementTree.SubElement(Cells, "Cell", {"address": Address, "content": Content, **({"alias": Alias} if Alias else {})})
        Cells.set("Count", str(len(Rows) + self.Chance(0.05)))
        return Name, "Spreadsheet::Sheet", [], [*self.Label(), Node], {}

    def Document(self, Objects: list[KObject], Entries: dict[str, bytes]) -> bytes:
        Root = Tree(Objects, {"SchemaVersion": self.Random.choice(("4", "4", "4", "3")), "ProgramVersion": "1.1R1 (Git)", "FileVersion": "1"})
        if self.Chance(0.4):
            Held = KNode("Properties", {"Count": "1"})
            Held.append(Text("Comment", self.Random.choice(KLabels)))
            Root.insert(0, Held)
        if self.Chance(0.2):
            Root.set("StringHasher", "1")
            Table = KNode("StringHasher2", {"file": "StringHasher.Table.txt", "count": "0"})
            Entries["StringHasher.Table.txt"] = b"StringTableStart v1 0\n"
            Root.insert(0, Table)
        if self.Chance(0.2):
            Entries["GuiDocument.xml"] = b"<Document/>"
        if self.Chance(0.2):
            Objects_ = Root.find("ObjectData")
            if Objects_ is not None and len(Objects_):
                Held = Objects_[0].find("Properties")
                if Held is not None:
                    Held.append(Prop("Blob", "App::PropertyFileIncluded", "File", file="Blob.bin"))
                    Held.set("Count", str(len(Held.findall("Property"))))
                    Entries["Blob.bin"] = bytes(self.Random.randrange(256) for _ in range(40))
        return Pack(Root, Entries, self.Random.choice((zipfile.ZIP_DEFLATED, zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)))

    def Part(self, Types: list[str]) -> bytes:
        Entries: dict[str, bytes] = {}
        Plane: KObject = ("XY_Plane", self.Random.choice(("App::Plane", "PartDesign::Plane")), [], [*self.Label(), self.Placement()], {})
        Objects = [Plane, self.Sketch("Sketch", self.Random.choice(("XY_Plane", "XY_Plane", "", "XZ_Plane"))), self.Sheet()]
        if Objects[1][2] == ["XZ_Plane"]:
            Objects[1][2].clear()
        Names: list[str] = []
        for Index, Type in enumerate(Types):
            Name = f"Step{Index}"
            Objects.append(self.Feature(Name, Type, list(Names), self.Random.choice(("Sketch", "")), Entries))
            Names.append(Name)
        if self.Chance(0.7):
            Body = [*self.Label(), Links("Group", ["Sketch", *Names])]
            if self.Chance(0.7):
                Body.append(Prop("Tip", "App::PropertyLink", "Link", value=self.Random.choice(Names or [""])))
            if self.Chance(0.2):
                Body.append(Text("MaterialId", "steel"))
            if self.Chance(0.5):
                Body.append(self.Shape("Body", Entries))
            Objects.append(("Body", self.Random.choice(("PartDesign::Body", "App::Part")), ["Sketch", *Names], Body, {}))
        if self.Chance(0.15):
            for Index in range(2):
                Held = [*self.Label(), Text("KitConfigurationId", self.Random.choice(("one", "two"))), Flag("Active", Index == 0), Links("SuppressedFeatures", Names)]
                Held.append(Prop("ParentConfiguration", "App::PropertyLink", "Link", value=self.Random.choice(("", "Config0"))))
                Objects.append((f"Config{Index}", "App::FeaturePython", [], Held, {}))
        if self.Chance(0.15):
            Pick = Prop("Selection", "App::PropertyLinkSubList", "LinkSubList", count="1")
            _ = ElementTree.SubElement(Pick[0], "Link", {"obj": "Sketch", "sub": self.Random.choice(("Edge1", ""))})
            Objects.append(("Pick", "App::FeaturePython", [], [*self.Label(), Text("KitSelectionId", "kit:selection:1"), Pick], {}))
        if self.Chance(0.5):
            self.Random.shuffle(Objects)
        return self.Document(Objects, Entries)

    def Pad(self) -> bytes:
        """A pad whose length formula may be linked to a sketch dimension or a cell."""
        Half = self.Random.choice(("5", "5.0000000000000000", "6"))
        Source = self.Random.choice(("Sketch.Constraints.Width / 2", "Sketch.Constraints.Width/2", "Sheet.Depth", "=Sheet.Depth", "Sketch.Constraints.Other / 2", "Width / 2"))
        Sketch = self.Sketch("Sketch", "XY_Plane")
        Sketch[3][:] = [Node for Node in Sketch[3] if Node.get("name") not in ("Constraints", "ExpressionEngine")]
        Rules = Prop("Constraints", "Sketcher::PropertyConstraintList", "ConstraintList", count="2")
        for Name, Type, Value in (("Width", "6", "10.0000000000000000"), (self.Random.choice(("Angle", "Angle", "Width")), "9", "1.5")):
            _ = ElementTree.SubElement(Rules[0], "Constrain", {"Name": Name, "Type": Type, "Value": Value, "First": "0", "FirstPos": "1", "IsDriving": "1", "IsActive": "1"})
        Sketch[3].append(Rules)
        Pad = [
            Prop("Profile", "App::PropertyLinkSub", "LinkSub", value="Sketch", count="0"), Prop("Length", "App::PropertyLength", "Float", value=Half),
            Enumeration("Type", 0), Formulas([(self.Random.choice(("Length", ".Length")), Source)]),
        ]
        Sheet = Prop("cells", "Spreadsheet::PropertySheet")
        Cells = ElementTree.SubElement(Sheet, "Cells", {"Count": "1"})
        _ = ElementTree.SubElement(Cells, "Cell", {"address": "B9", "alias": "Depth", "content": self.Random.choice(("5 mm", "=0.5 cm", "6", "5"))})
        Plane: KObject = ("XY_Plane", "App::Plane", [], [self.Placement()], {})
        return self.Document([Plane, ("Sheet", "Spreadsheet::Sheet", [], [Sheet], {}), Sketch, ("Pad", "PartDesign::Pad", ["Sketch"], Pad, {})], {})

    def Origin(self) -> bytes:
        """Free sketches on FreeCAD's own origin planes, which Kit turns into its own frames."""
        Turns = {"XY_Plane": ("0", "0", "0", "1"), "XZ_Plane": ("0.7071067811865475", "0", "0", "0.7071067811865476"), "YZ_Plane": ("0.5", "0.5", "0.5", "0.5")}
        Objects: list[KObject] = []
        for Name, Turn in Turns.items():
            Place = Prop("Placement", "App::PropertyPlacement", "PropertyPlacement", Px="0", Py="0", Pz="0", **dict(zip(("Q0", "Q1", "Q2", "Q3"), Turn, strict=True)))
            Objects.append((Name, "App::Plane", [], [*self.Label(), Text("Role", Name if self.Chance(0.9) else "Other"), Place], {}))
            Sketch = self.Sketch(f"On{Name}", Name)
            if self.Chance(0.8):
                Sketch[3][:] = [Node for Node in Sketch[3] if Node.get("name") not in ("Constraints", "ExpressionEngine")]
                for Listed in Sketch[3]:
                    if Listed.get("name") == "Geometry":
                        for Curve in [Node for Node in Listed[0] if Node.get("type") == "Part::GeomOffsetCurve"]:
                            Listed[0].remove(Curve)
            Objects.append(Sketch)
        return self.Document(Objects, {})

    def Angles(self) -> bytes:
        """Ellipses whose axis is stored as an angle, so that the output holds many sines and cosines."""
        Listed = Prop("Geometry", "Part::PropertyGeometryList", "GeometryList")
        for Index in range(2000):
            Angle = self.Random.choice((self.Random.uniform(-7, 7), self.Random.uniform(-1e-3, 1e-3), self.Random.uniform(-1e6, 1e6), round(self.Random.uniform(-7, 7), 2)))
            Node = ElementTree.SubElement(Listed[0], "Geometry", {"type": "Part::GeomEllipse", "id": str(Index + 1)})
            _ = ElementTree.SubElement(Node, "Ellipse", {"CenterX": "0", "CenterY": "0", "MajorRadius": "2", "MinorRadius": "1", "AngleXU": repr(Angle)})
        return self.Document([("Sketch", "Sketcher::SketchObject", [], [Listed], {})], {})

    def Assembly(self, Linked: tuple[str, ...] = ("", "", "", "missing.FCStd", "/abs/x.FCStd", "sub\\part.FCStd", "../up.FCStd")) -> bytes:
        Entries: dict[str, bytes] = {}
        Objects: list[KObject] = [("Shape", "Part::Feature", [], [*self.Label(), self.Shape("Shape", Entries)], {})]
        Names: list[str] = []
        for Index in range(self.Random.randrange(1, 5)):
            Name = f"Link{Index}"
            File = self.Random.choice(Linked)
            Held = [*self.Label(), ExternalLink("LinkedObject", self.Random.choice(("Shape", "Shape", "Gone", "")), (), File), self.Placement()]
            if self.Chance(0.5):
                Held.append(self.Placement("LinkPlacement"))
            if self.Chance(0.4):
                Held.append(Flag("Visibility", self.Chance(0.5)))
            if self.Chance(0.2):
                Held += [Links("Group", []), Flag("Rigid", True)]
            Objects.append((Name, "App::Link", [], Held, {}))
            Names.append(Name)
        Joints: list[str] = []
        Kinds = ("Fixed", "Revolute", "Cylindrical", "Slider", "Ball", "Distance", "Parallel", "Perpendicular", "Angle", "RackPinion", "Screw", "Gears", "Belt")
        for Index in range(self.Random.randrange(5)):
            Name = f"Joint{Index}"
            Held = [*self.Label(), Prop("Proxy", "App::PropertyPythonObject", "Python", **{"value": "bnVsbA==", "encoded": "yes", "module": "JointObject", "class": "Joint"})]
            if self.Chance(0.25):
                Held.append(Prop("ObjectToGround", "App::PropertyLink", "Link", value=self.Random.choice(Names)))
            else:
                Held.append(Enumeration("JointType", self.Random.randrange(-1, 14), Kinds))
                for Side in ("1", "2"):
                    Parts = tuple(f"{self.Random.choice([*Names, 'Gone'])}.{Part}" for Part in self.Random.choice((("Face1",), ("Edge2", "Vertex3"), ("sub.Axis1", "Plane"), ("Body.",))))
                    Held.append(ExternalLink(f"Reference{Side}", "Assembly", Parts if self.Chance(0.9) else ()))
                    if self.Chance(0.7):
                        Held.append(self.Placement(f"Placement{Side}"))
                for Item in ("Distance", "Distance2", "Angle", "LengthMin", "AngleMax"):
                    if self.Chance(0.6):
                        Held.append(Prop(Item, "App::PropertyFloat", "Float", value=self.Number()))
                for Item in ("EnableLengthMin", "EnableAngleMax", "Suppressed", "Driving"):
                    if self.Chance(0.4):
                        Held.append(Flag(Item, self.Chance(0.7)))
                if self.Chance(0.2):
                    Held.append(Text("MateType", self.Random.choice(("gear", "width", "odd"))))
                if self.Chance(0.3):
                    Held.append(Formulas([("Distance", "Sheet.Depth"), ("Angle", "2 deg")]))
            Objects.append((Name, "App::FeaturePython", [], Held, {}))
            Joints.append(Name)
        if self.Chance(0.7):
            Objects.append(("Joints", self.Random.choice(("Assembly::JointGroup", "App::DocumentObjectGroup")), [], [*self.Label(), Links("Group", Joints)], {}))
        Type = self.Random.choice(("Assembly::AssemblyObject", "Assembly::AssemblyObject", "App::Part", "App::DocumentObjectGroup"))
        Objects.append(("Assembly", Type, [], [*self.Label(), Links("Group", [Name for Name in Names if self.Chance(0.8)]), self.Placement()], {}))
        return self.Document(Objects, Entries)

    def Folder(self) -> dict[str, bytes]:
        """Assemblies that link to each other's files, to broken ones, and out of their folder."""
        Names = ("main.FCStd", "part.FCStd", "sub/inner.FCStd", "sub/deep.fcstd", "broken.FCStd", "notes.txt")
        Near = ("part.FCStd", "sub/inner.FCStd", "./sub//deep.fcstd", "sub/../part.FCStd", "broken.FCStd", "main.FCStd", "notes.txt", "gone.FCStd", "")
        Below = ("../part.FCStd", "deep.fcstd", "inner.FCStd", "../main.FCStd", "../../outside.FCStd", "")
        Made = (self.Assembly(Near), self.Part(["PartDesign::Pad"]), self.Assembly(Below), self.Assembly(Below), self.Damage(self.Pad()), b"notes")
        return dict(zip(Names, Made, strict=True))

    def Legacy(self) -> bytes:
        """The same document in the layout that the first FreeCAD versions wrote."""
        Data = self.Random.choice((self.Pad, self.Origin, self.Mesh))()
        with zipfile.ZipFile(io.BytesIO(Data)) as Archive:
            Entries = {Info.filename: Archive.read(Info) for Info in Archive.infolist()}
        Xml = Entries["Document.xml"].decode()
        Xml = re.sub(r"<(/?)(Object|Objects|ObjectData)(?=[ />])", lambda Found: f"<{Found[1]}Feature{Found[2][6:]}", Xml)
        Xml = Xml.replace('SchemaVersion="4"', 'SchemaVersion="2"')
        if self.Chance(0.1):
            Xml = Xml.replace("<FeatureData ", "<Other ").replace("</FeatureData>", "</Other>")
        return Zipped({**Entries, "Document.xml": Xml.encode()})

    def Mesh(self) -> bytes:
        Order = self.Random.choice("<>")
        Points = [tuple(self.Random.uniform(-9, 9) for _ in range(3)) for _ in range(4)]
        Facets = [(0, 1, 2), (0, 2, self.Random.choice((3, 3, 3, 9)))]
        Data = struct.pack(f"{Order}II", 2695938256, 65536) + b"MESH" * 64 + struct.pack(f"{Order}II", len(Points), len(Facets))
        Data += b"".join(struct.pack(f"{Order}fff", *Point) for Point in Points) + b"".join(struct.pack(f"{Order}IIIIII", *Facet, 0, 0, 0) for Facet in Facets)
        Data += struct.pack(f"{Order}ffffff", *([0.0] * 6))
        Node = Prop("Mesh", "Mesh::PropertyMeshKernel", "Mesh")
        Entries: dict[str, bytes] = {}
        if self.Chance(0.4):
            Held = ElementTree.SubElement(Node[0], "Points", {"Count": "4"})
            for Point in Points:
                _ = ElementTree.SubElement(Held, "P", dict(zip("xyz", map(repr, Point), strict=True)))
            Held = ElementTree.SubElement(Node[0], "Faces", {"Count": "2"})
            for Facet in Facets:
                _ = ElementTree.SubElement(Held, "F", {f"p{Index}": str(Value) for Index, Value in enumerate(Facet)})
        else:
            Node[0].set("file", "Mesh.bms")
            Entries["Mesh.bms"] = Data if self.Chance(0.8) else Data[: self.Random.randrange(len(Data))]
        return self.Document([("Scan", "Mesh::Feature", [], [*self.Label(), Node], {})], Entries)

    def Damage(self, Data: bytes) -> bytes:
        """Changes that a broken download or a careless tool makes to an archive or its document."""
        Kind = self.Random.randrange(12)
        if Kind == 0:
            return Data[: self.Random.randrange(len(Data))]
        if Kind == 1:
            Copy = bytearray(Data)
            Copy[self.Random.randrange(len(Copy))] ^= 1 << self.Random.randrange(8)
            return bytes(Copy)
        if Kind == 2:
            return b"lead" * self.Random.randrange(1, 9) + Data
        if Kind == 3:
            return Data + b"\0" * self.Random.randrange(1, 40)
        with zipfile.ZipFile(io.BytesIO(Data)) as Archive:
            Entries = {Info.filename: Archive.read(Info) for Info in Archive.infolist()}
        Xml = Entries.pop("Document.xml").decode()
        if Kind == 4 and Entries:
            _ = Entries.pop(self.Random.choice(sorted(Entries)))
        elif Kind == 5:
            Entries[self.Random.choice(("../evil", "a//b", "/abs", "a\\b", "ok/file.txt"))] = b"x"
        elif Kind == 6:
            Spots = [Found.span(1) for Found in re.finditer(r'[Cc]ount="(\d+)"', Xml)]
            Start, End = self.Random.choice(Spots)
            Xml = Xml[:Start] + self.Random.choice(("99", "x", "", "-1", " 1 ")) + Xml[End:]
        elif Kind == 7:
            Xml = Xml.replace('SchemaVersion="4"', f'SchemaVersion="{self.Random.choice(("1", "5", "x", "", "9999"))}"')
        elif Kind == 8:
            Names = re.findall(r'<Object [^>]*name="(\w+)"', Xml)
            Xml = Xml.replace(f'name="{self.Random.choice(Names)}"', f'name="{self.Random.choice([*Names, "No Good", "1st", ""])}"', self.Random.randrange(1, 3))
        elif Kind == 9:
            Xml = self.Random.choice((Xml.replace("?>", "?><!DOCTYPE x>", 1), Xml[: len(Xml) // 2], Xml.replace("</Document>", ""), "", Xml.replace("&amp;", "&"), Xml + "<x/>"))
        elif Kind == 10:
            Spot = self.Random.choice([Found.start() for Found in re.finditer("<", Xml)][1:])
            Xml = Xml[:Spot] + self.Random.choice(("<!-- note -->", "<![CDATA[raw]]>", "&#65;", "&bad;", "<?pi x?>", "\x01")) + Xml[Spot:]
        elif Kind == 11:
            Names = re.findall(r'<Object [^>]*name="(\w+)"', Xml)
            Rows = "".join(f'<ObjectDeps Name="{Name}" Count="1"><Dep Name="{Next}"/></ObjectDeps>' for Name, Next in zip(Names, Names[1:] + Names[:1], strict=True))
            Xml = re.sub(r"<ObjectDeps.*</ObjectDeps>|<ObjectDeps[^>]*/>", "", Xml, flags=re.DOTALL).replace("<Object type", Rows + "<Object type", 1)
        return Zipped({"Document.xml": Xml.encode(), **Entries})


def Zipped(Entries: dict[str, bytes]) -> bytes:
    Stream = io.BytesIO()
    with zipfile.ZipFile(Stream, "w", zipfile.ZIP_DEFLATED) as Archive:
        for Name, Value in Entries.items():
            Archive.writestr(zipfile.ZipInfo(Name, (2026, 1, 1, 0, 0, 0)), Value, zipfile.ZIP_DEFLATED)
    return Stream.getvalue()


def Prism(Shift: float, Height: float) -> object:
    Points = [PlaneVector(X + Shift, Y) for X, Y in ((0.0, 0.0), (10.0, 0.0), (10.0, 6.0), (0.0, 6.0))]
    Outline = tuple(LineGeometry(Start, End) for Start, End in zip(Points, Points[1:] + Points[:1], strict=True))
    return BuildPrism(f"prism{Shift}", KTransformIdentity, Outline, 0.0, Height)[0]


@functools.cache
def MakeShapes() -> list[bytes]:
    """Shape files that decode, that hold unsupported geometry, and that are broken in small ways."""
    Ring = ((10.0, 0.0), (30.0, 0.0), (30.0, 20.0), (10.0, 20.0))
    Cut = 4.0 * math.pi / 3.0
    Center = PlaneVector(0.0, 0.0)
    Round = (ArcGeometry(Center, 5.0, 0.0, Cut), LineGeometry(PlaneVector(5.0 * math.cos(Cut), 5.0 * math.sin(Cut)), PlaneVector(5.0, 0.0)))
    Models = [
        Prism(0.0, 5.0), JoinRevModels((Prism(0.0, 5.0), Prism(20.0, 1 / 3))), BuildPolySweep("arc", Ring, KOriginZero, KAxisZ, KAxisX, 0.0, 1.25),
        BuildFullSweep("ring", Ring, KOriginZero, KAxisZ, KAxisX), BuildTrimPrism("cut", KTransformIdentity, Round, -2.0, 6.0)[0],
        BuildPolySweep("cone", ((10.0, 10.0), (5.0, 40.0), (40.0, 40.0), (30.0, 10.0)), KOriginZero, KAxisZ, KAxisX, 0.0, math.pi / 2.0),
    ]
    Good = [BrepModelBrep(Model) for Model in Models]
    Good.append(BrepModelBrep(Models[0], RootTranslation=SpaceVector(-4.0, 4.0, 2.25)))
    Box = Good[0]
    Turn = b"Locations 3\n1\n0 -1 0 1\n1 0 0 2\n0 0 1 3\n1\n2 0 0 0\n0 2 0 0\n0 0 2 0\n2 1 2 2 -1 0\n"
    for Place in (b"1", b"2", b"3"):
        Good.append(re.sub(rb"(\+\d+) 0\s*$", rb"\1 " + Place + b"\n", Box.replace(b"Locations 0\n", Turn)))
    Skewed = b"Locations 1\n1\n1 0.5 0 0\n0 1 0 0\n0 0 1 0\n"
    Bad = [
        re.sub(rb"(\+\d+) 0\s*$", rb"\1 1\n", Box.replace(b"Locations 0\n", Skewed)), Box[: len(Box) // 2], Box + b"\nextra", b"", b"CASCADE Topology V3\n",
        b"\nCASCADE Topology V1, (c) Matra-Datavision\nfixture\n", Box.replace(b"Surfaces ", b"Surfaces 1", 1), Box.replace(b"\nEd\n", b"\nXx\n", 1),
        b"DBRep_DrawableShape\n" + Box.lstrip(), Box.replace(b"\nFa\n", b"\nFa\n0 ", 1), b"\xff\xfe" + Box,
    ]
    return Good * 3 + Bad


def Embedded(Index: int) -> bytes:
    Value = ParameterValue(10.0 + Index, ValueKind.LENGTH, "mm")
    Document = CadDocument(CadSource("test", "", ""), (Configuration("c", "Default", active=True),), (Parameter("p", "Width", Value),), (), (), (), (), ())
    Stream = io.BytesIO()
    _ = FreeCadAdapter().write(Document, Stream)
    return Stream.getvalue()


def MainEntry() -> int:
    Parser = argparse.ArgumentParser()
    _ = Parser.add_argument("folder")
    _ = Parser.add_argument("--count", type=int, default=60)
    _ = Parser.add_argument("--seed", default="", help="another text gives other files")
    Options = Parser.parse_args()
    Folder = Path(Options.folder)
    Folder.mkdir(parents=True, exist_ok=True)
    Kinds = sorted({*Protocol.FEATURE_KIND_BY_TYPE_ID, *Protocol.PRIMITIVE_FEATURE_TYPE_IDS, "Odd::Type"})
    Files: dict[str, bytes] = {}
    for Index in range(max(Options.count, -(-len(Kinds) // 3))):
        Make = Maker(f"{Options.seed}part {Index}")
        Types = [Kinds[(Index * 3 + Step) % len(Kinds)] for Step in range(3)]
        Files[f"part-{Index:03}"] = Make.Part([*Types, "PartDesign::Pad"][: Make.Random.randrange(1, 5)] if Index >= len(Kinds) // 3 else Types)
    for Index in range(Options.count):
        Files[f"pad-{Index:03}"] = Maker(f"{Options.seed}pad {Index}").Pad()
        Files[f"assembly-{Index:03}"] = Maker(f"{Options.seed}assembly {Index}").Assembly()
        Files[f"origin-{Index:03}"] = Maker(f"{Options.seed}origin {Index}").Origin()
        Files[f"mesh-{Index:03}"] = Maker(f"{Options.seed}mesh {Index}").Mesh()
    Whole = sorted(Files)
    for Index in range(Options.count * 3):
        Make = Maker(f"{Options.seed}damage {Index}")
        Files[f"damaged-{Index:03}"] = Make.Damage(Files[Make.Random.choice(Whole)])
    for Index in range(3):
        Files[f"angles-{Index}"] = Maker(f"{Options.seed}angles {Index}").Angles()
        Files[f"embedded-{Index}"] = Embedded(Index)
    for Index in range(Options.count // 3):
        Files[f"legacy-{Index:03}"] = Maker(f"{Options.seed}legacy {Index}").Legacy()
    Files = {f"{Name}.FCStd": Data for Name, Data in Files.items()}
    for Index in range(Options.count // 2):
        Files |= {f"linked-{Index:03}/{Name}": Data for Name, Data in Maker(f"{Options.seed}linked {Index}").Folder().items()}
    for Name, Data in Files.items():
        (Folder / Name).parent.mkdir(parents=True, exist_ok=True)
        _ = (Folder / Name).write_bytes(Data)
    print(f"{len(Files)} files in {Folder}")
    return 0


if __name__ == "__main__":
    raise SystemExit(MainEntry())
