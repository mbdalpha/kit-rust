"""Write blood/modelschema.blood: the interchange type registry of Python Kit as constant tables.

usage: GenerateSchema.py OUTPUT

Run it with an interpreter that has Python Kit installed. Names, defaults and accepted keys come from the
live classes, so the port cannot drift from them.
"""

import dataclasses
import enum
import json
import sys
from pathlib import Path

import interchange  # noqa: F401  registers every type
from interchange.assembly import AssemblyData
from interchange.brep.Curves.BrepCurves import BrepCurve
from interchange.brep.Curves.BrepPcurves import BrepPcurve
from interchange.brep.Surfaces.BrepSurfaces import BrepSurface
from interchange.Compatibility.PythonCompat import GetModelRepr, GetSlotNames
from interchange.Core.Reflection import CanonName
from interchange.document.Models.DocumentIdentity import GetIdFields
from interchange.document.Models.DocumentModel import CadDocument
from interchange.Features.FeatureContract import FeatureDef
from interchange.Payloads.PayloadRules import KLegacyPayloadRules
from interchange.serialization.EncodeData import ToData
from interchange.serialization.GetMapFields import GetMapFieldsMut
from interchange.serialization.TypeRegistry import KTypeRegistry
from interchange.serialization.Wire import GetWireField, ResolveField
from interchange.serialization.WireFields import KTypeWireFields, KWireFields

KRequired, KKeywordOnly, KMapping, KTuple = 1, 2, 4, 8
KFamilies = (FeatureDef, BrepCurve, BrepPcurve, BrepSurface)


def Quote(Text: str) -> str:
    return json.dumps(Text).replace("$", "$$")


def Table(Name: str, Kind: str, Items: list[str], Public: bool = True) -> str:
    Lines, Line = [], "   "
    for Item in Items:
        if len(Line) + len(Item) > 150:
            Lines.append(Line)
            Line = "   "
        Line += f" {Item},"
    Lines.append(Line)
    return f"{'pub ' if Public else ''}const {Name}: [{Kind}; {len(Items)}] = [\n" + "\n".join(Lines) + "\n]\n"


def Constant(Name: str) -> str:
    Result = ""
    for Index, Letter in enumerate(Name):
        if Index and Letter.isupper() and (Name[Index - 1].islower() or Name[Index - 1].isdigit()):
            Result += "_"
        Result += Letter.upper()
    return Result


def DefaultText(Field: "dataclasses.Field[object]") -> str:
    if Field.default is not dataclasses.MISSING:
        return json.dumps(ToData(Field.default), sort_keys=True)
    if Field.default_factory is not dataclasses.MISSING:
        return json.dumps(ToData(Field.default_factory()), sort_keys=True)
    return ""


def ShownFields(Type: type[object], Ordered: list[str]) -> list[tuple[int, str]]:
    """The fields that Python's `repr` prints: constructor position and printed name."""
    if Type.__repr__ is GetModelRepr:
        Shown = [(Name, GetWireField(Name, Type)) for Name in GetSlotNames(Type)]
    else:
        Shown = [(Field.name, Field.name) for Field in dataclasses.fields(Type)]
    Slots = [Ordered.index(Name if Name in Ordered else ResolveField(Type, Name)) for Name, _ in Shown]
    if sorted(Slots) != list(range(len(Ordered))):
        raise SystemExit(f"{Type.__name__}: repr shows {Shown}, constructor takes {Ordered}")
    return [(Slot, Name) for Slot, (_, Name) in zip(Slots, Shown, strict=True)]


