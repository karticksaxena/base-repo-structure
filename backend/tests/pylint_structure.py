"""Pylint plugin: the NestJS-style layout and the ways around the checks.

Import rules between folders are tach's job and loops between features import-linter's. This covers
what they can't see: missing or extra files, a feature's edited layer rules, a feature left out of
main.py or app_module.py, missing tests, and comments or calls that switch a check off.
Checker.close() runs after the last file, so a layout problem shows up on every pylint run.
"""

import ast
import hashlib
import re
import tokenize
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import override

from astroid import nodes  # pyright: ignore[reportMissingTypeStubs] -- astroid ships no stubs
from pylint.checkers import BaseTokenChecker
from pylint.lint import PyLinter
from pylint.typing import MessageDefinitionTuple

BACKEND_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = BACKEND_DIR / "src"
APP_DIR = SRC_DIR / "app"
FEATURES_DIR = APP_DIR / "features"
TESTS_DIR = BACKEND_DIR / "tests" / "features"
# Fingerprint of the layer rules every feature carries. Changing the rules means editing
# features/items/tach.domain.toml, copying it to every feature and putting its new hash here.
LAYER_RULES_SHA256 = "8b419fcfe020d849c0814291e665af42fb2ae02059a66e3474bf4801fbfca22b"
REQUIRED_FILES = ("__init__.py", "dependencies.py", "tach.domain.toml")
REQUIRED_PACKAGES = ("routers", "services", "repositories", "schemas", "constants", "utils")
APP_ENTRIES = ("__init__.py", "main.py", "app_module.py", "core", "common", "features")
IGNORED = ("__pycache__",)
BYPASS_COMMENTS = re.compile(
    r"tach-ignore|(?<![\w])(?:ruff|flake8)\s*:\s*noqa"
    + r"|noqa\s*:[^#\n]*\b(?:TID\d*|MFL\d*|F401|ANN401|S102|S307)\b"
    + r"|reportImportCycles|pylint:\s*(?:disable|skip-file)|ty:\s*ignore",
    re.IGNORECASE,
)
DYNAMIC_IMPORTS = frozenset({"__import__", "import_module", "exec", "eval"})
BARE_ONLY_DYNAMIC = frozenset({"exec", "eval"})
BUILTINS_NAMES = frozenset({"builtins"})
IMPORTLIB_NAMES = frozenset({"importlib"})


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(), filename=str(path))


def _iter_unconditional_stmts(
    stmts: list[ast.stmt], target_fn: str | None = None
) -> list[ast.stmt]:
    """Only module top-level and the designated factory function body (not dead helpers)."""
    out: list[ast.stmt] = []
    for stmt in stmts:
        if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef):
            if target_fn is not None and stmt.name == target_fn:
                out.extend(_iter_unconditional_stmts(stmt.body))
        elif not isinstance(
            stmt, ast.If | ast.Try | ast.For | ast.AsyncFor | ast.While | ast.Match
        ):
            out.append(stmt)
    return out


def _fastapi_vars(tree: ast.Module) -> set[str]:
    found: set[str] = set()
    for stmt in _iter_unconditional_stmts(tree.body, target_fn="create_app"):
        if (
            isinstance(stmt, ast.Assign)
            and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Name)
            and stmt.value.func.id == "FastAPI"
        ):
            found.update(t.id for t in stmt.targets if isinstance(t, ast.Name))
    return found


def _router_aliases(tree: ast.Module, module: str) -> set[str]:
    target_mod = f"{module}.routers"
    aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == target_mod:
            aliases.update(a.asname or a.name for a in node.names if a.name != "__doc__")
        elif isinstance(node, ast.ImportFrom) and node.module == module:
            aliases.update(a.asname or a.name for a in node.names if a.name == "routers")
        elif isinstance(node, ast.Import):
            aliases.update(a.asname or a.name for a in node.names if a.name == target_mod)
    return aliases


def _is_include_router_for(node: ast.AST, app_names: set[str], aliases: set[str]) -> bool:
    if not (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "include_router"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id in app_names
    ):
        return False
    pos_arg = node.args[0] if node.args else None
    kw_arg = next((kw.value for kw in node.keywords if kw.arg == "router"), None)
    arg = pos_arg or kw_arg
    if isinstance(arg, ast.Name) and arg.id in aliases:
        return True
    return (
        isinstance(arg, ast.Attribute)
        and isinstance(arg.value, ast.Name)
        and arg.value.id in aliases
    )


