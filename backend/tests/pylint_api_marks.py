"""AST helpers for pytest mark checks used by pylint_api.py."""

from astroid import nodes  # pyright: ignore[reportMissingTypeStubs] -- no stubs
from pylint_construction import name_of


def is_mark_expr(expr: nodes.NodeNG) -> bool:
    return (
        isinstance(expr, nodes.Attribute)
        and expr.attrname in {"unit", "integration"}
        and name_of(expr.expr) == "mark"
    )


def has_mark(node: nodes.FunctionDef | nodes.ClassDef) -> bool:
    for deco in node.decorators.nodes if node.decorators else []:
        target = deco.func if isinstance(deco, nodes.Call) else deco
        if is_mark_expr(target):
            return True
    return False


def parent_has_mark(node: nodes.FunctionDef) -> bool:
    parent = node.parent
    while parent is not None:
        if isinstance(parent, nodes.ClassDef) and has_mark(parent):
            return True
        parent = parent.parent
    return False


def expr_has_mark(expr: nodes.NodeNG | None) -> bool:
    if expr is None:
        return False
    if is_mark_expr(expr):
        return True
    if isinstance(expr, nodes.Call):
        return is_mark_expr(expr.func)
    if isinstance(expr, nodes.List | nodes.Tuple):
        return any(expr_has_mark(e) for e in expr.elts if isinstance(e, nodes.NodeNG))
    return False


def module_has_pytestmark(module: nodes.Module) -> bool:
    for statement in module.body:
        if isinstance(statement, nodes.Assign):
            is_pm = any(
                isinstance(t, nodes.AssignName) and t.name == "pytestmark"
                for t in statement.targets
            )
            if is_pm and expr_has_mark(statement.value):
                return True
        elif (
            isinstance(statement, nodes.AnnAssign)
            and isinstance(statement.target, nodes.AssignName)
            and statement.target.name == "pytestmark"
            and expr_has_mark(statement.value)
        ):
            return True
    return False
