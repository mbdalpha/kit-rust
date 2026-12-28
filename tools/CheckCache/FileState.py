from __future__ import annotations

from typing import NamedTuple


# both copies matter because some checks read the git index and others read the working tree
class FileState(NamedTuple):
    Index: str
    Content: str
