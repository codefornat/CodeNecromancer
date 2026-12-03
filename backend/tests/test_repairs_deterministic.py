"""Deterministic repair candidates: docstring stubs, final newline, unused imports (task 3.4)."""

import ast

from hypothesis import HealthCheck, given, settings, strategies as st

from app.analysis import analyze
from app.repairs.deterministic import find_candidates
from app.repairs.models import BehaviourImpact, RepairKind, Risk

P = "pkg/mod.py"


def findings_for(source: bytes, path: str = P) -> list[dict]:
    return [f for f in analyze({path: source})["findings"] if f.get("file") == path]


def cands(source: bytes, path: str = P, rules: set[str] | None = None):
    fs = [f for f in findings_for(source, path) if rules is None or f["rule_id"] in rules]
    return find_candidates(path, source, fs)


def only(source: bytes, rule: str, path: str = P):
    out = [c for c in cands(source, path, {rule})]
    assert len(out) == 1, out
    return out[0]


class TestDocstringStubs:
    def test_function_stub(self):
        src = b'"""M."""\n\ndef f(a, /, b, *args, c, **kw):\n    return 1\n'
        c = only(src, "docstring.missing_function")
        assert c.new_bytes == b'"""M."""\n\ndef f(a, /, b, *args, c, **kw):\n    """TODO: document f(a, b, *args, c, **kw)."""\n    return 1\n'
        assert c.documentation_stub and c.kind is RepairKind.DOCSTRING_STUB
        assert (c.risk, c.behaviour_impact) == (Risk.LOW, BehaviourImpact.NONE_EXPECTED)
        assert "TODO placeholder" in c.explanation and "__doc__" in c.explanation and "no claim" in c.explanation

    def test_method_and_class_stub(self):
        src = b'"""M."""\n\nclass A:\n    def m(self):\n        return 1\n'
        cls = only(src, "docstring.missing_class")
        assert b'    """TODO: document class A."""\n    def m' in cls.new_bytes
        meth = only(src, "docstring.missing_function")
        assert b'        """TODO: document m(self)."""\n        return 1' in meth.new_bytes

    def test_module_stub_after_shebang_and_cookie(self):
        src = b"#!/usr/bin/env python\n# -*- coding: latin-1 -*-\nimport os\nos.x\n"
        c = only(src, "docstring.missing_module")
        assert c.new_bytes == b'#!/usr/bin/env python\n# -*- coding: latin-1 -*-\n"""TODO: document this module."""\nimport os\nos.x\n'

    def test_module_stub_before_future_import(self):
        src = b"from __future__ import annotations\nx = 1\n"
        c = only(src, "docstring.missing_module")
        new = c.new_bytes
        assert new.startswith(b'"""TODO: document this module."""\nfrom __future__')
        ast.parse(new)

    def test_one_liner_skipped(self):
        src = b'"""M."""\ndef f(): pass\n'
        assert cands(src, rules={"docstring.missing_function"}) == []

    def test_multiline_header_and_decorated_first_statement(self):
        src = b'"""M."""\ndef f(\n    a,\n):\n    @staticmethod\n    def g():\n        """d"""\n    return g\n'
        c = only(src, "docstring.missing_function")
        assert b'):\n    """TODO: document f(a)."""\n    @staticmethod' in c.new_bytes

    def test_empty_string_docstring_not_duplicated(self):
        src = b'"""M."""\ndef f():\n    ""\n    return 1\n'
        assert cands(src, rules={"docstring.missing_function"}) == []

    def test_condition_gone_and_no_finding(self):
        src = b'def f():\n    return 1\n'
        fs = [f for f in findings_for(src) if f["rule_id"] == "docstring.missing_function"]
        assert find_candidates(P, src, []) == []
        fixed = b'def f():\n    """Doc."""\n    return 1\n'
        assert find_candidates(P, fixed, fs) == []
        assert find_candidates("other.py", src, fs) == []

    def test_crlf_preserved(self):
        src = b'"""M."""\r\ndef f():\r\n    return 1\r\n'
        c = only(src, "docstring.missing_function")
        assert c.new_bytes == b'"""M."""\r\ndef f():\r\n    """TODO: document f()."""\r\n    return 1\r\n'

    def test_mixed_endings_use_neighbouring_line(self):
        src = b'"""M."""\ndef f():\n    return 1\r\n'
        c = only(src, "docstring.missing_function")
        assert c.new_bytes == b'"""M."""\ndef f():\n    """TODO: document f()."""\r\n    return 1\r\n'

    def test_bom_preserved(self):
        src = b'\xef\xbb\xbf"""M."""\ndef f():\n    return "\xc3\xa9"\n'
        c = only(src, "docstring.missing_function")
        assert c.new_bytes.startswith(b"\xef\xbb\xbf") and c.new_bytes.endswith(b'return "\xc3\xa9"\n')

    def test_latin1_cookie_preserved(self):
        src = b'# -*- coding: latin-1 -*-\n"""M."""\ndef f():\n    return "\xe9"\n'
        c = only(src, "docstring.missing_function")
        assert c.new_bytes.endswith(b'"""TODO: document f()."""\n    return "\xe9"\n')
        assert c.new_bytes.startswith(b"# -*- coding: latin-1 -*-\n")


