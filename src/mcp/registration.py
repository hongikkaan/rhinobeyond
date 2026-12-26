"""Discover executable registrations from source alone, including before contract generation."""
from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path


PACKAGE = Path(__file__).resolve().parent
FEATURE_MODULES = (
    "rhinobeyond.asset.tools",
    "rhinobeyond.inspect.tools",
    "rhinobeyond.capture.tools",
    "rhinobeyond.diagram.catalogue",
    "rhinobeyond.drawing.recipes",
    "rhinobeyond.drawing.tools",
    "rhinobeyond.analysis.egress.tools",
    "rhinobeyond.grasshopper.lookup",
    "rhinobeyond.grasshopper.execution",
    "rhinobeyond.context.policy",
    "rhinobeyond.research.tools",
    "rhinobeyond.intersect.tools",
    "rhinobeyond.model.tools",
    "rhinobeyond.script.tools",
    "rhinobeyond.plan.tools",
    "rhinobeyond.scene.tools",
    "rhinobeyond.analysis.reports",
    "rhinobeyond.analysis.tools",
    "rhinobeyond.judge.tools",
)


DOCUMENT_SOURCES = ("context/project.py", "plan/workspace.py", "script/project.py")


@dataclass(frozen=True)
class ToolDeclaration:
    name: str
    node: ast.FunctionDef

    @property
    def operation(self) -> str:
        return self.node.name

    @property
    def annotations(self):
        decorator = _public_tool_decorator(self.node)
        return next((ast.literal_eval(option.value) for option in decorator.keywords
                     if option.arg == "annotations"), None)


def declaration_sources(package_root: Path = PACKAGE, *,
                        document_entry: Path | None = None) -> tuple[Path, ...]:
    """Return the source paths for the selected executable registration scopes."""
    features = tuple(package_root.joinpath(*module.split(".")[1:]).with_suffix(".py")
                     for module in FEATURE_MODULES)
    if document_entry is None:
        return features
    return (*features, *(package_root / path for path in DOCUMENT_SOURCES), document_entry)


def _tool_decorator(node: ast.expr) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "public_tool"


def _public_tool_decorator(node: ast.FunctionDef) -> ast.Call:
    decorators = [decorator for decorator in node.decorator_list if _tool_decorator(decorator)]
    if len(decorators) != 1:
        raise ValueError(f"{node.name} must have exactly one public_tool decorator.")
    return decorators[0]


def inspect_declarations(sources: tuple[Path, ...], *,
                         captured_bytes: dict[Path, bytes] | None = None) -> tuple[ToolDeclaration, ...]:
    """Read tools at module level or directly in their registration function."""
    declarations = []
    names = set()
    for path in sources:
        source = path.read_bytes() if captured_bytes is None else captured_bytes[path]
        body = ast.parse(source, filename=str(path)).body
        candidates = list(body)
        for node in body:
            if (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name in {"register", "configure_project_context"}):
                candidates.extend(node.body)
        for node in candidates:
            if (not isinstance(node, ast.FunctionDef)
                    or not any(_tool_decorator(decorator) for decorator in node.decorator_list)):
                continue
            decorator = _public_tool_decorator(node)
            name = ast.literal_eval(decorator.args[1])
            if not isinstance(name, str) or "__" in name or len(name) > 45:
                raise ValueError(f"Invalid public tool name (no '__' and <=45 chars required): {name}")
            if name in names:
                raise ValueError(f"Duplicate public tool name: {name}")
            names.add(name)
            declarations.append(ToolDeclaration(name, node))
    return tuple(declarations)
