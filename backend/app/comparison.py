"""Codex Phase 3C deterministic comparison of immutable static-analysis snapshots."""
from collections import defaultdict, deque


LIMITS = [
    "Verified means measured static changes, not runtime correctness, successful tests, or completed repairs.",
    "Checklist progress is self-reported and is not used in this comparison.",
    "Deleting files or definitions can remove findings without repairing their behavior. Renames appear as removal and addition.",
    "Counts describe observed parseable code; syntax errors can hide definitions, complexity, documentation, and import relationships.",
    "Repeated identical qualified definitions are matched in occurrence order. A changed symbol identity is treated as removal and addition.",
]


def snapshot_ready(analysis: dict) -> bool:
    meta = analysis.get("snapshot", {})
    return meta.get("schema_version") == 1 and isinstance(meta.get("file_hashes"), dict) and all(key in meta for key in ("analysis_method", "scoring_method", "finding_method", "hash_method")) and all("rule_id" in finding and "symbol_id" in finding for finding in analysis.get("findings", []))


def change(before, after, compatible: bool = True, reason: str | None = None, direction: int = 1) -> dict:
    available = compatible and before is not None and after is not None
    delta = round(float(after) - float(before), 6) if available else None
    return {"before": before, "after": after, "delta": delta, "available": available,
            "reason": None if available else reason or "Metric unavailable in one or both snapshots",
            "status": "unavailable" if delta is None else "unchanged" if delta == 0 else "improved" if delta * direction > 0 else "regressed"}


def compare_snapshots(before: dict, after: dict) -> dict:
    if not snapshot_ready(before) or not snapshot_ready(after):
        return {"available": False, "message": "Required snapshot hashes or matching metadata are missing. Reimport both repositories to create comparable snapshots.", "limitations": LIMITS}
    old, new = before["snapshot"], after["snapshot"]
    method = old["analysis_method"] == new["analysis_method"]
    scoring = method and old["scoring_method"] == new["scoring_method"] and before["score"]["formula"] == after["score"]["formula"]
    overall = scoring and before["score"]["weights"] == after["score"]["weights"] and before["score"]["normalized_weights"] == after["score"]["normalized_weights"]
    score = change(before["score"]["value"], after["score"]["value"], overall, "Scoring method, configured weights, or applicable normalized weights differ")
    categories = {key: change(before["score"]["components"].get(key), after["score"]["components"].get(key), scoring, "Scoring methods differ" if not scoring else None) for key in sorted(set(before["score"]["components"]) | set(after["score"]["components"]))}
    metrics = {}
    for key, direction in (("syntax_errors", -1), ("missing_docstrings", -1), ("readme_present", 1), ("dependency_manifest_present", 1), ("test_file_present", 1), ("python_file_count", 0), ("lines_of_code", 0), ("functions", 0), ("classes", 0)):
        metrics[key] = change(before["metrics"].get(key), after["metrics"].get(key), method, "Analysis methods differ", direction)
        if direction == 0 and metrics[key]["available"]:
            metrics[key]["status"] = "unchanged" if metrics[key]["delta"] == 0 else "changed"
    for key, aggregate in (("complexity_total", sum), ("complexity_max", max)):
        a = [item["value"] for item in before["metrics"]["complexities"]]
        b = [item["value"] for item in after["metrics"]["complexities"]]
        metrics[key] = change(aggregate(a) if a else None, aggregate(b) if b else None, method, "No comparable function complexity measurements" if method else "Analysis methods differ", -1)
    arch_a, arch_b = before.get("architecture"), after.get("architecture")
    arch_compatible = method and arch_a is not None and arch_b is not None and arch_a.get("version") == arch_b.get("version")
    metrics["circular_dependencies"] = change(len(arch_a["cycles"]) if arch_a else None, len(arch_b["cycles"]) if arch_b else None, arch_compatible, "Architecture data unavailable or incompatible", -1)
    cycles = {"available": arch_compatible, "before": arch_a["cycles"] if arch_a else None, "after": arch_b["cycles"] if arch_b else None}
    hashes_a, hashes_b = old["file_hashes"], new["file_hashes"]
    hash_compatible = old["hash_method"] == new["hash_method"] == "sha256"
    files = {"available": hash_compatible, "added": [], "removed": [], "modified": [], "unchanged": [], "reason": None if hash_compatible else "Hash methods differ"}
    if hash_compatible:
        for path in sorted(set(hashes_a) | set(hashes_b)):
            kind = "added" if path not in hashes_a else "removed" if path not in hashes_b else "modified" if hashes_a[path] != hashes_b[path] else "unchanged"
            files[kind].append(path)
    finding_compatible = method and old["finding_method"] == new["finding_method"]
    finding_changes = {"available": finding_compatible, "resolved": [], "persistent": [], "new": [], "unverifiable": [], "reason": None if finding_compatible else "Finding matching methods differ"}
    invalid_a = {item["file"] for item in before["findings"] if item["category"] == "syntax"}
    invalid_b = {item["file"] for item in after["findings"] if item["category"] == "syntax"}
    def key(item: dict) -> tuple:
        return item["file"], item["rule_id"], item["symbol_id"]
    if finding_compatible:
        remaining = defaultdict(deque)
        for item in after["findings"]:
            if item["category"] != "syntax" and item["file"] in invalid_a:
                finding_changes["unverifiable"].append({"side": "after", "finding": item, "reason": "Original file could not be parsed"})
            else:
                remaining[key(item)].append(item)
        for item in before["findings"]:
            if item["category"] != "syntax" and item["file"] in invalid_b:
                finding_changes["unverifiable"].append({"side": "before", "finding": item, "reason": "Recovered file could not be parsed"})
            elif remaining[key(item)]:
                finding_changes["persistent"].append({"before": item, "after": remaining[key(item)].popleft()})
            else:
                finding_changes["resolved"].append({"finding": item, "reason": "file_removed" if item["file"] and item["file"] not in hashes_b else "no_longer_reported"})
        finding_changes["new"] = [item for queue in remaining.values() for item in queue]
    return {"available": True, "message": "Static snapshots compared", "score": score, "categories": categories, "metrics": metrics, "findings": finding_changes, "files": files, "cycles": cycles, "limitations": LIMITS}
