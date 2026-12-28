"""Save the documents that Kit's own tests validate, as input for CompareJson.py.

usage: CollectDocuments.py FOLDER [TEST_PATH...]

Runs the tests at these paths of the checkout with pytest (tests/Interchange when none is given) and writes every
distinct document that is validated or written as JSON, up to 200 KB each. Test results do not matter here and are only counted.
"""

import collections
import hashlib
import sys
from pathlib import Path

KRoot = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KRoot), str(KRoot / "src"), str(KRoot / "Cli")]

import pytest  # noqa: E402

from interchange import CadDocument  # noqa: E402
from interchange.serialization.JsonCodec import DumpJson  # noqa: E402


def MainEntry() -> int:
    Folder = Path(sys.argv[1])
    Folder.mkdir(parents=True, exist_ok=True)
    Active = [False]
    Skipped: collections.Counter[str] = collections.Counter()

    def Wrap(Name: str) -> None:
        Inner = getattr(CadDocument, Name)

        def Save(Document: CadDocument, *Values: object, **Named: object) -> object:
            if not Active[0]:
                Active[0] = True
                try:
                    Text = DumpJson(Document, IndentSize=None).encode("utf-8", "surrogatepass")
                    if len(Text) <= 200_000:
                        _ = (Folder / f"{hashlib.sha256(Text).hexdigest()[:16]}.json").write_bytes(Text)
                except Exception as Error:  # noqa: BLE001  a document without JSON is no input
                    Skipped[type(Error).__name__] += 1
                finally:
                    Active[0] = False
            return Inner(Document, *Values, **Named)

        setattr(CadDocument, Name, Save)

    for Name in ("validate", "assert_valid", "to_json"):
        Wrap(Name)
    Targets = sys.argv[2:] or ["tests/Interchange"]
    Options = ["-q", "--tb=no", "-p", "no:cacheprovider", f"--rootdir={KRoot}", "-c", str(KRoot / "pyproject.toml")]
    Code = pytest.main([*Options, *(str(KRoot / Target) for Target in Targets)])
    print(f"pytest ended with {int(Code)}; {len(list(Folder.glob('*.json')))} documents saved, {dict(Skipped)} without JSON")
    return 0


if __name__ == "__main__":
    raise SystemExit(MainEntry())
