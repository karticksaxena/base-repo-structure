"""Pylint plugin: the backend rules that need the code's shape, not just its imports.

Only a feature's dependencies.py builds services and repositories: dishka creates them from each
feature's Provider (Nest module providers) and hands them to whoever asks in `__init__`. A
`*Service(...)` or `*Repository(...)` call anywhere else in src/ skips the container: its scope is
ignored and tests can't swap in a fake. So does FastAPI's `Depends(SomeService)`, which builds the
class itself. Tests may build them directly. The rest are rules 3, 5, 6, 7 of backend/CLAUDE.md.
Loaded from pyproject.toml ([tool.pylint.main]).
"""

import re
from collections.abc import Sequence

from astroid import nodes  # pyright: ignore[reportMissingTypeStubs] -- astroid ships no stubs
from pylint.checkers import BaseChecker
from pylint.checkers.utils import safe_infer
from pylint.lint import PyLinter
from pylint.typing import MessageDefinitionTuple

PROVIDED = ("Service", "Repository")
ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "api_route"}
LOG_METHODS = {"trace", "debug", "info", "success", "warning", "error", "critical", "exception"}
LOGIC = (
    nodes.If, nodes.IfExp, nodes.For, nodes.While, nodes.Match, nodes.Try, nodes.Raise,
    nodes.BinOp, nodes.BoolOp, nodes.Compare, nodes.ListComp, nodes.SetComp, nodes.DictComp,
    nodes.GeneratorExp,
)  # fmt: skip
MAX_ROUTE_STATEMENTS = 3  # parse, call a service, return
CLASS_VALUE_OK = frozenset({"isinstance", "issubclass", "cast", "Depends", "Security"})
DYNAMIC_BUILDERS = {"type", "getattr"}
FEATURE_DEPENDENCIES = re.compile(r"^src\.app\.features\.[^.]+\.dependencies$")
PERCENT_PLACEHOLDER = re.compile(r"%(?:\d+(?:\.\d+)?|\.\d+)?[sdrifxXgGeE](?![A-Za-z])")
SERVICE_TYPE = re.compile(r"\w*Service\b")


def name_of(expr: nodes.NodeNG) -> str | None:
    if isinstance(expr, nodes.Name):
        return expr.name
    if isinstance(expr, nodes.Attribute):
        return expr.attrname
    return None


def real_name(expr: nodes.NodeNG) -> str | None:
    """Follows aliases: after `Repo = ItemRepository`, `Repo` is still ItemRepository."""
    inferred = safe_infer(expr)
    if isinstance(inferred, nodes.ClassDef | nodes.FunctionDef):
        return inferred.name
    return name_of(expr)


def _is_provided_classdef(inferred: nodes.ClassDef) -> str | None:
    if inferred.name.endswith(PROVIDED):
        return inferred.name
    for ancestor in inferred.ancestors():
        if ancestor.name.endswith(PROVIDED):
            return inferred.name
    return None


def provided_class(expr: nodes.NodeNG) -> str | None:
    """The service or repository class this expression points to, aliases/subclasses followed."""
    if not isinstance(expr, nodes.Name | nodes.Attribute):
        return None
    inferred = safe_infer(expr)
    if isinstance(inferred, nodes.ClassDef):
        return _is_provided_classdef(inferred)
    return None


def _collect_nodes(items: Sequence[object]) -> list[nodes.NodeNG]:
    found: list[nodes.NodeNG] = []
    for item in items:
        if isinstance(item, nodes.NodeNG):
            found.extend(_iter_contained_values(item))
    return found


def _iter_contained_values(expr: nodes.NodeNG) -> list[nodes.NodeNG]:
    if isinstance(expr, nodes.List | nodes.Tuple | nodes.Set):
        return _collect_nodes(list(expr.elts))
    if isinstance(expr, nodes.Dict):
        pairs = [item for pair in expr.items for item in pair]
        return _collect_nodes(pairs)
    if isinstance(expr, nodes.IfExp):
        return _collect_nodes([expr.body, expr.orelse])
    if isinstance(expr, nodes.Lambda | nodes.Starred):
        return _collect_nodes([expr.body if isinstance(expr, nodes.Lambda) else expr.value])
    if isinstance(expr, nodes.ListComp | nodes.SetComp | nodes.GeneratorExp):
        return _collect_nodes([expr.elt])
    if isinstance(expr, nodes.DictComp):
        return _collect_nodes([expr.key, expr.value])
    return [expr]