def _router_registered(main_path: Path, module: str) -> bool:
    tree = _parse(main_path)
    aliases = _router_aliases(tree, module)
    if not aliases:
        return False
    app_names = _fastapi_vars(tree) or {"app"}
    return any(
        _is_include_router_for(node, app_names, aliases)
        for stmt in _iter_unconditional_stmts(tree.body, target_fn="create_app")
        for node in ast.walk(stmt)
    )


def _provider_instances(tree: ast.Module, aliases: set[str]) -> set[str]:
    instances: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id in aliases
        ):
            instances.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return instances


def _is_provider_arg(arg: ast.expr, aliases: set[str], instances: set[str]) -> bool:
    if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name):
        return arg.func.id in aliases
    return isinstance(arg, ast.Name) and arg.id in instances


def _provider_registered(app_module_path: Path, module: str) -> bool:
    tree = _parse(app_module_path)
    target_mod = f"{module}.dependencies"
    aliases = {
        a.asname or a.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == target_mod
        for a in node.names
        if a.name.endswith("Provider")
    }
    if not aliases:
        return False
    instances = _provider_instances(tree, aliases)
    return any(
        _is_provider_arg(arg, aliases, instances)
        for stmt in _iter_unconditional_stmts(tree.body, target_fn="create_container")
        for node in ast.walk(stmt)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "make_async_container"
        for arg in node.args
    )


def entries(folder: Path) -> set[str]:
    return {p.name for p in folder.iterdir() if p.name not in IGNORED}


def feature_problems(feature: Path) -> Iterator[str]:
    where = f"src/app/features/{feature.name}/"
    missing = [name for name in REQUIRED_FILES if not (feature / name).is_file()]
    missing += [
        f"{name}/" for name in REQUIRED_PACKAGES if not (feature / name / "__init__.py").is_file()
    ]
    if missing:
        yield f"{where} is missing: {', '.join(missing)}"
    extra = sorted(entries(feature) - {*REQUIRED_FILES, *REQUIRED_PACKAGES})
    if extra:
        yield f"{where} has entries outside the layout: {', '.join(extra)}"
    rules = feature / "tach.domain.toml"
    if rules.is_file() and hashlib.sha256(rules.read_bytes()).hexdigest() != LAYER_RULES_SHA256:
        yield f"{where}tach.domain.toml differs from the layer rules pinned in pylint_structure.py"
    test_dir = TESTS_DIR / feature.name
    has_tests = any(test_dir.glob("test_*.py")) or any(test_dir.glob("*_test.py"))
    if not has_tests:
        yield f"tests/features/{feature.name}/ has no test_*.py or *_test.py files"
    module = f"src.app.features.{feature.name}"
    if not _router_registered(APP_DIR / "main.py", module):
        yield f"{module} router is not registered in main.py"
    if not _provider_registered(APP_DIR / "app_module.py", module):
        yield f"{module} provider is not registered in app_module.py"


def app_problems() -> Iterator[str]:
    extra = sorted(entries(SRC_DIR) - {"__init__.py", "app"})
    extra += sorted(f"app/{name}" for name in entries(APP_DIR) - set(APP_ENTRIES))
    extra += sorted(
        f"app/features/{name}"
        for name in entries(FEATURES_DIR) - {"__init__.py"}
        if not (FEATURES_DIR / name).is_dir()
    )
    if extra:
        yield f"src/ has entries outside the layout: {', '.join(extra)}"
    config: dict[str, list[dict[str, str]]] = tomllib.loads((BACKEND_DIR / "tach.toml").read_text())
    modules = {module["path"] for module in config["modules"]}
    core_names = entries(APP_DIR / "core") - {"__init__.py"}
    missing = sorted(n for n in core_names if f"src.app.core.{Path(n).stem}" not in modules)
    if missing:
        yield f"src/app/core/ entries without a module in tach.toml: {', '.join(missing)}"


def layout_problems() -> Iterator[str]:
    yield from app_problems()
    for feature in sorted(
        p for p in FEATURES_DIR.iterdir() if p.is_dir() and p.name not in IGNORED
    ):
        yield from feature_problems(feature)


