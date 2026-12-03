"""Deterministic static Python analysis; never imports or executes repository code."""

import ast
import hashlib
from pathlib import PurePosixPath
from app.architecture import build_architecture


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


def analyze(files: dict[str, bytes]) -> dict:
    findings: list[dict] = []
    def finding(severity: str, category: str, file: str | None, line: int | None, explanation: str, remediation: str, symbol_id: str = "module") -> None:
        findings.append(dict(severity=severity, category=category, file=file, line=line, explanation=explanation, remediation=remediation, rule_id=category, symbol_id=symbol_id))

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
            finding("high", "syntax", path, getattr(exc, "lineno", None), "Python source cannot be parsed", "Correct the syntax or source encoding")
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
                    finding("low", "documentation", path, node.lineno, f"{node.name} has no docstring", "Add a concise docstring", symbols[id(node)])
                if is_function:
                    length = node.end_lineno - node.lineno + 1
                    if length > 50:
                        long_functions += 1
                        finding("medium", "code_quality", path, node.lineno, f"{node.name} spans {length} lines", "Split the function into smaller units", symbols[id(node)])
                    value = _complexity(node)
                    complexities.append({"file": path, "line": node.lineno, "name": node.name, "value": value})
                    if value > 10:
                        complex_functions += 1
                        finding("medium", "complexity", path, node.lineno, f"{node.name} has estimated cyclomatic complexity {value}", "Simplify branches and conditions", symbols[id(node)])
            elif isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.add("." * node.level + (node.module or ""))
    if not readme:
        finding("low", "documentation", None, None, "README is absent", "Add a README describing the project")
    if not manifest:
        finding("low", "dependency_hygiene", None, None, "Dependency manifest is absent", "Add a dependency manifest if the project uses external packages")
    if not tests:
        finding("low", "test_presence", None, None, "No test file was found", "Add test files; presence does not establish coverage or passing tests")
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
        "snapshot": {"schema_version": 1, "analysis_method": "python-static-v1", "scoring_method": "weighted-static-v1", "finding_method": "qualified-symbol-v1", "hash_method": "sha256", "file_hashes": {path: hashlib.sha256(files[path]).hexdigest() for path in paths}},
        "architecture": build_architecture(files, trees, findings, complexities),
        "metrics": {"python_file_count": len(py_paths), "lines_of_code": lines, "syntax_errors": syntax_errors, "functions": functions, "classes": classes, "imports": sorted(imports), "missing_docstrings": missing_docs, "complexities": complexities, "readme_present": readme, "dependency_manifest_present": manifest, "test_file_present": tests},
        "findings": findings,
        "score": {"value": health, "components": scores, "weights": WEIGHTS, "normalized_weights": normalized, "unavailable_metrics": [key for key, value in scores.items() if value is None], "unmeasured": ["dependency vulnerabilities", "test coverage", "test results"], "formula": "sum(component_score * configured_weight) / sum(configured_weight for available components); each component is 0..100. Syntax = parseable Python files / Python files; code quality = functions <=50 lines / functions; complexity = functions with estimated complexity <=10 / functions; documentation = (README present + documented definitions) / (1 + definitions); dependency hygiene = manifest presence only; test presence = test filename presence only."},
    }
