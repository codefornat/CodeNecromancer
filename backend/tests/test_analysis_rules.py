"""Ruleset 2: granular rule ids, finding-only rules and unchanged Health Score."""

from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from app.analysis import NEW_IN_V2, RULE_ALIASES, RULESET_VERSION, analyze

DEMO = Path(__file__).resolve().parents[1] / "demo" / "flawed_project"
# Captured from analyze() on the demo before ruleset 2 was introduced.
GOLDEN_SCORE = 74.3
GOLDEN_COMPONENTS = {"syntax": 85.71428571428571, "code_quality": 100.0, "complexity": 80.0, "documentation": 12.5, "dependency_hygiene": 100.0, "test_presence": 0.0}


def rules(files: dict[str, bytes], rule: str | None = None) -> list[dict]:
    found = analyze(files)["findings"]
    return [f for f in found if rule is None or f["rule_id"] == rule]


def one(source: str) -> dict[str, bytes]:
    return {"pkg/mod.py": source.encode()}


def demo_files() -> dict[str, bytes]:
    return {p.relative_to(DEMO).as_posix(): p.read_bytes() for p in DEMO.rglob("*") if p.is_file()}


class TestGranularIds:
    def test_demo_score_and_components_match_pre_change_golden(self) -> None:
        score = analyze(demo_files())["score"]
        assert score["value"] == GOLDEN_SCORE
        assert score["components"] == GOLDEN_COMPONENTS

    def test_snapshot_ruleset_version_and_unchanged_methods(self) -> None:
        snap = analyze(demo_files())["snapshot"]
        assert snap["ruleset_version"] == RULESET_VERSION == 2
        assert (snap["schema_version"], snap["analysis_method"], snap["scoring_method"], snap["finding_method"]) == (1, "python-static-v1", "weighted-static-v1", "qualified-symbol-v1")

    def test_existing_rules_have_granular_ids_with_unchanged_category(self) -> None:
        files = {"a.py": b"class C:\n    def m(self):\n        pass\n", "broken.py": b"def (:\n"}
        found = {(f["rule_id"], f["category"]) for f in analyze(files)["findings"]}
        assert {("syntax.error", "syntax"), ("docstring.missing_class", "documentation"), ("docstring.missing_function", "documentation"),
                ("docs.missing_readme", "documentation"), ("deps.missing_manifest", "dependency_hygiene"), ("tests.missing", "test_presence")} <= found

    def test_long_and_complex_function_ids(self) -> None:
        body = "".join(f"    if x == {i}:\n        x += 1\n" for i in range(26))
        src = "def f(x):\n    '''d'''\n" + body + "    return x\n"
        found = {(f["rule_id"], f["category"]) for f in analyze(one(src))["findings"]}
        assert ("quality.long_function", "code_quality") in found
        assert ("complexity.high", "complexity") in found

    def test_aliases_cover_exactly_the_legacy_rules(self) -> None:
        assert not set(RULE_ALIASES) & NEW_IN_V2
        assert {f["rule_id"] for f in analyze(demo_files())["findings"]} <= set(RULE_ALIASES) | NEW_IN_V2

    def test_existing_symbol_ids_unchanged_by_new_rules(self) -> None:
        clean = analyze(one('"""m."""\n\n\ndef f():\n    pass\n'))["findings"]
        noisy = analyze(one("import os\n\n\ndef f():  \n    pass"))["findings"]
        pick = lambda fs: sorted(f["symbol_id"] for f in fs if f["rule_id"] == "docstring.missing_function")
        assert pick(clean) == pick(noisy) and len(pick(clean)) == 1


class TestModuleDocstring:
    def test_missing_flagged(self) -> None:
        [f] = rules(one("x = 1\n"), "docstring.missing_module")
        assert (f["category"], f["symbol_id"], f["severity"]) == ("documentation", "module", "low")

    def test_present_and_empty_not_flagged(self) -> None:
        assert not rules(one('"""Doc."""\nx = 1\n'), "docstring.missing_module")
        assert not rules(one(""), "docstring.missing_module")
        assert not rules(one("\n\n"), "docstring.missing_module")


