"""Phase 3B static architecture evidence, implemented by Codex. Never imports code."""
import ast
from collections import Counter, defaultdict
from pathlib import PurePosixPath


def cycle_groups(graph: dict[str, set[str]]) -> list[list[str]]:
    """Iterative Kosaraju SCC detection; safe for long dependency chains."""
    visited: set[str] = set()
    order: list[str] = []
    for start in sorted(graph):
        if start in visited:
            continue
        stack = [(start, False)]
        while stack:
            node, exiting = stack.pop()
            if exiting:
                order.append(node)
            elif node not in visited:
                visited.add(node)
                stack.append((node, True))
                stack.extend((target, False) for target in sorted(graph[node], reverse=True) if target not in visited)
    reverse: dict[str, set[str]] = {node: set() for node in graph}
    for source, targets in graph.items():
        for target in targets:
            reverse[target].add(source)
    visited.clear()
    groups = []
    for start in reversed(order):
        if start in visited:
            continue
        component = []
        pending = [start]
        visited.add(start)
        while pending:
            node = pending.pop()
            component.append(node)
            for target in sorted(reverse[node]):
                if target not in visited:
                    visited.add(target)
                    pending.append(target)
        if len(component) > 1 or start in graph[start]:
            groups.append(sorted(component))
    return sorted(groups)