class TestFinalNewline:
    def test_lf(self):
        c = only(b'"""M."""\nx = 1', "format.missing_final_newline")
        assert c.new_bytes == b'"""M."""\nx = 1\n'
        assert c.kind is RepairKind.FINAL_NEWLINE
        assert (c.risk, c.behaviour_impact) == (Risk.LOW, BehaviourImpact.NONE_EXPECTED)
        assert not c.documentation_stub

    def test_crlf(self):
        c = only(b'"""M."""\r\nx = 1', "format.missing_final_newline")
        assert c.new_bytes == b'"""M."""\r\nx = 1\r\n'

    def test_condition_gone(self):
        src = b'"""M."""\nx = 1'
        fs = findings_for(src)
        assert find_candidates(P, src + b"\n", fs) == []

    def test_bom_and_cookie(self):
        c = only(b'\xef\xbb\xbf"""M."""\nx = "\xc3\xa9"', "format.missing_final_newline")
        assert c.new_bytes == b'\xef\xbb\xbf"""M."""\nx = "\xc3\xa9"\n'
        c = only(b'# coding: latin-1\n"""M."""\nx = "\xe9"', "format.missing_final_newline")
        assert c.new_bytes.endswith(b'"\xe9"\n')


class TestUnusedImports:
    def test_whole_statement_with_comment_removed(self):
        src = b'"""M."""\nimport os  # keep? no\nx = 1\n'
        c = only(src, "import.unused")
        assert c.new_bytes == b'"""M."""\nx = 1\n'
        assert (c.original_code, c.proposed_code) == ("import os  # keep? no", "")
        assert c.risk is Risk.MEDIUM and c.behaviour_impact is BehaviourImpact.POTENTIALLY_CHANGING
        assert "side effects" in c.explanation

    def test_partial_removal_only_named_binding(self):
        src = b'"""M."""\nimport a, b as bb, c\nprint(a, c)\n'
        c = only(src, "import.unused")
        assert c.new_bytes == b'"""M."""\nimport a, c\nprint(a, c)\n'
        src = b'"""M."""\nfrom m import a, b, c\nprint(a, c)\n'
        assert only(src, "import.unused").new_bytes == b'"""M."""\nfrom m import a, c\nprint(a, c)\n'

    def test_crlf_and_latin1(self):
        src = b'# coding: latin-1\r\n"""M."""\r\nimport os\r\nx = "\xe9"\r\n'
        assert only(src, "import.unused").new_bytes == b'# coding: latin-1\r\n"""M."""\r\nx = "\xe9"\r\n'

    def test_multiline_parenthesised_skipped(self):
        src = b'"""M."""\nfrom m import (\n    a,\n    b,\n)\nprint(a)\n'
        assert cands(src, rules={"import.unused"}) == []

    def test_single_line_parenthesised_handled(self):
        src = b'"""M."""\nfrom m import (a, b)\nprint(a)\n'
        assert only(src, "import.unused").new_bytes == b'"""M."""\nfrom m import a\nprint(a)\n'

    def test_semicolon_sharing_skipped(self):
        src = b'"""M."""\nimport os; x = 1\n'
        assert cands(src, rules={"import.unused"}) == []

    def test_all_raises_risk(self):
        src = b'"""M."""\nimport os\n__all__ = ["x"]\nx = 1\n'
        assert only(src, "import.unused").risk is Risk.HIGH

    def test_condition_gone_when_now_used(self):
        src = b'"""M."""\nimport os\nx = 1\n'
        fs = findings_for(src)
        assert find_candidates(P, b'"""M."""\nimport os\nx = os.sep\n', fs) == []

    def test_dynamic_use_yields_none(self):
        src = b'"""M."""\nimport os\nx = 1\n'
        fs = findings_for(src)
        assert find_candidates(P, src + b"eval('1')\n", fs) == []

    def test_no_repair_without_finding(self):
        assert find_candidates(P, b'"""M."""\nimport os\n', []) == []