class TestUnusedImport:
    def unused(self, src: str, path: str = "pkg/mod.py") -> list[dict]:
        return rules({path: src.encode()}, "import.unused")

    def test_reports_each_unused_name(self) -> None:
        found = self.unused("import os\nimport a.b\nfrom m import n as k, j\nimport used\nused.x()\n")
        assert [f["explanation"] for f in found] == ["Import os is never used in this module", "Import a is never used in this module", "Import k is never used in this module", "Import j is never used in this module"]
        assert found[0]["line"] == 1 and found[0]["category"] == "code_quality"

    def test_symbol_id_is_line_independent_and_distinct(self) -> None:
        a = self.unused("import os\nimport sys\n")
        b = self.unused("\n\n# c\nimport os\nimport sys\n")
        assert [f["symbol_id"] for f in a] == [f["symbol_id"] for f in b]
        assert len({f["symbol_id"] for f in a}) == 2
        assert a[0]["line"] != b[0]["line"]

    def test_uses_count(self) -> None:
        assert not self.unused("import os.path\nprint(os.path.join('a'))\n")
        assert not self.unused("import os\n__all__ = ['os']\n")
        assert not self.unused("from t import T\n\n\ndef f(x: 'T') -> None:\n    pass\n")
        assert not self.unused("import os\nx = os\n")

    @pytest.mark.parametrize("src", [
        "from __future__ import annotations\n",
        "from m import *\n",
        "try:\n    import os\nexcept ImportError:\n    os = None\n",
        "def f():\n    import os\n",
        "class C:\n    import os\n",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import os\nx = TYPE_CHECKING\n",
        "import os  # noqa\n",
        "import os  # pylint: disable=unused-import\n",
        "import os\nglobals()\n",
        "import os\neval('os')\n",
        "import os\nimport importlib\n",
        "import os\n__import__('os')\n",
    ])
    def test_never_reported(self, src: str) -> None:
        assert not self.unused(src)

    def test_init_files_are_re_exports(self) -> None:
        assert not self.unused("import os\n", "pkg/__init__.py")

    def test_unparseable_file_only_has_syntax_finding(self) -> None:
        found = rules({"pkg/bad.py": b"import os\ndef (:\n"})
        assert {f["rule_id"] for f in found if f["file"] == "pkg/bad.py"} == {"syntax.error"}


class TestFormatRules:
    def test_trailing_whitespace_first_line_one_finding(self) -> None:
        found = rules(one('"""d."""\nx = 1 \ny = 2\t\n'), "format.trailing_whitespace")
        assert len(found) == 1 and found[0]["line"] == 2 and found[0]["symbol_id"] == "module" and found[0]["category"] == "code_quality"

    def test_trailing_whitespace_inside_string_ignored(self) -> None:
        assert not rules(one('x = """a  \nb"""\n'), "format.trailing_whitespace")

    def test_trailing_whitespace_crlf_clean(self) -> None:
        assert not rules({"m.py": b"x = 1\r\ny = 2\r\n"}, "format.trailing_whitespace")
        assert rules({"m.py": b"x = 1 \r\n"}, "format.trailing_whitespace")

    def test_missing_final_newline(self) -> None:
        [f] = rules(one("x = 1"), "format.missing_final_newline")
        assert f["symbol_id"] == "module" and f["line"] == 1 and f["category"] == "code_quality"
        assert not rules(one("x = 1\n"), "format.missing_final_newline")
        assert not rules(one(""), "format.missing_final_newline")


FLAWS = ["import os\n", "x = 1   \n", "# tail", '"""doc."""\n']


class TestFindingOnly:
    @settings(max_examples=100, deadline=None)
    @given(flaws=st.lists(st.sampled_from(["unused", "trailing", "no_newline", "no_docstring"]), unique=True))
    def test_new_rule_conditions_never_change_score(self, flaws: list[str]) -> None:
        """**Validates: Requirements 3.29, 3.37**"""
        base = '"""Module."""\nimport sys\n\n\ndef f():\n    """d."""\n    return sys.argv\n'
        src = base
        if "unused" in flaws:
            src = src.replace("import sys\n", "import sys\nimport os\n")
        if "trailing" in flaws:
            src = src.replace("return sys.argv", "return sys.argv  ")
        if "no_docstring" in flaws:
            src = src.replace('"""Module."""\n', "", 1)
        if "no_newline" in flaws:
            src = src.rstrip("\n")
        files = {"README.md": b"r", "requirements.txt": b"", "test_a.py": b'"""t."""\n', "m.py": src.encode()}
        clean = {**files, "m.py": base.encode()}
        flawed, reference = analyze(files), analyze(clean)
        assert flawed["score"] == reference["score"]
        assert flawed["metrics"]["missing_docstrings"] == reference["metrics"]["missing_docstrings"]
        assert {f["rule_id"] for f in flawed["findings"]} <= set(RULE_ALIASES) | NEW_IN_V2
        assert len(flawed["findings"]) >= len(reference["findings"])
