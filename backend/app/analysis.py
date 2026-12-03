"""Deterministic static Python analysis; never imports or executes repository code."""

import ast
import hashlib
import io
import re
import tokenize
from collections.abc import Callable
from pathlib import PurePosixPath
from app.architecture import build_architecture

# Ruleset 2 adds granular rule ids. `category`, WEIGHTS, score components and
# `score.formula` are unchanged from ruleset 1.
RULESET_VERSION = 2
RULE_ALIASES = {                      # granular -> legacy (only rules that existed in ruleset 1)
    "syntax.error": "syntax", "docstring.missing_function": "documentation",
    "docstring.missing_class": "documentation", "docs.missing_readme": "documentation",
    "quality.long_function": "code_quality", "complexity.high": "complexity",
    "deps.missing_manifest": "dependency_hygiene", "tests.missing": "test_presence",
}
NEW_IN_V2 = {"docstring.missing_module", "import.unused", "format.trailing_whitespace", "format.missing_final_newline"}
# Rules that feed Health Score (through the counters in analyze()): syntax.error, docstring.missing_function,
# docstring.missing_class, docs.missing_readme, quality.long_function, complexity.high,
# deps.missing_manifest, tests.missing. NEW_IN_V2 rules are finding-only: they never touch a score counter.


WEIGHTS = {"syntax": 25, "code_quality": 25, "complexity": 20, "documentation": 15, "dependency_hygiene": 10, "test_presence": 5}
MANIFESTS = {"requirements.txt", "pyproject.toml", "setup.cfg", "setup.py", "pipfile", "poetry.lock", "uv.lock"}


def symbol_identities(tree: ast.Module) -> dict[int, str]:
    """Qualified lexical identities with occurrence indices, independent of lines."""
    identities: dict[int, str] = {}
    counts: dict[str, int] = {}
    pending = [(tree, "module")]
    while pending:
        node, scope = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            key = f"{scope}/{type(node).__name__}:{node.name}"
            counts[key] = counts.get(key, 0) + 1
            scope = f"{key}#{counts[key]}"
            identities[id(node)] = hashlib.sha256(scope.encode()).hexdigest()
        pending.extend((child, scope) for child in reversed(list(ast.iter_child_nodes(node))))
    return identities


def _complexity(node: ast.AST) -> int:
    points = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.Assert, ast.Match)
    score = 1
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(child))
        if isinstance(child, points):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += len(child.values) - 1
        elif isinstance(child, ast.comprehension):
            score += 1 + len(child.ifs)
    return score


_DYNAMIC_NAMES = {"globals", "locals", "vars", "eval", "exec", "__import__", "importlib"}
_SUPPRESSION = re.compile(rb"#\s*(noqa\b|pylint\s*:\s*disable)", re.IGNORECASE)
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _all_strings(tree: ast.Module) -> set[str]:
    """String entries of top-level `__all__` assignments (list/tuple literals)."""
    names: set[str] = set()
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, (ast.AugAssign, ast.AnnAssign)) else []
        if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets) and isinstance(getattr(node, "value", None), (ast.List, ast.Tuple)):
            names.update(e.value for e in node.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str))
    return names


def _used_names(tree: ast.Module, source: bytes) -> set[str] | None:
    """Conservative set of names that may be used; None means dynamic use, so report nothing."""
    used = _all_strings(tree)
    annotations: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if node.id in _DYNAMIC_NAMES:
                return None
            used.add(node.id)
        elif isinstance(node, ast.Import) and any(a.name.split(".")[0] == "importlib" for a in node.names):
            return None
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "importlib":
            return None
        elif isinstance(node, ast.arg) and node.annotation:
            annotations.append(node.annotation)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns:
            annotations.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            annotations.append(node.annotation)
    # String (forward-reference) annotations: every identifier inside counts as a use.
    for annotation in annotations:
        for sub in ast.walk(annotation):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                used.update(_IDENT.findall(sub.value))
    # `# type:` comments are not in the AST; treat their identifiers as uses.
    for raw in source.split(b"\n"):
        if b"# type:" in raw:
            used.update(_IDENT.findall(raw.decode("utf-8", "replace").split("# type:", 1)[1]))
    return used


