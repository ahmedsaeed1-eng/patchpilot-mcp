"""Ordinary Python maintainability rules with conservative lexical-scope checks."""

import ast
import builtins
import symtable

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
SCOPES = (
    *FUNCTIONS,
    ast.ClassDef,
    ast.Lambda,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
)
BUILTINS = {name for name in dir(builtins) if not name.startswith("_")}
DYNAMIC_NAMES = {"locals", "vars", "eval", "exec"}


def _function_assignments(fn):
    """Only names assigned directly in this function; exclude nested lexical scopes."""
    names = {}
    dynamic = False
    stack = list(reversed(fn.body))
    while stack:
        node = stack.pop()
        if isinstance(node, SCOPES):
            # Defaults, decorators, and class bases can evaluate in this scope. Treat
            # any dynamic lookup in them conservatively via the nested-node check below.
            continue
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in DYNAMIC_NAMES
        ):
            dynamic = True
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.setdefault(node.id, node)
        stack.extend(reversed(list(ast.iter_child_nodes(node))))
    return names, dynamic


def _child_references(table, name):
    stack = list(table.get_children())
    while stack:
        nested = stack.pop()
        try:
            symbol = nested.lookup(name)
        except KeyError:
            symbol = None
        if symbol is not None and (symbol.is_free() or symbol.is_nonlocal()):
            return True
        stack.extend(nested.get_children())
    return False


def _names_with_context(node, context):
    return {
        n.id
        for n in ast.walk(node)
        if isinstance(n, ast.Name) and isinstance(n.ctx, context)
    }


def _comprehension_inputs(comp):
    """First iterable is evaluated outside targets; later expressions see earlier targets."""
    bound, reads = set(), set()
    for generator in comp.generators:
        reads.update(_names_with_context(generator.iter, ast.Load) - bound)
        bound.update(_names_with_context(generator.target, ast.Store))
        for condition in generator.ifs:
            reads.update(_names_with_context(condition, ast.Load) - bound)
    body = (comp.key, comp.value) if isinstance(comp, ast.DictComp) else (comp.elt,)
    for expression in body:
        reads.update(_names_with_context(expression, ast.Load) - bound)
    return reads


def _comprehension_reads(fn):
    """Preserve outer reads hidden by PEP 709; conservatively include nested scopes."""
    scopes = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
    result = set()
    for comp in ast.walk(fn):
        if isinstance(comp, scopes):
            result.update(_comprehension_inputs(comp))
    return result


def _default_and_exception_rules(nodes, emit):
    # A literal list/dict/set default is created when its function is defined.
    for node in nodes:
        if isinstance(node, FUNCTIONS):
            for default in [*node.args.defaults, *node.args.kw_defaults]:
                if isinstance(
                    default,
                    (
                        ast.List,
                        ast.Dict,
                        ast.Set,
                        ast.ListComp,
                        ast.DictComp,
                        ast.SetComp,
                    ),
                ):
                    emit(
                        "MUTABLE_DEFAULT",
                        "warning",
                        "heuristic",
                        default,
                        "Mutable default value may be shared between calls.",
                        "If sharing is not intentional, use a sentinel default and create a fresh value in the function.",
                    )
        elif isinstance(node, ast.ExceptHandler) and node.type is None:
            emit(
                "BARE_EXCEPT",
                "warning",
                "heuristic",
                node,
                "Bare except catches exceptions beyond ordinary Exception subclasses.",
                "Catch the intended exception types; preserve intentional cleanup behavior.",
            )


def _builtin_rules(nodes, emit):
    # Builtin shadowing is a maintainability hint, not evidence of broken behavior.
    for node in nodes:
        name = None
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            name = node.id
        elif isinstance(node, ast.arg):
            name = node.arg
        elif isinstance(node, (*FUNCTIONS, ast.ClassDef)):
            name = node.name
        if name in BUILTINS:
            emit(
                "BUILTIN_SHADOWING",
                "info",
                "heuristic",
                node,
                f"Binding '{name}' shadows a Python builtin name.",
                "Consider a more specific name if the shadowing is unintended.",
            )


def _reflective(fn):
    return any(
        isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id in DYNAMIC_NAMES
        for n in ast.walk(fn)
    )


def _unused_symbol(symbol, table, name):
    return (
        symbol.is_local()
        and symbol.is_assigned()
        and not symbol.is_parameter()
        and not symbol.is_imported()
        and not symbol.is_global()
        and not symbol.is_nonlocal()
        and not symbol.is_referenced()
        and not _child_references(table, name)
    )


def _unused_function(fn, table, emit):
    names, dynamic = _function_assignments(fn)
    # Avoid false confidence in reflective access, including nested calls.
    if dynamic or _reflective(fn):
        return
    # A store in a comprehension is not necessarily a store in this function;
    # direct assignments were collected without entering comprehensions.
    comprehension_reads = _comprehension_reads(fn)
    for name, node in names.items():
        if name.startswith("_") or name in comprehension_reads:
            continue
        try:
            symbol = table.lookup(name)
        except KeyError:
            continue
        if _unused_symbol(symbol, table, name):
            emit(
                "POSSIBLY_UNUSED_LOCAL",
                "info",
                "heuristic",
                node,
                f"Local binding '{name}' has no lexical reference in the supplied function.",
                "Check intended use or remove the assignment only if its value and side effects are unnecessary.",
            )


def _unused_rules(source, nodes, emit):
    try:
        root = symtable.symtable(source, "<supplied source>", "exec")
    except (SyntaxError, RecursionError, ValueError):
        return
    functions = {}
    for node in nodes:
        if isinstance(node, FUNCTIONS):
            functions.setdefault((node.name, node.lineno), []).append(node)
    stack = list(root.get_children())
    while stack:
        table = stack.pop()
        stack.extend(table.get_children())
        candidates = functions.get((table.get_name(), table.get_lineno()), [])
        if len(candidates) != 1:
            continue
        _unused_function(candidates[0], table, emit)


def python_rules(source, tree, nodes, emit):
    _default_and_exception_rules(nodes, emit)
    _builtin_rules(nodes, emit)
    _unused_rules(source, nodes, emit)
