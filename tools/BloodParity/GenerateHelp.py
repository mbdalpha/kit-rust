"""Write blood/help.blood from the argument parsers of Python Kit.

usage: GenerateHelp.py HELP_BLOOD
"""

import contextlib
import io
import os
import sys
from argparse import ArgumentParser
from pathlib import Path

from convert.Commands.BuildParser import BuildParser
from KitCli.CompareShortcut import CompareShortcut

KNames = ("formats", "convert", "decode", "prepare-fusion", "publish-fusion", "research", "run")


def Literal(Text: str) -> str:
    return '"' + Text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("$", "$$") + '"'


def Functions(Name: str, Usage: str, Help: str) -> str:
    return f"pub fn {Name}_usage() -> str {{ {Literal(Usage)} }}\n\npub fn {Name}() -> str {{ {Literal(Help)} }}\n"


def CompareHelp() -> str:
    Output = io.StringIO()
    with contextlib.redirect_stdout(Output), contextlib.suppress(SystemExit):
        _ = CompareShortcut(["compare", "-h"])
    return Output.getvalue()


def MainEntry() -> None:
    os.environ.update(COLUMNS="80", NO_COLOR="1")
    Root = BuildParser("0.1.0")
    Commands = next(Action.choices for Action in Root._actions if Action.dest == "Command")
    Parsers: list[tuple[str, ArgumentParser]] = [("root", Root), ("compare_stub", Commands["compare"])]
    Parsers += [(Name.replace("-", "_"), Commands[Name]) for Name in KNames]
    Parts = [Functions(Name, Parser.format_usage(), Parser.format_help()) for Name, Parser in Parsers]
    Compare = CompareHelp()
    Parts.append(Functions("compare", Compare[: Compare.index("\n\n") + 1], Compare))
    Path(sys.argv[1]).write_text("namespace kit.help\n\n" + "\n".join(Parts), encoding="utf-8")


if __name__ == "__main__":
    MainEntry()
