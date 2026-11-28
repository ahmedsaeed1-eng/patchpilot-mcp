"""Bounded Tree-sitter grammar parsing and ordinary JS/TS maintainability."""

from importlib import import_module
from .analysis import MAX_FINDINGS, MAX_AST_NODES, InputError, bounded, finding
from .common import no_input

GRAMMARS = {
    "javascript": ("tree_sitter_javascript", "language"),
    "jsx": ("tree_sitter_javascript", "language"),
    "typescript": ("tree_sitter_typescript", "language_typescript"),
    "tsx": ("tree_sitter_typescript", "language_tsx"),
    "go": ("tree_sitter_go", "language"),
    "java": ("tree_sitter_java", "language"),
    "csharp": ("tree_sitter_c_sharp", "language"),
    "dart": ("tree_sitter_dart", "language"),
}
JS_LANGUAGES = {"javascript", "jsx", "typescript", "tsx"}


def parse_tree(source, language):
    """Return explicit source bytes and a grammar tree, or None if parser unavailable."""
    try:
        from tree_sitter import Language, Parser

        module, name = GRAMMARS[language]
        grammar = getattr(import_module(module), name)
        parser = Parser(Language(grammar()))
    except (ImportError, OSError, AttributeError, TypeError, ValueError):
        return None
    raw = source.encode("utf-8")
    return raw, parser.parse(raw).root_node


def _column(raw, node):
    _, byte_col = node.start_point
    line_start = node.start_byte - byte_col
    return len(raw[line_start : node.start_byte].decode("utf-8", errors="replace")) + 1


def _lexical_rules(statement, raw, seen, emit):
    for declaration in statement.named_children:
        if declaration.type != "variable_declarator":
            continue
        name = declaration.child_by_field_name("name")
        if name is None or name.type != "identifier":
            continue
        key = raw[name.start_byte : name.end_byte].decode("utf-8")
        # Escaped identifiers are outside reliable literal-name comparison.
        if "\\" in key:
            continue
        if key in seen:
            emit(
                "JS_DUPLICATE_LEXICAL",
                "warning",
                "heuristic",
                name,
                "Repeated direct lexical binding in the same supplied block.",
                "Confirm declaration scope and consolidate or rename the duplicate binding.",
            )
        else:
            seen[key] = name.start_point[0]


def _js_rules(node, raw, emit):
    # Only direct sibling lexical declarations; ignore var, functions, imports,
    # destructuring, and TS overloads or declarations in other scopes.
    if node.type not in {"program", "statement_block"}:
        return
    seen = {}
    terminal = False
    for statement in node.named_children:
        if statement.type in {
            "comment",
            "empty_statement",
            "function_declaration",
            "generator_function_declaration",
            "interface_declaration",
            "type_alias_declaration",
            "ambient_declaration",
            "import_statement",
        }:
            continue
        if terminal:
            emit(
                "JS_UNREACHABLE_STATEMENT",
                "warning",
                "heuristic",
                statement,
                "Direct statement follows an unconditional control-flow terminator.",
                "Check whether the code should run before the terminator or can be removed.",
            )
            terminal = False
            # only the first statement following a terminator is highlighted.
        if statement.type in {
            "return_statement",
            "throw_statement",
            "break_statement",
            "continue_statement",
        }:
            terminal = True
        if statement.type != "lexical_declaration":
            continue
        _lexical_rules(statement, raw, seen, emit)


def _walk_nodes(root):
    stack, count = [root], 0
    while stack:
        node = stack.pop()
        count += 1
        if count > MAX_AST_NODES:
            raise InputError(f"Parse tree exceeds {MAX_AST_NODES} nodes")
        yield node
        stack.extend(reversed(node.children))


def _collect_comment(node, raw, start_line, include_comments, comment_lines):
    if (
        include_comments
        and node.type == "comment"
        and node.start_point[0] == node.end_point[0]
    ):
        comment_lines.setdefault(start_line + node.start_point[0], []).append(
            raw[node.start_byte : node.end_byte].decode("utf-8")
        )


def _needs_fallback(root, issues):
    return root.has_error and not issues


def _grammar_options(language, root):
    return (
        "JS_TS_SYNTAX" if language in JS_LANGUAGES else "STATIC_SYNTAX",
        not root.has_error and language in JS_LANGUAGES,
    )


def _inspect_tree(raw, root, path, start_line, language, include_comments):
    issues = []
    comment_lines = {}

    def emit(code, severity, evidence, node, message, recommendation):
        row, _ = node.start_point
        f = finding(
            code, severity, evidence, path, start_line + row, message, recommendation
        )
        f["column"] = _column(raw, node)
        issues.append(f)

    syntax_rule, run_js_rules = _grammar_options(language, root)
    for node in _walk_nodes(root):
        if node.is_error or node.is_missing:
            emit(
                syntax_rule,
                "error",
                "fact",
                node,
                (
                    "Missing grammar token."
                    if node.is_missing
                    else "Text does not match the selected grammar."
                ),
                "Check syntax and surrounding context for the chosen language.",
            )
        if run_js_rules:
            _js_rules(node, raw, emit)
        _collect_comment(node, raw, start_line, include_comments, comment_lines)
    if _needs_fallback(root, issues):
        issues.append(
            finding(
                syntax_rule,
                "error",
                "fact",
                path,
                start_line,
                "Parser reported an incomplete syntax tree.",
                "Review supplied source in isolation.",
            )
        )
    return issues, comment_lines


def _validate_static(language, path, start_line):
    if language not in GRAMMARS:
        raise InputError("Unsupported static language")
    if not 1 <= start_line <= 10**8 or not path or len(path) > 1024:
        raise InputError("Invalid path label or line offset")


def review_static(
    source: str,
    path: str = "snippet.js",
    start_line: int = 1,
    language: str = "javascript",
    *,
    include_comments: bool = False,
    complete: bool = False,
) -> dict:
    lines = bounded(source, name="source")
    _validate_static(language, path, start_line)
    if source == "" and not complete:
        return no_input(path, language=language)
    limitations = [
        "Tree-sitter grammar checks only; no semantic/type checking, execution, imports, project configuration or runtime validity.",
        "JS/TS rules examine direct statement siblings conservatively; other languages receive grammar diagnostics only.",
        f"Parse node count capped at {MAX_AST_NODES}; findings capped at {MAX_FINDINGS}.",
    ]
    parsed = parse_tree(source, language)
    if parsed is None:
        return dict(
            path=path,
            language=language,
            syntax_ok=None,
            coverage="unknown_parser_unavailable",
            lines=len(lines),
            findings=[],
            omitted_findings=0,
            limitations=limitations
            + ["Static parser dependency is unavailable or incompatible."],
        )
    raw, root = parsed
    issues, comment_lines = _inspect_tree(
        raw, root, path, start_line, language, include_comments
    )
    report = dict(
        path=path,
        language=language,
        syntax_ok=not root.has_error,
        coverage=(
            "checked_incomplete_findings"
            if len(issues) > MAX_FINDINGS
            else "grammar_checked"
        ),
        lines=len(lines),
        findings=issues[:MAX_FINDINGS],
        omitted_findings=max(0, len(issues) - MAX_FINDINGS),
        limitations=limitations,
    )
    if include_comments:
        report["comments"] = comment_lines
    return report


def review_javascript(
    source: str,
    path: str = "snippet.js",
    start_line: int = 1,
    language: str = "javascript",
) -> dict:
    if language not in JS_LANGUAGES:
        raise InputError("Unsupported JavaScript/TypeScript language")
    return review_static(source, path, start_line, language)