def service_parameters(node: nodes.FunctionDef) -> set[str]:
    """Parameters annotated with `FromDishka[<*Service>]` (not spoofed aliases)."""
    args = node.args
    posonly = list(args.posonlyargs or [])
    pos = list(args.args or [])
    pos_anns = list(args.posonlyargs_annotations or []) + list(args.annotations or [])
    names = [*posonly, *pos, *args.kwonlyargs]
    annotations = [*pos_anns, *args.kwonlyargs_annotations]
    matched: set[str] = set()
    for arg, annotation in zip(names, annotations, strict=False):
        if annotation is None:
            continue
        if _is_dishka_service_annotation(annotation):
            matched.add(arg.name)
    return matched


def _is_dishka_service_annotation(annotation: nodes.NodeNG) -> bool:
    expr = annotation
    if isinstance(expr, nodes.Name):
        _, found = expr.lookup(expr.name)
        for target in found:
            if isinstance(target, nodes.AssignName) and isinstance(target.parent, nodes.Assign):
                expr = target.parent.value
                break
    if isinstance(expr, nodes.Subscript) and name_of(expr.value) == "FromDishka":
        cls = provided_class(expr.slice)
        return cls is not None and cls.endswith("Service")
    return False


def depends_target(call: nodes.Call) -> nodes.NodeNG | None:
    """The class or function handed to `Depends(...)`, positional or `dependency=`."""
    if call.args:
        return call.args[0]
    return next((kw.value for kw in call.keywords or () if kw.arg == "dependency"), None)


def has_description(call: nodes.Call) -> bool:
    for kw in call.keywords or ():
        if kw.arg != "description":
            continue
        target = kw.value if isinstance(kw.value, nodes.Const) else safe_infer(kw.value)
        if isinstance(target, nodes.Const):
            val: object = target.value  # pyright: ignore[reportAny] -- astroid types it as Any
            return isinstance(val, str) and bool(val.strip())
        if isinstance(kw.value, nodes.BinOp) and kw.value.op == "+":
            left = safe_infer(kw.value.left)
            right = safe_infer(kw.value.right)
            if isinstance(left, nodes.Const) and isinstance(right, nodes.Const):
                combined = f"{left.value}{right.value}"  # pyright: ignore[reportAny]
                return bool(combined.strip())
        return False
    return False


def _is_logger_receiver(expr: nodes.NodeNG) -> bool:
    if name_of(expr) == "logger":
        return True
    if isinstance(expr, nodes.Call) and isinstance(expr.func, nodes.Attribute):
        return expr.func.attrname in {"bind", "opt"} and _is_logger_receiver(expr.func.expr)
    if isinstance(expr, nodes.Name):
        _, found = expr.lookup(expr.name)
        for target in found:
            if isinstance(target, nodes.ImportFrom) and target.modname == "src.app.core.logger":
                return target.real_name(expr.name) == "logger"
    return False


def is_percent_log(call: nodes.Call) -> bool:
    """`logger.info("x %s", v)`: loguru only formats `{}`, so this writes a literal `%s`."""
    func = call.func
    if not (isinstance(func, nodes.Attribute) and _is_logger_receiver(func.expr)):
        return False
    msg_index = 1 if func.attrname == "log" else 0
    if func.attrname not in LOG_METHODS and func.attrname != "log":
        return False
    msg_node: nodes.NodeNG | None = (
        call.args[msg_index]
        if len(call.args) > msg_index
        else next((kw.value for kw in call.keywords or () if kw.arg == "message"), None)
    )
    has_extra = len(call.args) > msg_index + 1 or any(
        kw.arg != "message" for kw in call.keywords or ()
    )
    if not has_extra or not isinstance(msg_node, nodes.Const):
        return False
    text: object = msg_node.value  # pyright: ignore[reportAny] -- astroid types it as Any
    return isinstance(text, str) and bool(PERCENT_PLACEHOLDER.search(text))


def _expand_alias_str(expr: nodes.NodeNG, depth: int = 4) -> str:
    if depth == 0:
        return expr.as_string()
    if isinstance(expr, nodes.Name):
        _, found = expr.lookup(expr.name)
        for target in found:
            if isinstance(target, nodes.AssignName) and isinstance(target.parent, nodes.Assign):
                return _expand_alias_str(target.parent.value, depth - 1)
    if isinstance(expr, nodes.Subscript):
        head = _expand_alias_str(expr.value, depth - 1)
        tail = _expand_alias_str(expr.slice, depth - 1)
        return f"{head}[{tail}]"
    return expr.as_string()


