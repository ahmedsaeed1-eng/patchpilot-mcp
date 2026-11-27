"""Deterministic review of explicit diff and Python source text; no external I/O."""
import ast
import re
from dataclasses import dataclass, field
from typing import Any

MAX_BYTES = 256 * 1024
MAX_LINES = 6000
MAX_FILES = 100
MAX_FINDINGS = 100
MAX_AST_NODES = 20000
HUNK = re.compile(r"^@@ -(\d{1,9})(?:,(\d{1,9}))? \+(\d{1,9})(?:,(\d{1,9}))? @@(?:.*)$")

class InputError(ValueError):
    """Supplied text is unsupported or exceeds the review budget."""

def bounded(text: str, *, name: str) -> list[str]:
    if len(text)>MAX_BYTES:
        raise InputError(f"{name} exceeds {MAX_BYTES} UTF-8 bytes")
    try:
        byte_count=len(text.encode("utf-8"))
    except UnicodeError as exc:
        raise InputError(f"{name} is not valid UTF-8 text") from exc
    if len(text)>MAX_BYTES or byte_count>MAX_BYTES:
        raise InputError(f"{name} exceeds {MAX_BYTES} UTF-8 bytes")
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    lines = [line.removesuffix("\r") for line in lines]
    if len(lines) > MAX_LINES:
        raise InputError(f"{name} exceeds {MAX_LINES} lines")
    return lines

def finding(code: str, severity: str, evidence: str, path: str, line: int | None,
            message: str, recommendation: str) -> dict[str, Any]:
    return dict(code=code, severity=severity, evidence=evidence, path=path,
                line=line, message=message, recommendation=recommendation)

@dataclass
class ChangedFile:
    old: str
    new: str
    added: int = 0
    removed: int = 0
    hunks: int = 0
    added_lines: list[int] = field(default_factory=list)
    removed_lines: list[int] = field(default_factory=list)
    old_end: int = -1
    new_end: int = -1

    @property
    def path(self) -> str:
        return self.new if self.new != "/dev/null" else self.old

def label(value: str, side: str) -> str:
    value = value.split("\t", 1)[0]
    if not value or len(value) > 1024 or value.startswith('"'):
        raise InputError("Empty, overlong or quoted diff paths are unsupported")
    if value.startswith(side + "/"):
        value = value[2:]
    return value

def parse_diff(text: str) -> tuple[list[ChangedFile], list[dict]]:
    lines = bounded(text, name="diff")
    files: list[ChangedFile] = []
    issues: list[dict] = []
    current = None
    i = 0
    seen_paths: set[str] = set()
    while i < len(lines):
        row = lines[i]
        if row.startswith(("diff --git ", "index ", "new file mode ", "deleted file mode ",
                           "old mode ", "new mode ")):
            current = None
            i += 1
            continue
        if row.startswith(("Binary files ", "GIT binary patch", "rename from ", "rename to ",
                           "similarity index ", "dissimilarity index ", "copy from ", "copy to ")):
            raise InputError("Binary, rename-only, and copy diffs are unsupported")
        if row.startswith("--- "):
            if i + 1 >= len(lines) or not lines[i+1].startswith("+++ "):
                raise InputError(f"Missing new-file header at diff line {i+1}")
            if current is not None and current.hunks == 0:
                raise InputError(f"No hunks for {current.path}")
            current = ChangedFile(label(row[4:], "a"), label(lines[i+1][4:], "b"))
            if current.path == "/dev/null" or current.path in seen_paths:
                raise InputError("Invalid or repeated file section")
            seen_paths.add(current.path)
            files.append(current)
            if len(files) > MAX_FILES:
                raise InputError(f"Diff exceeds {MAX_FILES} files")
            i += 2
            continue
        match = HUNK.fullmatch(row)
        if not match:
            if not row.strip():
                i += 1
                continue
            raise InputError(f"Unsupported diff syntax at input line {i+1}")
        if current is None:
            raise InputError("Hunk must follow file headers")
        old, old_count, new, new_count = (int(v) if v is not None else 1 for v in match.groups())
        if old_count > MAX_LINES or new_count > MAX_LINES or old > 10**8 or new > 10**8:
            raise InputError("Hunk count or line number is outside supported bounds")
        if (old == 0 and old_count) or (new == 0 and new_count):
            raise InputError("Nonempty ranges must begin at line 1 or later")
        if old < current.old_end or new < current.new_end:
            raise InputError("Hunks overlap or are out of order")
        current.old_end, current.new_end = old + old_count, new + new_count
        current.hunks += 1
        old_left, new_left = old_count, new_count
        i += 1
        prior_line = False
        while old_left or new_left:
            if i >= len(lines):
                raise InputError("Truncated hunk")
            row = lines[i]
            if row == "\\ No newline at end of file" and prior_line:
                i += 1
                prior_line = False
                continue
            if not row or row[0] not in " +-":
                raise InputError(f"Invalid hunk body at diff line {i+1}")
            kind, value = row[0], row[1:]
            if kind in " -":
                if kind == "-":
                    current.removed_lines.append(old)
                old += 1
                old_left -= 1
            if kind in " +":
                if kind == "+":
                    current.added += 1
                    current.added_lines.append(new)
                    if value.endswith((" ", "\t")) and len(issues) < MAX_FINDINGS:
                        issues.append(finding("TRAILING_WHITESPACE", "info", "fact", current.path,
                            new, "Added line ends in whitespace.", "Consider removing it only if the format permits; Markdown or string contents may require it."))
                new += 1
                new_left -= 1
            if kind == "-":
                current.removed += 1
            if old_left < 0 or new_left < 0:
                raise InputError(f"Hunk counts do not match at diff line {i+1}")
            i += 1
            prior_line = True
        if i < len(lines) and lines[i] == "\\ No newline at end of file" and prior_line:
            i += 1
    if not files or any(f.hunks == 0 for f in files):
        raise InputError("Expected one or more unified-diff file sections with hunks")
    return files, issues