class StructureChecker(BaseTokenChecker):
    name: str = "structure"
    msgs: dict[str, MessageDefinitionTuple] = {  # noqa: RUF012 -- BaseChecker declares it this way
        "E9030": ("%s", "structure-layout", "Every feature has the same files, nothing else."),
        "E9031": ("%s gets around a structure check", "structure-bypass", "Fix the code instead."),
    }

    @override
    def process_tokens(self, tokens: list[tokenize.TokenInfo]) -> None:
        for token in tokens:
            if token.type == tokenize.COMMENT and BYPASS_COMMENTS.search(token.string):
                self.add_message("structure-bypass", line=token.start[0], args=(token.string,))

    def visit_importfrom(self, node: nodes.ImportFrom) -> None:
        """Block re-exporting repositories/constants/utils/routers from services/ or schemas/."""
        module = node.root().name
        match = re.fullmatch(r"src\.app\.features\.[^.]+\.(services|schemas)(?:\..+)?", module)
        if not match:
            return
        layer = match.group(1)
        imported = node.modname or ""
        parts = set(imported.split("."))
        is_relative = (node.level or 0) > 0
        if layer == "schemas":
            forbidden = {"repositories", "constants", "utils", "routers"}
            if parts & forbidden or (is_relative and imported.startswith(tuple(forbidden))):
                self.add_message(
                    "structure-bypass", line=node.lineno, args=(f"re-export from {imported}",)
                )
        for orig, alias in node.names:
            exposed = alias or orig
            if exposed.endswith("Service") and orig != exposed and "services" not in parts:
                self.add_message(
                    "structure-bypass",
                    line=node.lineno,
                    args=(f"re-export {orig} as {exposed}",),
                )

    def visit_assign(self, node: nodes.Assign) -> None:
        """Block `ItemRepoService = ItemRepository` inside feature services/."""
        module = node.root().name
        if not re.fullmatch(r"src\.app\.features\.[^.]+\.services(?:\..+)?", module):
            return
        for target in node.targets:
            if (
                isinstance(target, nodes.AssignName)
                and target.name.endswith("Service")
                and not isinstance(node.value, nodes.Call)
            ):
                rhs = (
                    node.value.name
                    if isinstance(node.value, nodes.Name)
                    else node.value.as_string()
                )
                if not rhs.endswith("Service"):
                    self.add_message(
                        "structure-bypass",
                        line=node.lineno,
                        args=(f"alias {target.name} = {rhs}",),
                    )

    def visit_call(self, node: nodes.Call) -> None:
        func = node.func
        name = func.name if isinstance(func, nodes.Name) else None
        if isinstance(func, nodes.Attribute):
            attr = func.attrname
            recv = func.expr.name if isinstance(func.expr, nodes.Name) else None
            if attr in BARE_ONLY_DYNAMIC and _is_module_name(func.expr, BUILTINS_NAMES):
                self.add_message("structure-bypass", line=node.lineno, args=(f"builtins.{attr}()",))
            elif attr == "import_module" and _is_module_name(func.expr, IMPORTLIB_NAMES):
                self.add_message("structure-bypass", line=node.lineno, args=(f"{recv}.{attr}()",))
            elif attr == "__import__":
                self.add_message("structure-bypass", line=node.lineno, args=(f"{attr}()",))
            return
        if name in DYNAMIC_IMPORTS:
            self.add_message("structure-bypass", line=node.lineno, args=(f"{name}()",))
            return
        if isinstance(func, nodes.Name):
            _, found = func.lookup(func.name)
            for target in found:
                if isinstance(target, nodes.AssignName) and isinstance(target.parent, nodes.Assign):
                    val = target.parent.value
                    if isinstance(val, nodes.Name) and val.name in DYNAMIC_IMPORTS:
                        self.add_message(
                            "structure-bypass", line=node.lineno, args=(f"{val.name}()",)
                        )

    @override
    def close(self) -> None:
        for problem in layout_problems():
            self.add_message("structure-layout", line=1, args=(problem,))


def _is_module_name(expr: nodes.NodeNG, targets: frozenset[str]) -> bool:
    if isinstance(expr, nodes.Name):
        if expr.name in targets:
            return True
        _, found = expr.lookup(expr.name)
        return any(
            isinstance(t, nodes.Import) and any(n in targets for n, _ in t.names) for t in found
        )
    return False


def register(linter: PyLinter) -> None:
    linter.register_checker(StructureChecker(linter))
