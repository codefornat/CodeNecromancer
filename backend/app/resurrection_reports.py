"""Privacy-preserving exports: no source, names, paths, identifiers, or hashes."""
import json


REMEDIATIONS = {"syntax": "Correct source syntax or encoding.", "documentation": "Document the affected definition or repository.", "complexity": "Simplify branches in the affected function.", "code_quality": "Split long functions into smaller units.", "dependency_hygiene": "Record dependencies where required; safety is unverified.", "test_presence": "Add test files; execution and coverage remain unverified."}


def export_report(comparison: dict) -> dict:
    data = comparison["comparison"]
    if not data["available"]:
        return {"available": False, "message": data["message"]}
    paths = sorted(set(path for key in ("added", "removed", "modified", "unchanged") for path in data["files"][key]) | {item["finding"]["file"] for item in data["findings"]["resolved"] + data["findings"]["unverifiable"] if item["finding"]["file"]} | {item["file"] for item in data["findings"]["new"] if item["file"]} | {item["before"]["file"] for item in data["findings"]["persistent"] if item["before"]["file"]} | {path for side in ("before", "after") for group in (data["cycles"][side] or []) for path in group})
    aliases = {path: f"File {index + 1:03d}" for index, path in enumerate(paths)}
    def finding(item):
        category = item["category"] if item["category"] in REMEDIATIONS else "other"
        return {"category": category, "severity": item["severity"] if item["severity"] in {"high", "medium", "low", "info"} else "unknown", "file": aliases.get(item["file"], "Repository-wide"), "line": item["line"] if isinstance(item["line"], int) else None, "remediation": REMEDIATIONS.get(category, "Review the static finding manually.")}
    return {
        "title": "Verified Resurrection static analysis report", "available": True,
        "privacy": "File aliases replace private paths. Repository and symbol names, original finding text, content hashes, and source are omitted. Alias mapping remains private in the application.",
        "score": data["score"], "categories": data["categories"], "metrics": data["metrics"],
        "files": {**data["files"], **{key: [aliases[path] for path in data["files"][key]] for key in ("added", "removed", "modified", "unchanged")}},
        "findings": {"available": data["findings"]["available"], "reason": data["findings"]["reason"],
            "resolved": [{"finding": finding(item["finding"]), "reason": item["reason"]} for item in data["findings"]["resolved"]],
            "persistent": [{"before": finding(item["before"]), "after": finding(item["after"])} for item in data["findings"]["persistent"]],
            "new": [finding(item) for item in data["findings"]["new"]],
            "unverifiable": [{"side": item["side"], "finding": finding(item["finding"]), "reason": item["reason"]} for item in data["findings"]["unverifiable"]]},
        "cycles": {"available": data["cycles"]["available"], **{side: [[aliases[path] for path in group] for group in data["cycles"][side]] if data["cycles"][side] is not None else None for side in ("before", "after")}},
        "limitations": data["limitations"],
    }


def markdown_report(report: dict) -> str:
    if not report["available"]:
        return f"# Verified Resurrection\n\n{report['message']}\n"
    score = report["score"]
    lines = ["# Verified Resurrection", "", "Measured static changes only. Runtime correctness and passing tests are not verified.", "", "## Health score", "", f"Before: {score['before']} / 100. After: {score['after']} / 100.", f"Comparable delta: {score['delta'] if score['available'] else 'Unavailable: ' + score['reason']}.", "", "## Category comparison", "", "| Category | Before | After | Delta |", "| --- | ---: | ---: | ---: |"]
    for category, metric in report["categories"].items():
        lines.append(f"| {category} | {metric['before']} | {metric['after']} | {metric['delta'] if metric['available'] else 'Unavailable'} |")
    lines.extend(["", "## File changes", "", report["privacy"], ""])
    for key in ("added", "removed", "modified", "unchanged"):
        lines.append(f"- {key.title()}: {', '.join(report['files'][key]) or 'None'}")
    lines.extend(["", "## Finding comparison", ""])
    for key in ("resolved", "persistent", "new", "unverifiable"):
        lines.append(f"- {key.title()}: {len(report['findings'][key])}")
    lines.extend(["", "## Detailed evidence", "", "The following privacy-filtered JSON includes metric changes, finding locations, remediation, cycle groups, and compatibility flags.", "", "```json", json.dumps(report, indent=2, sort_keys=True), "```", "", "## Limits", ""])
    lines.extend(f"- {limit}" for limit in report["limitations"])
    return '\n'.join(lines) + '\n'
