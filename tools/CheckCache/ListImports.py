from __future__ import annotations

import ast as AstLib


# every named member is kept because it may itself be a module with its own source file
def ListImports(SourceText: str) -> list[str]:
    Found: set[str] = set()
    for AstNode in AstLib.walk(AstLib.parse(SourceText)):
        if isinstance(AstNode, AstLib.Import):
            Found.update(AliasInfo.name for AliasInfo in AstNode.names)
        elif isinstance(AstNode, AstLib.ImportFrom):
            Prefix = "." * AstNode.level + (AstNode.module or "")
            Joiner = "" if Prefix.endswith(".") else "."
            Found.add(Prefix)
            Found.update(
                f"{Prefix}{Joiner}{AliasInfo.name}" for AliasInfo in AstNode.names
            )
    return sorted(Found)