def _same_type_expr(model: nodes.NodeNG, returns: nodes.NodeNG | None) -> bool:
    if returns is None:
        return False
    if model.as_string() == returns.as_string():
        return True
    if _expand_alias_str(model) == _expand_alias_str(returns):
        return True
    if isinstance(model, nodes.Subscript) or isinstance(returns, nodes.Subscript):
        return False
    model_name = real_name(model)
    return model_name is not None and model_name == real_name(returns)


def return_annotation(node: nodes.FunctionDef) -> nodes.NodeNG | None:
    return node.returns  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType] -- astroid has no stubs


def route_decorators(node: nodes.FunctionDef) -> list[nodes.Call]:
    found = node.decorators.nodes if node.decorators else []
    return [
        d
        for d in found
        if isinstance(d, nodes.Call)
        and isinstance(d.func, nodes.Attribute)
        and d.func.attrname in ROUTE_METHODS
    ]


class ConstructionChecker(BaseChecker):
    name: str = "construction"
    msgs: dict[str, MessageDefinitionTuple] = {  # noqa: RUF012 -- BaseChecker declares it this way
        "E9001": (
            "%s() built outside dependencies.py; take it as an __init__ parameter",
            "construction-outside-provider",
            "Services and repositories are built only by the feature's dishka Provider.",
        ),
        "E9002": (
            "Depends(%s) builds it outside dishka; take FromDishka[%s] instead",
            "construction-through-depends",
            "FastAPI's Depends() must not build services or repositories — dishka does.",
        ),
        "E9003": (
            "Depends(%s): objects come from dishka (FromDishka); bare Depends() groups parameters",
            "depends-with-target",
            "FastAPI's Depends is only for grouping request parameters.",
        ),
        "E9004": (
            "Field() has no description=",
            "field-without-description",
            "Every Field() documents itself for OpenAPI.",
        ),
        "E9005": (
            "response_model= repeats the return type; remove it",
            "redundant-response-model",
            "response_model is only for returning a different type than the public schema.",
        ),
        "E9006": (
            "logic in a route (branch, loop, arithmetic, over 3 statements); use services/",
            "logic-in-route",
            "Routes parse the request, call a service and return its result.",
        ),
        "E9007": (
            "loguru only formats {}; this logs a literal %% placeholder",
            "percent-log-args",
            "Use logger.info('x {}', value).",
        ),
        "E9008": (
            "%s passed around as a value; dishka builds it, ask for an instance in __init__",
            "provided-class-as-value",
            "A class handed to a call can be built anywhere, skipping dishka.",
        ),
        "E9009": (
            "route %s; one service call, nothing else (functions, a second service)",
            "route-calls-beyond-service",
            "Routes call a single service method and return its result.",
        ),
    }

    def visit_call(self, node: nodes.Call) -> None:
        module = node.root().name
        if not module.startswith("src."):
            return
        name = real_name(node.func)
        if name == "Field" and not has_description(node):
            self.add_message("field-without-description", node=node)
        if is_percent_log(node):
            self.add_message("percent-log-args", node=node)
        if FEATURE_DEPENDENCIES.match(module):
            return
        self._check_class_values(node, name)
        if name in {"Depends", "Security"}:
            self._check_depends(node)
            return
        dynamic = _dynamic_builder_label(node.func)
        if dynamic is not None:
            self.add_message("construction-outside-provider", node=node, args=(dynamic,))
        elif provided_class(node.func) or (name and name.endswith(PROVIDED)):
            label = provided_class(node.func) or name or ""
            self.add_message("construction-outside-provider", node=node, args=(label,))
        elif isinstance(node.func, nodes.Attribute) and provided_class(node.func.expr):
            label = provided_class(node.func.expr) or ""
            self.add_message("construction-outside-provider", node=node, args=(label,))

    def _check_class_values(self, node: nodes.Call, name: str | None) -> None:
        if name in CLASS_VALUE_OK:
            return
        values = [*node.args, *(kw.value for kw in node.keywords or ())]
        for value in values:
            for item in _iter_contained_values(value):
                held = provided_class(item)
                if held:
                    self.add_message("provided-class-as-value", node=node, args=(held,))

    def _check_depends(self, node: nodes.Call) -> None:
        target = depends_target(node)
        if target is None:
            parent = node.parent
            if isinstance(parent, nodes.Tuple) and parent.elts:
                first = parent.elts[0]
                if isinstance(first, nodes.NodeNG):
                    held = provided_class(first)
                    if held:
                        self.add_message(
                            "construction-through-depends", node=node, args=(held, held)
                        )
            return
        provided = provided_class(target) or real_name(target)
        if provided and (provided_class(target) or provided.endswith(PROVIDED)):
            self.add_message("construction-through-depends", node=node, args=(provided,) * 2)
        else:
            self.add_message("depends-with-target", node=node, args=(provided or "...",))

    def visit_assign(self, node: nodes.Assign) -> None:
        module = node.root().name
        if not module.startswith("src.") or FEATURE_DEPENDENCIES.match(module):
            return
        for item in _iter_contained_values(node.value):
            held = provided_class(item)
            if held and item is not node.value:
                self.add_message("provided-class-as-value", node=node, args=(held,))
        if isinstance(node.value, nodes.Attribute) and node.value.attrname == "__class__":
            self.add_message("construction-outside-provider", node=node, args=("x.__class__",))
        if (
            isinstance(node.value, nodes.Subscript)
            and isinstance(node.value.value, nodes.Call)
            and name_of(node.value.value.func) in {"globals", "locals", "vars"}
            and isinstance(node.value.slice, nodes.Const)
            and str(node.value.slice.value).endswith(PROVIDED)  # pyright: ignore[reportAny]
        ):
            self.add_message(
                "provided-class-as-value",
                node=node,
                args=(str(node.value.slice.value),),  # pyright: ignore[reportAny]
            )

    def _check_defaults(self, node: nodes.FunctionDef) -> None:
        for default in [*(node.args.defaults or ()), *(node.args.kw_defaults or ())]:
            if isinstance(default, nodes.NodeNG):
                for item in _iter_contained_values(default):
                    held = provided_class(item)
                    if held:
                        self.add_message("provided-class-as-value", node=node, args=(held,))

    def visit_functiondef(self, node: nodes.FunctionDef) -> None:
        module = node.root().name
        if not module.startswith("src."):
            return
        if not FEATURE_DEPENDENCIES.match(module):
            self._check_defaults(node)
        decorators = route_decorators(node)
        if not decorators:
            return
        annotation = return_annotation(node)
        returns = annotation.as_string() if annotation is not None else None
        for call in decorators:
            model = next((k.value for k in call.keywords or () if k.arg == "response_model"), None)
            if model is not None and returns is not None and _same_type_expr(model, annotation):
                self.add_message("redundant-response-model", node=node)
        body_has_logic = any(next(s.nodes_of_class(LOGIC), None) is not None for s in node.body)
        if body_has_logic or len(node.body) > MAX_ROUTE_STATEMENTS:
            self.add_message("logic-in-route", node=node)
        self._check_route_calls(node)

    def _check_route_calls(self, node: nodes.FunctionDef) -> None:
        services = service_parameters(node)
        service_calls = 0
        for statement in node.body:
            for call in statement.nodes_of_class(nodes.Call):
                func = call.func
                if isinstance(func, nodes.Attribute) and name_of(func.expr) in services:
                    service_calls += 1
                    continue
                inferred = safe_infer(func)
                if isinstance(inferred, nodes.ClassDef) and _is_response_class(inferred):
                    continue
                self.add_message(
                    "route-calls-beyond-service",
                    node=call,
                    args=(f"calls {name_of(func) or 'expr'}()",),
                )
        if service_calls > 1:
            self.add_message(
                "route-calls-beyond-service",
                node=node,
                args=(f"makes {service_calls} service calls",),
            )

    def visit_asyncfunctiondef(self, node: nodes.AsyncFunctionDef) -> None:
        self.visit_functiondef(node)


def _dynamic_builder_label(func: nodes.NodeNG) -> str | None:
    if isinstance(func, nodes.Call) and real_name(func.func) in DYNAMIC_BUILDERS:
        return "type(x)/getattr"
    if isinstance(func, nodes.Attribute) and func.attrname == "__class__":
        return "x.__class__"
    if (
        isinstance(func, nodes.Subscript)
        and isinstance(func.value, nodes.Call)
        and name_of(func.value.func) in {"globals", "locals", "vars"}
    ):
        return f"{name_of(func.value.func)}()[...]"
    return None


def _is_response_class(cls: nodes.ClassDef) -> bool:
    return cls.name == "Response" or any(a.name == "Response" for a in cls.ancestors())


def register(linter: PyLinter) -> None:
    linter.register_checker(ConstructionChecker(linter))
