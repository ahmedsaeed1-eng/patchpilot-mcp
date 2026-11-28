"""Explicit signature contract checks; no project discovery or execution."""

import ast
import inspect
import re
from .analysis import InputError, bounded
from .js_review import parse_tree

KINDS = {
    "positional_only": inspect.Parameter.POSITIONAL_ONLY,
    "positional_or_keyword": inspect.Parameter.POSITIONAL_OR_KEYWORD,
    "keyword_only": inspect.Parameter.KEYWORD_ONLY,
    "var_positional": inspect.Parameter.VAR_POSITIONAL,
    "var_keyword": inspect.Parameter.VAR_KEYWORD,
}


def _parameter(p):
    if not isinstance(p, dict) or set(p) - {"name", "kind", "required"}:
        raise InputError("Invalid signature parameter")
    n, kind, required = (
        p.get("name"),
        p.get("kind", "positional_or_keyword"),
        p.get("required", True),
    )
    _validate_parameter(n, kind, required)
    try:
        default = (
            inspect.Parameter.empty
            if required or kind in {"var_positional", "var_keyword"}
            else None
        )
        return inspect.Parameter(n, KINDS[kind], default=default)
    except (TypeError, ValueError) as exc:
        raise InputError("Invalid signature parameter shape") from exc


def _validate_parameter(n, kind, required):
    if (
        not isinstance(n, str)
        or not n.isidentifier()
        or len(n) > 100
        or not isinstance(kind, str)
        or kind not in KINDS
        or type(required) is not bool
    ):
        raise InputError("Invalid name, kind or required flag")


def _python_shape(signature):
    if set(signature) - {"name", "parameters"}:
        raise InputError("Unexpected Python signature field")
    params = signature.get("parameters")
    if not isinstance(params, list) or len(params) > 100:
        raise InputError("Signature parameters must be a bounded list")
    descriptors = [_parameter(p) for p in params]
    try:
        return inspect.Signature(descriptors)
    except (TypeError, ValueError) as exc:
        raise InputError("Invalid parameter ordering or duplicate names") from exc


def _python_call(call_source, name, signature, result):
    shape = _python_shape(signature)
    try:
        node = ast.parse(call_source.strip(), mode="eval").body
    except (SyntaxError, ValueError, RecursionError):
        return result(
            "unknown", "Call source is not a valid isolated Python expression."
        )
    if not _matching_python_name(node, name):
        return result("unknown", "Call is not a direct matching identifier.")
    if _expanded_python_args(node):
        return result("unknown", "Argument expansion requires runtime values.")
    return _bind_python(shape, node, result)


def _matching_python_name(node, name):
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == name
    )


def _expanded_python_args(node):
    return any(isinstance(n, ast.Starred) for n in node.args) or any(
        k.arg is None for k in node.keywords
    )


def _bind_python(shape, node, result):
    names = [k.arg for k in node.keywords]
    if len(set(names)) != len(names):
        return result("mismatch", "Duplicate keyword names in supplied call.")
    try:
        shape.bind(*([None] * len(node.args)), **dict.fromkeys(names))
    except TypeError as exc:
        return result(
            "mismatch", str(exc), positional_count=len(node.args), keywords=names
        )
    return result(
        "matches_supplied_signature",
        "Argument shape matches the supplied parameter contract.",
        positional_count=len(node.args),
        keywords=names,
    )


def _javascript_contract(signature, language):
    if language not in {"javascript", "jsx", "typescript", "tsx"}:
        raise InputError("Unsupported call language")
    if set(signature) - {"name", "min_positional", "max_positional"}:
        raise InputError("Unexpected JavaScript signature field")
    minimum, maximum = signature.get("min_positional"), signature.get("max_positional")
    if (
        type(minimum) is not int
        or not 0 <= minimum <= 100
        or not _valid_maximum(minimum, maximum)
    ):
        raise InputError("Invalid supplied positional contract")
    return minimum, maximum


def _valid_maximum(minimum, maximum):
    return maximum is None or (type(maximum) is int and minimum <= maximum <= 100)


def _direct_expression(root):
    statements = [n for n in root.named_children if n.type != "comment"]
    if len(statements) != 1 or statements[0].type != "expression_statement":
        return None
    expression = statements[0].named_children
    if len(expression) != 1 or expression[0].type != "call_expression":
        return None
    return expression[0]


def _matching_js_name(raw, call, name):
    fn = call.child_by_field_name("function")
    args = call.child_by_field_name("arguments")
    if (
        fn is None
        or fn.type != "identifier"
        or raw[fn.start_byte : fn.end_byte].decode() != name
        or args is None
    ):
        return None
    return args


def _js_arguments(call, args, result):
    if any(n.type == "optional_chain" for n in call.children):
        return None, result("unknown", "Optional call is dynamic.")
    values = [n for n in args.named_children if n.type != "comment"]
    if any(n.type == "spread_element" for n in values):
        return None, result("unknown", "Spread arguments require runtime values.")
    return len(values), None


def _js_call(call_source, name, signature, language, result):
    minimum, maximum = _javascript_contract(signature, language)
    parsed = parse_tree(call_source, language)
    if parsed is None:
        return result("unknown", "Static parser unavailable.")
    raw, root = parsed
    if root.has_error:
        return result("unknown", "Call source does not match the selected grammar.")
    call = _direct_expression(root)
    if call is None:
        return result("unknown", "Supply a single direct call expression.")
    args = _matching_js_name(raw, call, name)
    if args is None:
        return result("unknown", "Call is not a direct matching identifier.")
    count, error = _js_arguments(call, args, result)
    if error is not None:
        return error
    return _compare_count(count, minimum, maximum, result)


def _compare_count(count, minimum, maximum, result):
    if count < minimum or maximum is not None and count > maximum:
        return result(
            "mismatch",
            "Argument count differs from supplied contract (not a JavaScript runtime syntax error).",
            positional_count=count,
        )
    return result(
        "matches_supplied_signature",
        "Argument count matches the supplied contract.",
        positional_count=count,
    )


def _valid_name(name, language):
    if not isinstance(name, str) or len(name) > 100:
        return False
    if language == "python":
        return name.isidentifier()
    return re.fullmatch(r"[$A-Za-z_][$A-Za-z_0-9]*", name) is not None


def compare_call_signature(call_source, signature, language="python"):
    bounded(call_source, name="call")
    if len(call_source) > 4096 or not isinstance(signature, dict):
        raise InputError("Call/signature input exceeds supported limits")

    def result(status, reason, **detail):
        return dict(
            status=status,
            reason=reason,
            language=language,
            detail=detail,
            limitations=[
                "Compares only the caller-provided signature against a supplied direct call shape; no runtime, type inference, overload or import resolution."
            ],
        )

    name = signature.get("name")
    if not _valid_name(name, language):
        raise InputError("Signature requires a simple identifier name")
    if language == "python":
        return _python_call(call_source, name, signature, result)
    return _js_call(call_source, name, signature, language, result)
