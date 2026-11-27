"""Static JavaScript/TypeScript grammar checks; never executes source or project config."""

from .analysis import MAX_FINDINGS, MAX_AST_NODES, InputError, bounded, finding


def review_javascript(
    source: str,
    path: str = "snippet.js",
    start_line: int = 1,
    language: str = "javascript",
) -> dict:
    lines = bounded(source, name="source")
    if language not in {"javascript", "jsx", "typescript", "tsx"}:
        raise InputError("Unsupported JavaScript/TypeScript language")
    if not 1 <= start_line <= 10**8 or not path or len(path) > 1024:
        raise InputError("Invalid path label or line offset")
    limitations = [
        "Tree-sitter grammar parse only; no semantic/type checking, execution, import resolution, or project configuration.",
        f"Parse node count capped at {MAX_AST_NODES}; findings capped at {MAX_FINDINGS}.",
    ]
    try:
        from tree_sitter import Language, Parser

        if language in {"javascript", "jsx"}:
            from tree_sitter_javascript import language as grammar
        elif language == "tsx":
            from tree_sitter_typescript import language_tsx as grammar
        else:
            from tree_sitter_typescript import language_typescript as grammar
    except (ImportError, OSError):
        return dict(
            path=path,
            language=language,
            syntax_ok=None,
            coverage="unknown_parser_unavailable",
            lines=len(lines),
            findings=[],
            limitations=limitations + ["Static parser dependency is unavailable."],
        )
    try:
        parser = Parser(Language(grammar()))
    except (TypeError, ValueError):
        return dict(
            path=path,
            language=language,
            syntax_ok=None,
            coverage="unknown_parser_unavailable",
            lines=len(lines),
            findings=[],
            limitations=limitations + ["Static parser version is incompatible."],
        )
    raw = source.encode("utf-8")
    root = parser.parse(raw).root_node
    stack = [root]
    count = 0
    issues = []
    while stack:
        node = stack.pop()
        count += 1
        if count > MAX_AST_NODES:
            raise InputError(f"Parse tree exceeds {MAX_AST_NODES} nodes")
        if (node.is_error or node.is_missing) and len(issues) < MAX_FINDINGS:
            row, byte_col = node.start_point
            # Tree-sitter points are UTF-8 bytes; convert to Unicode character column.
            line_start = node.start_byte - byte_col
            column = (
                len(raw[line_start : node.start_byte].decode("utf-8", errors="replace"))
                + 1
            )
            msg = (
                "Missing grammar token."
                if node.is_missing
                else "Text does not match the selected grammar."
            )
            f = finding(
                "JS_TS_SYNTAX",
                "error",
                "fact",
                path,
                start_line + row,
                msg,
                "Check the syntax and surrounding context for the chosen language.",
            )
            f["column"] = column
            issues.append(f)
        stack.extend(reversed(node.children))
    if root.has_error and not issues:
        issues.append(
            finding(
                "JS_TS_SYNTAX",
                "error",
                "fact",
                path,
                start_line,
                "Parser reported an incomplete syntax tree.",
                "Review the supplied source in isolation.",
            )
        )
    return dict(
        path=path,
        language=language,
        syntax_ok=not root.has_error,
        coverage="grammar_checked",
        lines=len(lines),
        findings=issues,
        limitations=limitations,
    )