def _test_path(path: str) -> bool:
    parts = path.lower().replace("\\", "/").split("/")
    base = parts[-1]
    return any(p in {"test", "tests", "__tests__"} for p in parts[:-1]) or base.startswith("test_") or base.endswith(("_test.py", ".test.js", ".spec.js", ".test.ts", ".spec.ts"))

def review_diff(diff: str, change_budget: int = 300, file_budget: int = 10) -> dict:
    if not 1 <= change_budget <= 10000 or not 1 <= file_budget <= MAX_FILES:
        raise InputError("Budget is outside supported bounds")
    files, issues = parse_diff(diff)
    added = sum(f.added for f in files)
    removed = sum(f.removed for f in files)
    churn = added + removed
    exceeded = churn > change_budget or len(files) > file_budget
    if exceeded:
        issues.insert(0, finding("CHANGE_BUDGET", "warning", "fact", "", None,
            "Supplied change exceeds at least one review budget.",
            "Split independent changes or explain why they need one patch."))
    tests = [f.path for f in files if _test_path(f.path)]
    ordinary = [f.path for f in files if not _test_path(f.path)]
    if ordinary and not tests:
        issues.append(finding("NO_TEST_PATH", "info", "heuristic", "", None,
            "No paths matching common test naming conventions in this diff.",
            "Consider focused regression coverage and existing nearby tests; test changes may not be necessary."))
    return dict(
        totals=dict(files=len(files), added=added, removed=removed, churn=churn),
        budget=dict(changed_lines=change_budget, files=file_budget, exceeded=exceeded),
        review_effort="elevated" if exceeded else "routine",
        files=[dict(path=f.path, old_path=f.old, new_path=f.new, added=f.added,
                    removed=f.removed, hunks=f.hunks, added_lines=f.added_lines, removed_lines=f.removed_lines) for f in files],
        test_paths=tests,
        test_plan=[dict(path=f.path, targets=f.added_lines[:30], omitted_targets=max(0,len(f.added_lines)-30),
                        old_targets=f.removed_lines[:30], omitted_old_targets=max(0,len(f.removed_lines)-30),
                        suggestions=(["Review updated assertions and run this test module."] if _test_path(f.path)
                           else ["Exercise intended behavior and unchanged neighboring behavior.",
                                 "Cover relevant edge cases and error handling; use existing project conventions."]))
                   for f in files if f.added or f.removed],
        findings=issues[:MAX_FINDINGS],
        limitations=["Only supplied unified-diff text was reviewed, not the project.",
                     "Effort describes change size, not security or correctness.",
                     "Test path matching is heuristic; no tests were executed.",
                     f"Findings are capped at {MAX_FINDINGS}."],
    )