def MainEntry() -> int:
    Records = sorted((Name, Type) for Name, Type in KTypeRegistry.items() if not issubclass(Type, enum.Enum))
    Enums = sorted((Name, Type) for Name, Type in KTypeRegistry.items() if issubclass(Type, enum.Enum))
    Names: dict[str, int] = {}
    Defaults: dict[str, int] = {"": 0}
    From, FieldName, FieldWire, Flags, Default, Order = [0], [], [], [], [], []
    AliasFrom, AliasKey, AliasSlot = [0], [], []
    Shown: list[tuple[int, str]] = []
    for Name, Type in Records:
        Code = Type.__init__.__code__
        Count = Code.co_argcount - 1
        Given = Code.co_varnames[1 : 1 + Count + Code.co_kwonlyargcount]
        # Two records keep a pascal case constructor parameter beside a snake case field.
        Fields = {Field.name if Field.name in Given else ResolveField(Type, Field.name): Field for Field in dataclasses.fields(Type)}
        if set(Given) != set(Fields):
            raise SystemExit(f"{Name}: constructor takes {Given}, fields are {tuple(Fields)}")
        Maps = GetMapFieldsMut(Type, {})
        Ordered = list(Given)
        Wires = [GetWireField(Item, Type) for Item in Ordered]
        for Index, Item in enumerate(Ordered):
            Text = DefaultText(Fields[Item])
            FieldName.append(Names.setdefault(Item, len(Names)))
            FieldWire.append(Wires[Index])
            Flags.append((0 if Text else KRequired) | (KKeywordOnly if Index >= Count else 0) | (KMapping if Fields[Item].name in Maps else 0) | (KTuple if str(Fields[Item].type).startswith("tuple[") else 0))
            Default.append(Defaults.setdefault(Text, len(Defaults)))
        Shown += ShownFields(Type, Ordered)
        Order += sorted(range(len(Ordered)), key=lambda Index: Wires[Index])
        Keys = {}
        for Key in {*Ordered, *Wires, *(Field.name for Field in Fields.values())}:
            Once = ResolveField(Type, Key)
            Keys[Key] = ResolveField(Type, Once)
        for Key in sorted(Keys):
            AliasKey.append(Key)
            AliasSlot.append(Ordered.index(Keys[Key]) if Keys[Key] in Ordered else 255)
        AliasFrom.append(len(AliasKey))
        From.append(len(FieldName))
    Text = [
        "// Generated by tools/BloodParity/GenerateSchema.py. Do not edit.\nnamespace kit.schema\n",
        f"pub const REQUIRED: u8 = {KRequired}\npub const KEYWORD_ONLY: u8 = {KKeywordOnly}\npub const MAPPING: u8 = {KMapping}\npub const TUPLE: u8 = {KTuple}\n",
        "/// Records by wire name, which is also their type number.",
        Table("RECORDS", "str", [Quote(Name) for Name, _ in Records]),
        "/// The names Python's constructor errors use.",
        Table("CLASSES", "str", [Quote(Type.__init__.__qualname__.removesuffix(".__init__")) for _, Type in Records]),
        "/// The names Python's hash errors use.",
        Table("RUNTIME", "str", [Quote(f"{Type.__module__}.{Type.__qualname__}") for _, Type in Records]),
        Table("CANONICAL", "str", [Quote(CanonName(Type)) for _, Type in Records]),
        "/// The base class of each record: 0 is none, then feature definition, curve, pcurve and surface.",
        Table("FAMILY", "u8", [str(next((Index + 1 for Index, Base in enumerate(KFamilies) if issubclass(Type, Base)), 0)) for _, Type in Records]),
        "/// Whether Python objects of this type have an `id`.",
        Table("HAS_ID", "bool", [str(hasattr(Type, "id")).lower() for _, Type in Records]),
        "/// The groups of items with ids: attribute number and label.",
        Table("DOCUMENT_GROUPS", "(u16, str)", [f"({Names[Name]}, {Quote(Label)})" for Name, Label in GetIdFields(CadDocument)]),
        Table("ASSEMBLY_GROUPS", "(u16, str)", [f"({Names[Name]}, {Quote(Label)})" for Name, Label in GetIdFields(AssemblyData)]),
        "/// The fields of record `t` are FIELD_FROM[t]..FIELD_FROM[t + 1], in constructor order.",
        Table("FIELD_FROM", "u16", list(map(str, From))),
        Table("FIELD_NAME", "u16", list(map(str, FieldName))),
        Table("FIELD_WIRE", "str", list(map(Quote, FieldWire))),
        Table("FIELD_FLAGS", "u8", list(map(str, Flags))),
        Table("FIELD_DEFAULT", "u8", list(map(str, Default))),
        "/// Field slots of each record in the order their wire names sort.",
        Table("WIRE_ORDER", "u8", list(map(str, Order))),
        "/// Field slots of each record in the order its `repr` shows them, and the names it shows.",
        Table("SHOWN_SLOT", "u8", [str(Slot) for Slot, _ in Shown]),
        Table("SHOWN_NAME", "str", [Quote(Name) for _, Name in Shown]),
        Table("ALIAS_FROM", "u16", list(map(str, AliasFrom))),
        "/// Keys each record accepts, sorted, and the slot they fill. 255 is a key its constructor refuses.",
        Table("ALIAS_KEY", "str", list(map(Quote, AliasKey))),
        Table("ALIAS_SLOT", "u8", list(map(str, AliasSlot))),
        "/// Python attribute names, by name number.",
        Table("NAMES", "str", list(map(Quote, Names))),
        "/// Default values as interchange JSON. The first is for fields without one.",
        Table("DEFAULTS", "str", list(map(Quote, Defaults))),
        Table("ENUMS", "str", [Quote(Name) for Name, _ in Enums]),
        Table("ENUM_FROM", "u16", [str(sum(len(Type) for _, Type in Enums[:Index])) for Index in range(len(Enums) + 1)]),
        Table("ENUM_VALUES", "str", [Quote(Item.value) for _, Type in Enums for Item in Type]),
        Table("ENUM_NAMES", "str", [Quote(Item.name) for _, Type in Enums for Item in Type]),
        "/// Field names that Python renames on the wire, for every record.",
        Table("RENAMED", "(str, str)", [f"({Quote(Key)}, {Quote(Value)})" for Key, Value in KWireFields.items()]),
        "/// The same for one record: its canonical name, the field and the wire name.",
        Table("RENAMED_IN", "(str, str, str)", [f"({Quote(Type)}, {Quote(Key)}, {Quote(Value)})" for Type, Items in KTypeWireFields.items() for Key, Value in Items.items()]),
        "/// Payload rules for old documents: role, extension, then formats, kinds, schemas and source suffixes joined by `|`.",
        Table("PAYLOAD_RULES", "[str; 6]", ["[" + ", ".join(map(Quote, [Rule.role.value, Rule.file_extension, *("|".join(sorted(Items)) for Items in (Rule.format_ids, Rule.kinds, Rule.schemas, Rule.source_suffixes))])) + "]" for Rule in KLegacyPayloadRules]),
    ]
    Text += ["// Record type numbers."] + [f"pub const T_{Constant(Name)}: u16 = {Index}" for Index, (Name, _) in enumerate(Records)]
    Text += ["\n// Enum type numbers."] + [f"pub const E_{Constant(Name)}: u16 = {Index}" for Index, (Name, _) in enumerate(Enums)]
    Text += ["\n// Attribute name numbers. NP_ is for pascal case names, some of which also exist in snake case."]
    Text += [f"pub const {'NP' if Name[0].isupper() else 'N'}_{Constant(Name)}: u16 = {Index}" for Name, Index in Names.items()]
    _ = Path(sys.argv[1]).write_text("\n".join(Text) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(MainEntry())
