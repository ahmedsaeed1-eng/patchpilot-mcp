"""Explicit signature contract checks; no project discovery or execution."""

import ast
import inspect
import re
from .analysis import InputError, bounded
from .js_review import parse_tree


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
    if (
        not isinstance(name, str)
        or (
            not name.isidentifier()
            if language == "python"
            else re.fullmatch(r"[$A-Za-z_][$A-Za-z_0-9]*", name) is None
        )
        or len(name) > 100
    ):
        raise InputError("Signature requires a simple identifier name")
    if language == "python":
        if set(signature) - {"name", "parameters"}:
            raise InputError("Unexpected Python signature field")
        params = signature.get("parameters")
        if not isinstance(params, list) or len(params) > 100:
            raise InputError("Signature parameters must be a bounded list")
        kinds = {
            "positional_only": inspect.Parameter.POSITIONAL_ONLY,
            "positional_or_keyword": inspect.Parameter.POSITIONAL_OR_KEYWORD,
            "keyword_only": inspect.Parameter.KEYWORD_ONLY,
            "var_positional": inspect.Parameter.VAR_POSITIONAL,
            "var_keyword": inspect.Parameter.VAR_KEYWORD,
        }
        descriptors = []
        for p in params:
            if not isinstance(p, dict) or set(p) - {"name", "kind", "required"}:
                raise InputError("Invalid signature parameter")
            n = p.get("name")
            kind = p.get("kind", "positional_or_keyword")
            required = p.get("required", True)
            if (
                not isinstance(n, str)
                or not n.isidentifier()
                or len(n) > 100
                or not isinstance(kind, str)
                or kind not in kinds
                or type(required) is not bool
            ):
                raise InputError("Invalid name, kind or required flag")
            try:
                descriptors.append(
                    inspect.Parameter(
                        n,
                        kinds[kind],
                        default=(
                            inspect.Parameter.empty
                            if required or kind in {"var_positional", "var_keyword"}
                            else None
                        ),
                    )
                )
            except (TypeError, ValueError) as exc:
                raise InputError("Invalid signature parameter shape") from exc
        try:
            shape = inspect.Signature(descriptors)
        except (TypeError, ValueError) as exc:
            raise InputError("Invalid parameter ordering or duplicate names") from exc
        try:
            node = ast.parse(call_source.strip(), mode="eval").body
        except (SyntaxError, ValueError, RecursionError):
            return result(
                "unknown", "Call source is not a valid isolated Python expression."
            )
        if (
            not isinstance(node, ast.Call)
            or not isinstance(node.func, ast.Name)
            or node.func.id != name
        ):
            return result("unknown", "Call is not a direct matching identifier.")
        if any(isinstance(n, ast.Starred) for n in node.args) or any(
            k.arg is None for k in node.keywords
        ):
            return result("unknown", "Argument expansion requires runtime values.")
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
    if language not in {"javascript", "jsx", "typescript", "tsx"}:
        raise InputError("Unsupported call language")
    if set(signature) - {"name", "min_positional", "max_positional"}:
        raise InputError("Unexpected JavaScript signature field")
    minimum = signature.get("min_positional")
    maximum = signature.get("max_positional")
    if (
        type(minimum) is not int
        or not 0 <= minimum <= 100
        or (
            maximum is not None
            and (type(maximum) is not int or not minimum <= maximum <= 100)
        )
    ):
        raise InputError("Invalid supplied positional contract")
    parsed = parse_tree(call_source, language)
    if parsed is None:
        return result("unknown", "Static parser unavailable.")
    raw, root = parsed
    if root.has_error:
        return result("unknown", "Call source does not match the selected grammar.")
    statements = [n for n in root.named_children if n.type != "comment"]
    if len(statements) != 1 or statements[0].type != "expression_statement":
        return result("unknown", "Supply a single direct call expression.")
    expression = statements[0].named_children
    if len(expression) != 1 or expression[0].type != "call_expression":
        return result("unknown", "Supply a single direct call expression.")
    call = expression[0]
    fn = call.child_by_field_name("function")
    args = call.child_by_field_name("arguments")
    if (
        fn is None
        or fn.type != "identifier"
        or raw[fn.start_byte : fn.end_byte].decode() != name
        or args is None
    ):
        return result("unknown", "Call is not a direct matching identifier.")
    if any(n.type == "optional_chain" for n in call.children):
        return result("unknown", "Optional call is dynamic.")
    values = [n for n in args.named_children if n.type != "comment"]
    if any(n.type == "spread_element" for n in values):
        return result("unknown", "Spread arguments require runtime values.")
    count = len(values)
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