def review_python(source: str, path: str = "snippet.py", start_line: int = 1,
                  complexity_threshold: int = 10, complete_module: bool = False) -> dict:
    lines = bounded(source, name="source")
    if not 1 <= start_line <= 10**8 or not 2 <= complexity_threshold <= 50:
        raise InputError("Invalid line offset or complexity threshold")
    if not path or len(path) > 1024:
        raise InputError("Path is only a label and must be 1–1024 characters")
    issues: list[dict] = []
    def add(code, severity, evidence, line, message, recommendation, column=None):
        if len(issues) < MAX_FINDINGS:
            f=finding(code,severity,evidence,path,line+start_line-1 if line is not None else None,message,recommendation)
            if column is not None:
                f["column"]=column
            issues.append(f)
    try:
        tree = ast.parse(source)
        nodes = list(ast.walk(tree))
        if len(nodes)>MAX_AST_NODES:
            raise InputError(f"AST exceeds {MAX_AST_NODES} nodes")
        # Compiler validates syntax contexts (e.g. return outside a function);
        # the code object is discarded and is never executed.
        compile(tree, "<supplied source>", "exec", dont_inherit=True)
    except InputError:
        raise
    except RecursionError as e:
        raise InputError("Python syntax nesting exceeds supported bounds") from e
    except (SyntaxError, ValueError) as e:
        add("PYTHON_SYNTAX", "error", "fact", getattr(e,"lineno",None),
            getattr(e,"msg","Invalid source input"), "Check complete surrounding context and correct syntax.")
        return dict(path=path, syntax_ok=False, lines=len(lines), functions=[], findings=issues,
                    limitations=["Syntax is evaluated only for supplied text in isolation; partial fragments may be invalid."])
    python_lines=source.replace("\r\n","\n").replace("\r","\n").split("\n")
    def char_column(node):
        return len(python_lines[node.lineno-1].encode("utf-8")[:node.col_offset].decode("utf-8"))+1
    definitions = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    # Check repeated direct siblings only, avoiding unrelated namespaces and conditional blocks.
    for node in nodes:
        for _, value in ast.iter_fields(node):
            if not isinstance(value,list):
                continue
            seen = {}
            for stmt in value:
                if not isinstance(stmt, definitions):
                    continue
                # Decorated overloads and property accessors are often intentional.
                if stmt.decorator_list:
                    continue
                if stmt.name in seen:
                    add("DUPLICATE_DEFINITION","warning","heuristic",stmt.lineno,
                        f"'{stmt.name}' repeats a direct definition at line {seen[stmt.name]+start_line-1}.",
                        "Confirm rebinding is intentional; consolidate or rename if accidental.")
                seen[stmt.name] = stmt.lineno
    for node in nodes:
        for _, value in ast.iter_fields(node):
            if not isinstance(value, list):
                continue
            terminated = False
            for stmt in value:
                if not isinstance(stmt, ast.stmt):
                    continue
                if terminated:
                    add("UNREACHABLE_STATEMENT", "warning", "heuristic", stmt.lineno,
                        "Statement follows an unconditional terminator in the same block.",
                        "Check whether the following statement is intentional or should move before the terminator.")
                    break
                if isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                    terminated = True
        if isinstance(node, ast.Dict):
            seen_keys = set()
            for key in node.keys:
                if not isinstance(key, ast.Constant) or type(key.value) not in (str, int, float, bool, bytes, type(None)):
                    continue
                if key.value in seen_keys:
                    add("DUPLICATE_LITERAL_KEY","warning","fact",key.lineno,
                        "Dictionary literal repeats a constant key; a later value overwrites an earlier one.",
                        "Check the duplicated key and preserve the intended value.",char_column(key))
                seen_keys.add(key.value)
    functions = []
    for fn in nodes:
        if not isinstance(fn,(ast.FunctionDef,ast.AsyncFunctionDef)):
            continue
        score = 1
        stack = list(fn.body)
        while stack:
            node = stack.pop()
            if isinstance(node,(*definitions,ast.Lambda)):
                continue
            if isinstance(node,(ast.If,ast.IfExp,ast.For,ast.AsyncFor,ast.While,ast.ExceptHandler)):
                score += 1
            elif isinstance(node,ast.BoolOp):
                score += len(node.values)-1
            elif isinstance(node,ast.Match):
                score += len(node.cases)
            elif isinstance(node,ast.comprehension):
                score += 1+len(node.ifs)
            stack.extend(ast.iter_child_nodes(node))
        functions.append(dict(name=fn.name,line=fn.lineno+start_line-1,
                              end_line=fn.end_lineno+start_line-1,branch_score=score))
        if score >= complexity_threshold:
            add("BRANCH_COMPLEXITY","warning","heuristic",fn.lineno,
                f"'{fn.name}' has branch score {score} (threshold {complexity_threshold}).",
                "Consider simpler control flow or extract a cohesive helper; preserve behavior with tests.")
    if complete_module:
        reads = {n.id for n in nodes if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}
        # String-literal exports and forward annotations are conservative exclusions.
        strings = " ".join(n.value for n in nodes if isinstance(n,ast.Constant) and isinstance(n.value,str))
        for stmt in tree.body:
            if not isinstance(stmt,(ast.Import,ast.ImportFrom)):
                continue
            if isinstance(stmt,ast.ImportFrom) and stmt.module=="__future__":
                continue
            for alias in stmt.names:
                name=alias.asname or alias.name.split(".")[0]
                if name=="*" or alias.asname==alias.name:
                    continue
                if name not in reads and not re.search(r"\b"+re.escape(name)+r"\b",strings):
                    add("POSSIBLY_UNUSED_IMPORT","info","heuristic",stmt.lineno,
                        f"Imported name '{name}' has no explicit read in the supplied module.",
                        "Check re-exports, runtime registration and side effects before removing.")
    return dict(path=path, syntax_ok=True, lines=len(python_lines)-(python_lines[-1]==""), functions=functions, findings=issues,
                limitations=["AST and compiler syntax checks only supplied source; no code execution or import resolution.",
                         "Branch score is a simple branch-point heuristic, not a formal complexity metric.",
                         "Duplicate definitions may be intentional; decorated definitions skipped.",
                         "Unused-import hints require complete_module and are not proof of dead code.",
                         f"Findings are capped at {MAX_FINDINGS}."])