class TestSkippedFiles:
    def test_lone_cr_skipped(self):
        src = b'"""M."""\rx = 1'
        fs = [dict(file=P, rule_id="format.missing_final_newline", symbol_id="module", line=1)]
        assert find_candidates(P, src, fs) == []

    def test_undecodable_skipped(self):
        src = b'"""M."""\nx = "\xff"'
        fs = [dict(file=P, rule_id="format.missing_final_newline", symbol_id="module", line=2)]
        assert find_candidates(P, src, fs) == []


class TestOrderAndDeterminism:
    def test_ordered_and_repeatable(self):
        src = b"import os\nimport sys\n\ndef f(a):\n    return 1"
        fs = findings_for(src)
        first = find_candidates(P, src, fs)
        assert first == find_candidates(P, src, list(reversed(fs)))
        keys = [(c.line, c.kind.value, c.symbol_id) for c in first]
        assert keys == sorted(keys)
        assert {c.rule_id for c in first} == {"docstring.missing_module", "import.unused", "docstring.missing_function", "format.missing_final_newline"}
        assert len({c.base_sha256 for c in first}) == 1


def _module(flaw: str, eol: str, n_funcs: int, params: list[str]) -> bytes:
    lines = [] if flaw == "module" else ['"""Module."""', ""]
    for i in range(n_funcs):
        sig = ", ".join(params[:i % (len(params) + 1)])
        lines += [f"def f{i}({sig}):"]
        if not (flaw == "function" and i == 0):
            lines += ['    """Doc."""']
        lines += ["    return 1", ""]
    if flaw == "class":
        lines += ["class K:", "    def m(self):", '        """Doc."""', "        return 1", ""]
    if flaw == "module" and not lines:
        lines = ["x = 1"]
    text = eol.join(lines).rstrip(eol) if flaw == "final" else eol.join(lines) + eol
    if flaw == "module" and not n_funcs:
        text = "x = 1" + eol
    return text.encode()


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    flaw=st.sampled_from(["final", "function", "class", "module"]),
    eol=st.sampled_from(["\n", "\r\n"]),
    n_funcs=st.integers(1, 4),
    params=st.lists(st.sampled_from(["a", "b", "c", "d"]), max_size=3, unique=True),
)
def test_applying_candidate_removes_finding_without_new_ones(flaw, eol, n_funcs, params):
    src = _module(flaw, eol, n_funcs, params)
    rule = {"final": "format.missing_final_newline", "function": "docstring.missing_function",
            "class": "docstring.missing_class", "module": "docstring.missing_module"}[flaw]
    before = [f for f in findings_for(src) if f["rule_id"] == rule]
    assert len(before) == 1
    out = find_candidates(P, src, before)
    assert len(out) == 1
    new = out[0].new_bytes
    after = [f for f in findings_for(new) if f["rule_id"] == rule]
    assert after == []
    assert new.count(b"\n") == new.count(b"\r\n") * (eol == "\r\n") + new.count(b"\n") * (eol == "\n")