def unused_import_items(path: str, source: bytes, tree: ast.Module) -> list[tuple[ast.Import | ast.ImportFrom, ast.alias, str, str]]:
    """Conservative unused-import check shared with the repair generator.

    Returns (statement, alias, bound name, symbol_id) for module-level imports only; skips
    re-export files and anything dynamic.
    """
    if PurePosixPath(path).name == "__init__.py":
        return []
    used = _used_names(tree, source)
    if used is None:
        return []
    source_lines = source.split(b"\n")
    seen: dict[str, int] = {}
    items: list[tuple[ast.Import | ast.ImportFrom, ast.alias, str, str]] = []
    for node in tree.body:
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(node, ast.ImportFrom) and (node.module == "__future__" or any(a.name == "*" for a in node.names)):
            continue
        if any(_SUPPRESSION.search(line) for line in source_lines[node.lineno - 1:node.end_lineno]):
            continue
        origin = "." * getattr(node, "level", 0) + (getattr(node, "module", None) or "") if isinstance(node, ast.ImportFrom) else ""
        for alias in node.names:
            bound = alias.asname or alias.name.split(".")[0]
            if bound in used:
                continue
            ident = f"module/Import:{origin}:{alias.name}:{bound}"
            seen[ident] = seen.get(ident, 0) + 1
            items.append((node, alias, bound, hashlib.sha256(f"{ident}#{seen[ident]}".encode()).hexdigest()))
    return items


def _unused_imports(path: str, source: bytes, tree: ast.Module, finding: Callable[..., None]) -> None:
    """import.unused: one finding per unused module-level import binding."""
    for node, _alias, bound, symbol_id in unused_import_items(path, source, tree):
        finding("low", "code_quality", path, node.lineno, f"Import {bound} is never used in this module", "Remove the unused import", symbol_id, "import.unused")

