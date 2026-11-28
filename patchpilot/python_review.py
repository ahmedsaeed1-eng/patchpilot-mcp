"""Bounded Python syntax and ordinary maintainability review."""

import ast
import re
from .common import (
    MAX_LINES,
    MAX_FINDINGS,
    MAX_AST_NODES,
    InputError,
    bounded,
    finding,
    no_input,
)

DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _duplicate_definitions(nodes, add, start_line):
    for node in nodes:
        for _, value in ast.iter_fields(node):
            if not isinstance(value, list):
                continue
            seen = {}
            for stmt in value:
                if not isinstance(stmt, DEFINITIONS):
                    continue
                # Decorated overloads and property accessors are often intentional.
                if stmt.decorator_list:
                    continue
                if stmt.name in seen:
                    add(
                        "DUPLICATE_DEFINITION",
                        "warning",
                        "heuristic",
                        stmt.lineno,
                        f"'{stmt.name}' repeats a direct definition at line {seen[stmt.name]+start_line-1}.",
                        "Confirm rebinding is intentional; consolidate or rename if accidental.",
                    )
                seen[stmt.name] = stmt.lineno


def _unreachable(node, add):
    for _, value in ast.iter_fields(node):
        if not isinstance(value, list):
            continue
        terminated = False
        for stmt in value:
            if not isinstance(stmt, ast.stmt):
                continue
            if terminated:
                add(
                    "UNREACHABLE_STATEMENT",
                    "warning",
                    "heuristic",
                    stmt.lineno,
                    "Statement follows an unconditional terminator in the same block.",
                    "Check whether the following statement is intentional or should move before the terminator.",
                )
                break
            if isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                terminated = True


def _dictionary_keys(node, add, char_column):
    if isinstance(node, ast.Dict):
        seen_keys = set()
        for key in node.keys:
            if not isinstance(key, ast.Constant) or type(key.value) not in (
                str,
                int,
                float,
                bool,
                bytes,
                type(None),
            ):
                continue
            if key.value in seen_keys:
                add(
                    "DUPLICATE_LITERAL_KEY",
                    "warning",
                    "fact",
                    key.lineno,
                    "Dictionary literal repeats a constant key; a later value overwrites an earlier one.",
                    "Check the duplicated key and preserve the intended value.",
                    char_column(key),
                )
            seen_keys.add(key.value)


def _block_and_dictionary_rules(nodes, add, char_column):
    for node in nodes:
        _unreachable(node, add)
        _dictionary_keys(node, add, char_column)


def _branch_score(fn):
    score = 1
    stack = list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (*DEFINITIONS, ast.Lambda)):
            continue
        if isinstance(
            node,
            (
                ast.If,
                ast.IfExp,
                ast.For,
                ast.AsyncFor,
                ast.While,
                ast.ExceptHandler,
            ),
        ):
            score += 1
        elif isinstance(node, ast.BoolOp):
            score += len(node.values) - 1
        elif isinstance(node, ast.Match):
            score += len(node.cases)
        elif isinstance(node, ast.comprehension):
            score += 1 + len(node.ifs)
        stack.extend(ast.iter_child_nodes(node))
    return score


def _functions(nodes, start_line, complexity_threshold, add):
    functions = []
    for fn in nodes:
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        score = _branch_score(fn)
        functions.append(
            dict(
                name=fn.name,
                line=fn.lineno + start_line - 1,
                end_line=fn.end_lineno + start_line - 1,
                branch_score=score,
            )
        )
        if score >= complexity_threshold:
            add(
                "BRANCH_COMPLEXITY",
                "warning",
                "heuristic",
                fn.lineno,
                f"'{fn.name}' has branch score {score} (threshold {complexity_threshold}).",
                "Consider simpler control flow or extract a cohesive helper; preserve behavior with tests.",
            )
    return functions


def _import_statement(stmt):
    return isinstance(stmt, (ast.Import, ast.ImportFrom)) and not (
        isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__"
    )


def _inspect_imports(stmt, reads, strings, add):
    for alias in stmt.names:
        name = alias.asname or alias.name.split(".")[0]
        if name == "*" or alias.asname == alias.name:
            continue
        if name not in reads and not re.search(
            r"\b" + re.escape(name) + r"\b", strings
        ):
            add(
                "POSSIBLY_UNUSED_IMPORT",
                "info",
                "heuristic",
                stmt.lineno,
                f"Imported name '{name}' has no explicit read in the supplied module.",
                "Check re-exports, runtime registration and side effects before removing.",
            )


