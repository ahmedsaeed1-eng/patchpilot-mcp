"""Explicit TOML review policy and documented inline heuristic suppressions."""

import fnmatch
import io
import re
import tokenize
from dataclasses import dataclass
from .analysis import InputError, bounded

HEURISTIC_RULES = frozenset(
    {
        "DUPLICATE_DEFINITION",
        "UNREACHABLE_STATEMENT",
        "BRANCH_COMPLEXITY",
        "POSSIBLY_UNUSED_IMPORT",
        "MUTABLE_DEFAULT",
        "BARE_EXCEPT",
        "BUILTIN_SHADOWING",
        "POSSIBLY_UNUSED_LOCAL",
        "JS_DUPLICATE_LEXICAL",
        "JS_UNREACHABLE_STATEMENT",
        "NO_TEST_PATH",
    }
)
FACT_RULES = frozenset(
    {
        "TRAILING_WHITESPACE",
        "CHANGE_BUDGET",
        "DUPLICATE_LITERAL_KEY",
        "JSON_DUPLICATE_KEY",
    }
)
PARSE_RULES = frozenset(
    {"PYTHON_SYNTAX", "JSON_SYNTAX", "JS_TS_SYNTAX", "STATIC_SYNTAX"}
)
DIRECTIVE = re.compile(
    r'^patchpilot:\s*ignore=([A-Z_]+)\s+reason="([^"\r\n]{3,200})"\s*$'
)


@dataclass(frozen=True)
class Policy:
    threshold: int
    rules: dict
    scoped: tuple[tuple[str, dict], ...]

    def for_path(self, path):
        settings = dict(self.rules)
        threshold = self.threshold
        for pattern, scope in self.scoped:
            if fnmatch.fnmatchcase(path, pattern):
                settings.update(scope.get("rules", {}))
                threshold = scope.get("complexity_threshold", threshold)
        return threshold, settings


def _rules(value):
    if not isinstance(value, dict) or len(value) > 50:
        raise InputError("rules must be a bounded TOML table")
    result = {}
    for code, severity in value.items():
        if code not in HEURISTIC_RULES | FACT_RULES:
            raise InputError(f"Unknown or immutable rule: {code}")
        allowed = {"info", "warning", "error"}
        if code in HEURISTIC_RULES:
            allowed.add("off")
        if not isinstance(severity, str) or severity not in allowed:
            raise InputError(f"Invalid severity for {code}")
        result[code] = severity
    return result


def _threshold(value):
    if type(value) is not int or not 2 <= value <= 50:
        raise InputError("complexity_threshold must be 2–50")
    return value


def _load_policy(config_toml):
    if not isinstance(config_toml, str):
        raise InputError("Config must be explicit TOML text")
    bounded(config_toml, name="config")
    if len(config_toml.encode("utf-8")) > 16384:
        raise InputError("Config exceeds 16 KiB")
    try:
        try:
            import tomllib
        except ImportError:
            import tomli as tomllib
        data = tomllib.loads(config_toml)
    except (ValueError, RecursionError) as exc:
        raise InputError("Invalid TOML review config") from exc
    return data


def _parse_paths(data):
    paths = data.get("path_rules", {})
    if not isinstance(paths, dict) or len(paths) > 50:
        raise InputError("At most 50 path scopes")
    scoped = []
    for pattern, scope in paths.items():
        if (
            not isinstance(pattern, str)
            or not 1 <= len(pattern) <= 200
            or not isinstance(scope, dict)
            or set(scope) - {"rules", "complexity_threshold"}
        ):
            raise InputError("Invalid path-rule scope")
        parsed = {"rules": _rules(scope.get("rules", {}))}
        if "complexity_threshold" in scope:
            parsed["complexity_threshold"] = _threshold(scope["complexity_threshold"])
        scoped.append((pattern, parsed))
    return tuple(scoped)


def parse_policy(config_toml=None, threshold=10) -> Policy:
    threshold = _threshold(threshold)
    if config_toml is None:
        return Policy(threshold, {}, ())
    data = _load_policy(config_toml)
    if set(data) - {"review", "rules", "path_rules"}:
        raise InputError("Unexpected TOML section")
    review = data.get("review", {})
    if not isinstance(review, dict) or set(review) - {"complexity_threshold"}:
        raise InputError("Invalid review configuration")
    threshold = _threshold(review.get("complexity_threshold", threshold))
    rules = _rules(data.get("rules", {}))
    return Policy(threshold, rules, _parse_paths(data))


def python_comments(source, start_line):
    comments = {}
    try:
        for item in tokenize.generate_tokens(io.StringIO(source).readline):
            if item.type == tokenize.COMMENT:
                comments.setdefault(item.start[0] + start_line - 1, []).append(
                    item.string
                )
    except (tokenize.TokenError, SyntaxError, IndentationError):
        pass
    return comments


def _ignore_directives(comments):
    directives = {}
    diagnostics = []
    for line, values in comments.items():
        for comment in values:
            text = (
                comment.removeprefix("#")
                .removeprefix("//")
                .removeprefix("/*")
                .removesuffix("*/")
                .strip()
            )
            if not text.startswith("patchpilot:"):
                continue
            match = DIRECTIVE.fullmatch(text)
            if (
                match is None
                or match.group(1) not in HEURISTIC_RULES
                or not match.group(2).strip()
            ):
                diagnostics.append(
                    dict(
                        line=line,
                        code="INVALID_IGNORE_DIRECTIVE",
                        reason='Use patchpilot: ignore=HEURISTIC_RULE reason="explanation". Parse and factual findings cannot be suppressed.',
                    )
                )
                continue
            directives[(line, match.group(1))] = match.group(2)
    return directives, diagnostics


def _eligible(finding):
    return finding["code"] in HEURISTIC_RULES and finding.get("evidence") == "heuristic"


def apply_policy(findings, comments, settings):
    directives, diagnostics = _ignore_directives(comments)
    suppressed, active = [], []
    matched = set()
    for value in findings:
        f = dict(value)
        code = f["code"]
        configured = settings.get(code)
        key = (f.get("line"), code)
        eligible = _eligible(f)
        if eligible and key in directives:
            matched.add(key)
            suppressed.append(
                dict(f, suppression=dict(kind="inline", reason=directives[key]))
            )
        elif configured == "off" and eligible:
            suppressed.append(
                dict(
                    f,
                    suppression=dict(
                        kind="config", reason="Explicit supplied rule policy is off."
                    ),
                )
            )
        else:
            if configured in {"info", "warning", "error"} and code not in PARSE_RULES:
                f["original_severity"] = f["severity"]
                f["severity"] = configured
            active.append(f)
    for key in directives.keys() - matched:
        diagnostics.append(
            dict(
                line=key[0],
                code="UNMATCHED_IGNORE_DIRECTIVE",
                reason="No matching eligible heuristic finding on this line in the supplied review.",
            )
        )
    return active, suppressed, sorted(diagnostics, key=lambda x: (x["line"], x["code"]))