def _trailing_whitespace_line(source: bytes) -> int | None:
    """First line with trailing spaces/tabs outside string tokens, or None (also None if tokenize fails)."""
    if re.search(rb"\r(?!\n)", source):
        return None
    candidates = [i for i, raw in enumerate(source.split(b"\n"), 1) if raw.rstrip(b"\r") != raw.rstrip(b"\r").rstrip(b" \t")]
    if not candidates:
        return None
    string_types = {tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", tokenize.STRING)}
    inside: set[int] = set()
    try:
        for tok in tokenize.tokenize(io.BytesIO(source).readline):
            if tok.type in string_types and tok.end[0] > tok.start[0]:
                inside.update(range(tok.start[0], tok.end[0]))
    except (tokenize.TokenError, SyntaxError, ValueError):
        return None
    return next((i for i in candidates if i not in inside), None)


def _finding_only_rules(path: str, source: bytes, tree: ast.Module, finding: Callable[..., None]) -> None:
    """Rules in NEW_IN_V2. They only append findings and never touch a score counter."""
    if tree.body and not ast.get_docstring(tree):
        finding("low", "documentation", path, 1, "Module has no docstring", "Add a concise module docstring", "module", "docstring.missing_module")
    _unused_imports(path, source, tree, finding)
    line = _trailing_whitespace_line(source)
    if line is not None:
        finding("low", "code_quality", path, line, "Trailing whitespace found", "Remove trailing spaces and tabs", "module", "format.trailing_whitespace")
    if source and not source.endswith((b"\n", b"\r")):
        finding("low", "code_quality", path, source.count(b"\n") + 1, "File does not end with a newline", "Add a final newline", "module", "format.missing_final_newline")


def analyze(files: dict[str, bytes]) -> dict:
    findings: list[dict] = []
    def finding(severity: str, category: str, file: str | None, line: int | None, explanation: str, remediation: str, symbol_id: str = "module", rule_id: str = "") -> None:
        findings.append(dict(severity=severity, category=category, file=file, line=line, explanation=explanation, remediation=remediation, rule_id=rule_id or category, symbol_id=symbol_id))

    paths = sorted(files)
    py_paths = [p for p in paths if p.lower().endswith(".py")]
    readme = any(PurePosixPath(p).name.lower() in {"readme", "readme.md", "readme.rst", "readme.txt"} for p in paths)
    manifest = any(PurePosixPath(p).name.lower() in MANIFESTS for p in paths)
    tests = any((PurePosixPath(p).name.lower().startswith("test_") or PurePosixPath(p).name.lower().endswith("_test.py")) and p.lower().endswith(".py") for p in paths)
    lines = 0
    syntax_errors = 0
    functions = 0
    classes = 0
    imports: set[str] = set()
    missing_docs = 0
    definitions = 0
    long_functions = 0
    complex_functions = 0
    complexities: list[dict] = []
    trees: dict[str, ast.Module | None] = {}
    for path in py_paths:
        source = files[path]
        # Physical nonblank, non-comment lines; this is a simple LOC measure.
        lines += sum(bool(line.strip()) and not line.lstrip().startswith(b"#") for line in source.splitlines())
        try:
            tree = ast.parse(source, filename=path)
        except (SyntaxError, ValueError, UnicodeError) as exc:
            trees[path] = None
            syntax_errors += 1
            finding("high", "syntax", path, getattr(exc, "lineno", None), "Python source cannot be parsed", "Correct the syntax or source encoding", rule_id="syntax.error")
            continue
        trees[path] = tree
        symbols = symbol_identities(tree)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                is_function = not isinstance(node, ast.ClassDef)
                functions += is_function
                classes += not is_function
                definitions += 1
                if not ast.get_docstring(node):
                    missing_docs += 1
                    finding("low", "documentation", path, node.lineno, f"{node.name} has no docstring", "Add a concise docstring", symbols[id(node)], "docstring.missing_function" if is_function else "docstring.missing_class")
                if is_function:
                    length = node.end_lineno - node.lineno + 1
                    if length > 50:
                        long_functions += 1
                        finding("medium", "code_quality", path, node.lineno, f"{node.name} spans {length} lines", "Split the function into smaller units", symbols[id(node)], "quality.long_function")
                    value = _complexity(node)
                    complexities.append({"file": path, "line": node.lineno, "name": node.name, "value": value})
                    if value > 10:
                        complex_functions += 1
                        finding("medium", "complexity", path, node.lineno, f"{node.name} has estimated cyclomatic complexity {value}", "Simplify branches and conditions", symbols[id(node)], "complexity.high")
            elif isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.add("." * node.level + (node.module or ""))
        _finding_only_rules(path, source, tree, finding)
    if not readme:
        finding("low", "documentation", None, None, "README is absent", "Add a README describing the project", rule_id="docs.missing_readme")
    if not manifest:
        finding("low", "dependency_hygiene", None, None, "Dependency manifest is absent", "Add a dependency manifest if the project uses external packages", rule_id="deps.missing_manifest")
    if not tests:
        finding("low", "test_presence", None, None, "No test file was found", "Add test files; presence does not establish coverage or passing tests", rule_id="tests.missing")
    scores: dict[str, float | None] = {
        "syntax": 100 * (len(py_paths) - syntax_errors) / len(py_paths) if py_paths else None,
        "code_quality": 100 * (functions - long_functions) / functions if functions else None,
        "complexity": 100 * (functions - complex_functions) / functions if functions else None,
        "documentation": 100 * ((int(readme) + definitions - missing_docs) / (1 + definitions)),
        "dependency_hygiene": 100.0 if manifest else 0.0,
        "test_presence": 100.0 if tests else 0.0,
    }
    applicable = {key: weight for key, weight in WEIGHTS.items() if scores[key] is not None}
    total_weight = sum(applicable.values())
    normalized = {key: round(weight / total_weight, 6) for key, weight in applicable.items()}
    health = round(sum(scores[key] * weight for key, weight in applicable.items()) / total_weight, 2)
    return {
        "snapshot": {"schema_version": 1, "ruleset_version": RULESET_VERSION, "analysis_method": "python-static-v1", "scoring_method": "weighted-static-v1", "finding_method": "qualified-symbol-v1", "hash_method": "sha256", "file_hashes": {path: hashlib.sha256(files[path]).hexdigest() for path in paths}},
        "architecture": build_architecture(files, trees, findings, complexities),
        "metrics": {"python_file_count": len(py_paths), "lines_of_code": lines, "syntax_errors": syntax_errors, "functions": functions, "classes": classes, "imports": sorted(imports), "missing_docstrings": missing_docs, "complexities": complexities, "readme_present": readme, "dependency_manifest_present": manifest, "test_file_present": tests},
        "findings": findings,
        "score": {"value": health, "components": scores, "weights": WEIGHTS, "normalized_weights": normalized, "unavailable_metrics": [key for key, value in scores.items() if value is None], "unmeasured": ["dependency vulnerabilities", "test coverage", "test results"], "formula": "sum(component_score * configured_weight) / sum(configured_weight for available components); each component is 0..100. Syntax = parseable Python files / Python files; code quality = functions <=50 lines / functions; complexity = functions with estimated complexity <=10 / functions; documentation = (README present + documented definitions) / (1 + definitions); dependency hygiene = manifest presence only; test presence = test filename presence only."},
    }