def _unused_imports(tree, nodes, add):
    reads = {
        n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    }
    # String-literal exports and forward annotations are conservative exclusions.
    strings = " ".join(
        n.value
        for n in nodes
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    )
    for stmt in tree.body:
        if _import_statement(stmt):
            _inspect_imports(stmt, reads, strings, add)


def _validate_source(source, path, start_line, complexity_threshold):
    lines = bounded(source, name="source")
    if source.replace("\r\n", "\n").replace("\r", "\n").count("\n") > MAX_LINES:
        raise InputError(f"source exceeds {MAX_LINES} lines")
    if not 1 <= start_line <= 10**8 or not 2 <= complexity_threshold <= 50:
        raise InputError("Invalid line offset or complexity threshold")
    if not path or len(path) > 1024:
        raise InputError("Path is only a label and must be 1–1024 characters")
    return lines


def _parse_source(source):
    try:
        tree = ast.parse(source)
        nodes = list(ast.walk(tree))
        if len(nodes) > MAX_AST_NODES:
            raise InputError(f"AST exceeds {MAX_AST_NODES} nodes")
        # Compiler validates syntax contexts (e.g. return outside a function);
        # the code object is discarded and is never executed.
        compile(tree, "<supplied source>", "exec", dont_inherit=True)
    except RecursionError as e:
        raise InputError("Python syntax nesting exceeds supported bounds") from e
    return tree, nodes


def review_python(
    source: str,
    path: str = "snippet.py",
    start_line: int = 1,
    complexity_threshold: int = 10,
    complete_module: bool = False,
) -> dict:
    lines = _validate_source(source, path, start_line, complexity_threshold)
    if source == "" and not complete_module:
        return no_input(path, functions=[])
    issues: list[dict] = []

    def add(code, severity, evidence, line, message, recommendation, column=None):
        f = finding(
            code,
            severity,
            evidence,
            path,
            line + start_line - 1 if line is not None else None,
            message,
            recommendation,
        )
        if column is not None:
            f["column"] = column
        issues.append(f)

    try:
        tree, nodes = _parse_source(source)
    except InputError:
        raise
    except (SyntaxError, ValueError) as e:
        add(
            "PYTHON_SYNTAX",
            "error",
            "fact",
            getattr(e, "lineno", None),
            getattr(e, "msg", "Invalid source input"),
            "Check complete surrounding context and correct syntax.",
        )
        return dict(
            path=path,
            syntax_ok=False,
            lines=len(lines),
            functions=[],
            findings=issues,
            omitted_findings=0,
            limitations=[
                "Syntax is evaluated only for supplied text in isolation; partial fragments may be invalid."
            ],
        )
    python_lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    def char_column(node):
        return (
            len(
                python_lines[node.lineno - 1]
                .encode("utf-8")[: node.col_offset]
                .decode("utf-8")
            )
            + 1
        )

    _duplicate_definitions(nodes, add, start_line)
    _block_and_dictionary_rules(nodes, add, char_column)
    from .python_rules import python_rules

    def emit_rule(code, severity, evidence, node, message, recommendation):
        add(
            code,
            severity,
            evidence,
            node.lineno,
            message,
            recommendation,
            char_column(node),
        )

    python_rules(source, tree, nodes, emit_rule)
    functions = _functions(nodes, start_line, complexity_threshold, add)
    if complete_module:
        _unused_imports(tree, nodes, add)
    return dict(
        path=path,
        syntax_ok=True,
        lines=len(python_lines) - (python_lines[-1] == ""),
        functions=functions,
        findings=issues[:MAX_FINDINGS],
        omitted_findings=max(0, len(issues) - MAX_FINDINGS),
        coverage=(
            "checked_incomplete_findings"
            if len(issues) > MAX_FINDINGS
            else "checked_complete" if complete_module else "checked_fragment"
        ),
        limitations=[
            "AST and compiler syntax checks only supplied source; no code execution or import resolution.",
            "Branch score is a simple branch-point heuristic, not a formal complexity metric.",
            "Duplicate definitions may be intentional; decorated definitions skipped.",
            "Unused-import hints require complete_module and are not proof of dead code.",
            "Unused-local hints use Python symbol tables for supplied functions and skip reflective scopes; they are heuristics.",
            f"Findings are capped at {MAX_FINDINGS}.",
        ],
    )
