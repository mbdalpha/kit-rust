"""Build CATIA files that carry a Kit document, as input for CompareDecode.py.

usage: EmbedCatia.py FOLDER NATIVE.CATPart [DOCUMENT.json...]

Every document goes into a container of its own, with the file suffix that fits it and once with the other one.
A few more files are damaged, and the last ones add a document to the native file, as Kit's writer does.
"""

import dataclasses
import hashlib
import struct
import sys
import zlib
from pathlib import Path

KRoot = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KRoot / "src"), str(KRoot / "Cli")]

from convert.adapters.catia.Container import append_cfv2_stream, build_cfv2  # noqa: E402
from interchange import BrepPayload, CadDocument, CadSource, Configuration, Parameter, ParameterValue, PayloadRole, ValueKind  # noqa: E402

KName = "KitInterchange"
KSaved = "catia:preserved-native-document"


def Packed(Text: bytes) -> bytes:
    return b"KITCFV2\x01" + struct.pack(">Q", len(Text)) + hashlib.sha256(Text).digest() + zlib.compress(Text, 9)


def MainEntry() -> int:
    Folder, Native = Path(sys.argv[1]), Path(sys.argv[2])
    Folder.mkdir(parents=True, exist_ok=True)
    Count = 0

    def Save(Name: str, Data: bytes) -> None:
        nonlocal Count
        _ = (Folder / Name).write_bytes(Data)
        Count += 1

    Text = b""
    for Index, Item in enumerate(sys.argv[3:]):
        Text = Path(Item).read_bytes()
        try:
            Suffix = ".CATPart" if CadDocument.from_json(Text.decode()).assembly is None else ".CATProduct"
        except Exception:  # noqa: BLE001  a document that Python refuses is still a useful case
            Suffix = ".CATPart"
        Save(f"doc-{Index:03}{Suffix}", build_cfv2(((KName, Packed(Text)),)))
        if Index < 3:
            Save(f"other-{Index}{'.CATPart' if Suffix == '.CATProduct' else '.CATProduct'}", build_cfv2(((KName, Packed(Text)),)))
    Good = Packed(Text)
    Damaged = {
        "header": b"KITCFV3\x01" + Good[8:], "length": Good[:8] + struct.pack(">Q", 5) + Good[16:], "hash": Good[:20] + b"\0\0" + Good[22:],
        "cut": Good[:-3], "tail": Good + b"tail", "adler": Good[:-1] + bytes([Good[-1] ^ 1]), "huge": Good[:8] + b"\xff" * 8 + Good[16:],
        "short": b"KIT", "not-json": Packed(b"not-json"), "not-utf8": Packed(b"\xff"), "list": Packed(b"[]"), "deep": Packed(b"[" * 300 + b"]" * 300),
        "depth-in-text": Packed(b'"' + b"[" * 300 + b'"'),
    }
    for Name, Data in Damaged.items():
        Save(f"bad-{Name}.CATPart", build_cfv2(((KName, Data),)))
    Source = Native.read_bytes()
    Save("appended.CATPart", append_cfv2_stream(Source, KName, Good))
    # A document that keeps the native file is an overlay when the rest of the container is unchanged.
    Digest = hashlib.sha256(Source).digest()
    Token = Digest.hex()
    Kept = BrepPayload(f"{KSaved}:{Token}", "catia.v5.cfv2", "native_document", "CATPart", Token, Source, role=PayloadRole.DOCUMENT)
    Binding = BrepPayload(f"{KSaved}-binding:{Token}", "catia.v5.sha256", "native_document_binding", "sha256", hashlib.sha256(Digest).hexdigest(), Digest, role=PayloadRole.VERIFICATION)
    Sole = Configuration("one", "Default", active=True)
    Length = Parameter("length", "Length", ParameterValue(ValueKind.LENGTH, 5.0, "mm"))
    Plain = CadDocument(CadSource("test.format", "part", "0" * 64), (Sole,), (Length,), (), (), (), (), (), metadata={"catia.document_type": "old", "kit.wrapper_metadata_keys": ["mine"], "mine": 1, "parity": "\u00e9"})
    for Name, Payloads in (("overlay", (Kept, Binding)), ("overlay-unbound", (Kept,)), ("overlay-twice", (Kept, Binding, Binding))):
        Document = dataclasses.replace(Plain, brep_payloads=Payloads)
        Save(f"{Name}.CATPart", append_cfv2_stream(Source, KName, Packed(Document.to_json(indent=None).encode())))
    print(f"{Count} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(MainEntry())