def build_architecture(files: dict[str, bytes], trees: dict[str, ast.Module | None], findings: list[dict], complexities: list[dict]) -> dict:
    paths = sorted(files)
    # A single non-package archive wrapper and conventional src/ layout are supported.
    first = {PurePosixPath(path).parts[0] for path in paths}
    wrapper = next(iter(first)) if len(first) == 1 and all('/' in path for path in paths) else None
    has_root_metadata = wrapper and any(path.startswith(f"{wrapper}/") and len(PurePosixPath(path).parts) == 2 and not path.endswith('.py') for path in paths)
    prefix = f"{wrapper}/" if wrapper and (has_root_metadata or not wrapper.isidentifier()) and f"{wrapper}/__init__.py" not in files and wrapper != "src" else ""
    index: dict[str, list[str]] = defaultdict(list)
    identifiers = {}
    symbols: dict[str, set[str]] = {}
    for path in sorted(trees):
        local = path.removeprefix(prefix)
        if local.startswith("src/"):
            local = local[4:]
        parts = list(PurePosixPath(local).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        module = ".".join(parts) if parts and all(part.isidentifier() for part in parts) else None
        identifiers[path] = module
        if module:
            index[module].append(path)
        symbols[path] = set()
        tree = trees[path]
        if tree:
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    symbols[path].add(node.name)
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    symbols[path].update(alias.asname or alias.name.split('.')[0] for alias in node.names)
                elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    symbols[path].update(item.id for target in targets for item in ast.walk(target) if isinstance(item, ast.Name))
    namespace = {name.rsplit('.', i)[0] for name in index for i in range(1, name.count('.') + 1)}
    local_roots = {name.split('.')[0] for name in index}
    edges: list[dict] = []
    external: list[dict] = []
    unresolved: list[dict] = []
    def resolve(source: str, name: str, line: int, relative: bool = False) -> str | None:
        matches = index.get(name, [])
        if len(matches) == 1:
            edges.append({"source": source, "target": matches[0], "import_name": name, "line": line})
            return matches[0]
        if name in namespace and not matches:
            return None
        if matches or relative or name.split('.')[0] in local_roots:
            unresolved.append({"source": source, "import_name": name, "line": line, "reason": "Ambiguous module identifier" if matches else "Local module or member not found in imported files"})
        else:
            external.append({"source": source, "import_name": name, "line": line, "status": "external_reference", "reason": "Outside the repository module index; installation and runtime resolution are unverified"})
        return None

    for path, tree in sorted(trees.items()):
        if tree is None:
            continue
        module = identifiers[path]
        package = module if PurePosixPath(path).name == "__init__.py" else (module.rpartition('.')[0] if module else '')
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    resolve(path, alias.name, node.lineno)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    package_parts = package.split('.') if package else []
                    if not package_parts or node.level > len(package_parts):
                        unresolved.append({"source": path, "import_name": '.' * node.level + (node.module or ''), "line": node.lineno, "reason": "Relative import is outside the inferred package"})
                        continue
                    base = '.'.join(package_parts[:len(package_parts) - node.level + 1] + ([node.module] if node.module else []))
                else:
                    base = node.module or ''
                matches = index.get(base, [])
                local = bool(matches) or base in namespace
                if not local:
                    resolve(path, base, node.lineno, bool(node.level))
                    continue
                # Importing a package's child from its own initializer is not a self cycle.
                if not (len(matches) == 1 and matches[0] == path):
                    resolve(path, base, node.lineno, bool(node.level))
                for alias in node.names:
                    candidate = f"{base}.{alias.name}"
                    if candidate in index:
                        resolve(path, candidate, node.lineno, True)
                    elif alias.name == '*':
                        unresolved.append({"source": path, "import_name": f"{base}.*", "line": node.lineno, "reason": "Wildcard exports cannot be resolved statically"})
                    elif len(matches) != 1 or alias.name not in symbols[matches[0]]:
                        unresolved.append({"source": path, "import_name": candidate, "line": node.lineno, "reason": "Imported member is not statically declared; dynamic exports are unverified"})

    graph: dict[str, set[str]] = {path: set() for path in trees}
    incoming: dict[str, set[str]] = {path: set() for path in trees}
    for edge in edges:
        graph[edge["source"]].add(edge["target"])
        incoming[edge["target"]].add(edge["source"])
    cycles = cycle_groups(graph)
    cycle_index = {path: i for i, group in enumerate(cycles) for path in group}
    for edge in edges:
        edge["circular"] = edge["source"] in cycle_index and cycle_index[edge["source"]] == cycle_index.get(edge["target"])
    modules = []
    severity_rank = {"high": 0, "medium": 1, "low": 2, "info": 3}
    for path, tree in sorted(trees.items()):
        file_findings = [item for item in findings if item["file"] == path]
        values = [item["value"] for item in complexities if item["file"] == path]
        counts = Counter(item["severity"] for item in file_findings)
        external_count = len({item["import_name"] for item in external if item["source"] == path})
        unresolved_count = sum(item["source"] == path for item in unresolved)
        modules.append({"id": path, "file": path, "module": identifiers[path], "parseable": tree is not None,
            "functions": sum(isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) for item in ast.walk(tree)) if tree else None,
            "classes": sum(isinstance(item, ast.ClassDef) for item in ast.walk(tree)) if tree else None,
            "complexity_total": sum(values) if tree else None, "complexity_max": max(values) if values else None,
            "finding_count": len(file_findings), "findings_by_severity": dict(sorted(counts.items())),
            "severity": min(counts, key=lambda key: severity_rank.get(key, 99)) if counts else "none",
            "incoming": len(incoming[path]), "outgoing": len(graph[path]), "external_count": external_count,
            "unresolved_count": unresolved_count,
            "isolated": tree is not None and not incoming[path] and not graph[path] and not external_count and not unresolved_count,
            "cycle_group": cycle_index.get(path)})
    directories = sorted({str(parent) for path in paths for parent in PurePosixPath(path).parents if str(parent) != '.'})
    return {"version": 1, "files": [{"path": path, "kind": "python" if path in trees else "metadata", "size_bytes": len(files[path])} for path in paths],
        "directories": directories, "modules": modules, "internal_dependencies": edges, "external_references": external,
        "unresolved_imports": unresolved, "cycles": cycles,
        "summary": {"files": len(paths), "modules": len(modules), "internal_dependencies": sum(len(targets) for targets in graph.values()), "external_references": len(external), "unresolved_imports": len(unresolved), "cycles": len(cycles), "isolated_modules": sum(item["isolated"] for item in modules)},
        "notes": ["Static import references are not proof of runtime execution or installed packages.", "Module IDs infer repository, single archive wrapper, and src roots; custom Python path configuration is not executed.", "Syntax-invalid files have unavailable AST metrics; dynamic imports and wildcard exports are not resolved.", "Isolation means no observed internal links, external references, or unresolved imports. Empty directories are not retained by the importer."]}
