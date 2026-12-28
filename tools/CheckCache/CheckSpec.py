from __future__ import annotations

from typing import NamedTuple


# the unit decides how much work one edited file can repeat so each check states it explicitly
class CheckSpec(NamedTuple):
    Name: str
    Command: tuple[str, ...]
    Unit: str = "Tree"
    Roots: tuple[str, ...] = ("",)
    Suffixes: tuple[str, ...] = ("",)
    Guards: tuple[str, ...] = ()
    Skips: tuple[str, ...] = ()
    Chunk: int = 128
