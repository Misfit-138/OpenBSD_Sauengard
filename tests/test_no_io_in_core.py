"""AST static guard: sauengard/core/ must contain ZERO terminal, sleep, or pygame I/O."""

from __future__ import annotations

import ast
from pathlib import Path

FORBIDDEN_CALLS = {
    "print",
    "input",
    "sleep",
    "system",
    "Popen",
    "PlaySound",
    "pause",
}

FORBIDDEN_IMPORTS = {
    "pygame",
    "termios",
    "tty",
    "msvcrt",
    "winsound",
    "subprocess",
}


def test_core_has_zero_io_or_platform_locks() -> None:
    core_dir = Path(__file__).resolve().parents[1] / "sauengard" / "core"
    py_files = sorted(core_dir.glob("*.py"))
    assert py_files, "Expected core modules under sauengard/core/"

    violations: list[str] = []
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_mod = alias.name.split(".")[0]
                    if root_mod in FORBIDDEN_IMPORTS:
                        violations.append(f"{path.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                root_mod = node.module.split(".")[0]
                if root_mod in FORBIDDEN_IMPORTS:
                    violations.append(f"{path.name}:{node.lineno} imports from {node.module}")
            elif isinstance(node, ast.Call):
                name = None
                if isinstance(node.func, ast.Name):
                    name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    name = node.func.attr
                if name in FORBIDDEN_CALLS:
                    violations.append(f"{path.name}:{node.lineno} calls {name}()")
                elif name == "cls" and not node.args and not node.keywords:
                    violations.append(f"{path.name}:{node.lineno} calls terminal cls()")

    assert not violations, "Forbidden I/O or platform-locked calls in core:\n" + "\n".join(violations)
