"""Syntax and structural validation of repair candidates (task 3.6)."""

import ast

from hypothesis import HealthCheck, assume, given, settings, strategies as st

from app.analysis import analyze
from app.repairs.deterministic import find_candidates
from app.repairs.models import RepairKind
from app.repairs.validator import (
    strip_docstrings,
    validate_candidate,
    validate_structural,
    validate_syntax,
)

P = "pkg/mod.py"


def cands(source: bytes, rule: str | None = None):
    fs = [f for f in analyze({P: source})["findings"] if f.get("file") == P and (rule is None or f["rule_id"] == rule)]
    return find_candidates(P, source, fs)


def one(source: bytes, rule: str):
    out = cands(source, rule)
    assert len(out) == 1, out
    return out[0]


def struct(c, old: bytes, new: bytes | None = None):
    return validate_structural(c.kind, old, c.new_bytes if new is None else new, c)


class TestSyntax:
    def test_pass_and_fail(self):
        assert validate_syntax(b"x = 1\n", P).passed
        r = validate_syntax(b"def f(:\n  pass\n", P)
        assert not r.passed and r.message.startswith("SyntaxError at line 1")
        assert "def f" not in r.message

    def test_bom_and_cookie(self):
        assert validate_syntax(b"\xef\xbb\xbfx = 1\n", P).passed
        assert validate_syntax("# coding: latin-1\nx = '\xe9'\n".encode("latin-1"), P).passed
        assert not validate_syntax(b"x = '\xff'\n", P).passed

    def test_guards(self):
        assert not validate_syntax(b"#" * (1024 * 1024 + 1), P).passed
        assert not validate_syntax(b"x = 1\x00\n", P).passed
        assert not validate_syntax(b"x = " + b"(" * 5000 + b")" * 5000, P).passed


class TestDocstring:
    SRC = b'"""M."""\n\ndef f(a):\n    return a\n\ndef g():\n    return 1\n'

    def test_pass(self):
        c = cands(self.SRC, "docstring.missing_function")[0]
        assert struct(c, self.SRC).passed
        assert validate_candidate(c, self.SRC)["ok"] is True

    def test_module_stub_passes(self):
        src = b"x = 1\n"
        c = one(src, "docstring.missing_module")
        assert struct(c, src).passed

    def test_also_renames_function_fails(self):
        c = cands(self.SRC, "docstring.missing_function")[0]
        bad = c.new_bytes.replace(b"def g", b"def h")
        assert not struct(c, self.SRC, bad).passed

    def test_docstring_on_wrong_node_fails(self):
        c = cands(self.SRC, "docstring.missing_function")[0]
        other = [x for x in cands(self.SRC, "docstring.missing_function") if x.symbol_id != c.symbol_id][0]
        assert not struct(c, self.SRC, other.new_bytes).passed

    def test_extra_top_level_call_fails(self):
        c = cands(self.SRC, "docstring.missing_function")[0]
        assert not struct(c, self.SRC, c.new_bytes + b"launch()\n").passed

    def test_other_docstring_altered_fails(self):
        c = cands(self.SRC, "docstring.missing_function")[0]
        assert not struct(c, self.SRC, c.new_bytes.replace(b'"""M."""', b'"""N."""')).passed


class TestUnusedImport:
    def test_single_import_removed(self):
        src = b"import os\nimport sys\nprint(sys.argv)\n"
        c = one(src, "import.unused")
        assert c.new_bytes == b"import sys\nprint(sys.argv)\n"
        assert struct(c, src).passed

    def test_partial_removal_of_multi_import(self):
        src = b"import a, b, c\nprint(a, c)\n"
        c = one(src, "import.unused")
        assert c.new_bytes == b"import a, c\nprint(a, c)\n"
        assert struct(c, src).passed
        wrong = b"import a, b\nprint(a, c)\n"
        assert not struct(c, src, wrong).passed

    def test_also_removes_another_import_fails(self):
        src = b"import os\nimport sys\nimport re\nprint(sys.argv, re)\n"
        c = one(src, "import.unused")
        assert c.new_bytes == b"import sys\nimport re\nprint(sys.argv, re)\n"
        assert not struct(c, src, b"import re\nprint(sys.argv, re)\n").passed

    def test_undeclared_removal_and_side_effect_fail(self):
        src = b"import os\nimport sys\nprint(sys.argv)\n"
        c = one(src, "import.unused")
        assert not struct(c, src, b"import os\nprint(sys.argv)\n").passed
        assert not struct(c, src, c.new_bytes + b"boot()\n").passed
        assert not struct(c, src, c.new_bytes.replace(b"argv", b"path")).passed

    def test_undeclared_symbol_fails(self):
        src = b"import os\nimport sys\nprint(sys.argv)\n"
        c = one(src, "import.unused")
        r = validate_structural(RepairKind.UNUSED_IMPORT, src, c.new_bytes, {"symbol_id": "nope", "file": P})
        assert not r.passed


class TestWhitespaceAndNewline:
    def test_trailing_whitespace_passes(self):
        old = b"x = 1  \n# note\t\ny = 2\n"
        new = b"x = 1\n# note\ny = 2\n"
        assert validate_structural(RepairKind.TRAILING_WHITESPACE, old, new, {}).passed

    def test_string_literal_change_fails(self):
        old = b'x = """a  \nb"""\n'
        new = b'x = """a\nb"""\n'
        r = validate_structural(RepairKind.TRAILING_WHITESPACE, old, new, {})
        assert not r.passed

    def test_single_line_string_value_change_fails(self):
        r = validate_structural(RepairKind.TRAILING_WHITESPACE, b"x = 'a '  \n", b"x = 'a'\n", {})
        assert not r.passed

    def test_non_whitespace_change_fails(self):
        r = validate_structural(RepairKind.TRAILING_WHITESPACE, b"x = 1  \n", b"x = 2\n", {})
        assert not r.passed

    def test_tokenize_failure_fails(self):
        # Parses, but `tokenize` rejects the inconsistent dedent only in some forms; use a lone CR guard.
        r = validate_structural(RepairKind.TRAILING_WHITESPACE, b"x = 1 \r\ry = 2\n", b"x = 1\r\ry = 2\n", {})
        assert not r.passed

    def test_final_newline(self):
        assert validate_structural(RepairKind.FINAL_NEWLINE, b"x = 1", b"x = 1\n", {}).passed
        assert validate_structural(RepairKind.FINAL_NEWLINE, b"x = 1\r\ny = 2", b"x = 1\r\ny = 2\r\n", {}).passed
        assert not validate_structural(RepairKind.FINAL_NEWLINE, b"x = 1", b"x = 1\ny = 2\n", {}).passed
        assert not validate_structural(RepairKind.FINAL_NEWLINE, b"x = 1", b"x = 2\n", {}).passed

    def test_unparsable_new_fails(self):
        assert not validate_structural(RepairKind.FINAL_NEWLINE, b"x = 1", b"x = (\n", {}).passed

    def test_unknown_kind_and_no_change(self):
        assert not validate_structural("bogus", b"x = 1", b"x = 1\n", {}).passed
        assert not validate_structural(RepairKind.FINAL_NEWLINE, b"x = 1\n", b"x = 1\n", {}).passed


class TestCandidate:
    def test_runtime_always_not_verified(self):
        src = b"import os\nprint(1)"
        for c in cands(src):
            v = validate_candidate(c, src)
            assert v["runtime"] == "not_verified"
        bad = validate_candidate(cands(src)[0], b"import os\nimport re\nprint(1)")
        assert bad["runtime"] == "not_verified" and bad["ok"] is False

    def test_syntax_failure_not_ok(self):
        src = b"x = 1"
        c = cands(src, "format.missing_final_newline")[0]
        broken = type(c)(**{**c.__dict__, "new_bytes": b"x = (\n"})
        v = validate_candidate(broken, src)
        assert v["syntax"] == "failed" and v["structural"] == "failed" and v["ok"] is False


# --- Hypothesis --------------------------------------------------------------------------------

BLOCKS = [
    "import os\n", "import os, sys, re\n", "import json as js\n", "import sys\n",
    "from collections import OrderedDict, deque as dq\n", "import os.path\n",
    "def f(a, b):\n    return a\n", "def g():\n    '''doc'''\n    return 1\n",
    "class A:\n    def m(self):\n        return 1\n", "class B:\n    '''d'''\n    x = 1\n",
    "x = 1\n", "print(sys.argv)\n", "y = deque()\n", "def h(): pass\n",
]


@st.composite
def modules(draw) -> bytes:
    parts = draw(st.lists(st.sampled_from(BLOCKS), min_size=1, max_size=8))
    if draw(st.booleans()):
        parts.insert(0, '"""Module."""\n')
    text = "".join(parts)
    if draw(st.booleans()):
        text = text.replace("\n", "\r\n")
    if draw(st.booleans()):
        text = text.rstrip("\r\n")
    return text.encode()


PBT = settings(max_examples=100, deadline=None, suppress_health_check=list(HealthCheck))


def _changed(kind: RepairKind, corrupted: bytes, expected: bytes) -> bool:
    try:
        got = ast.parse(corrupted)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return True
    want = ast.parse(expected)
    if kind is RepairKind.DOCSTRING_STUB:  # docstring text itself is deliberately not compared
        got, want = strip_docstrings(got), strip_docstrings(want)
    return ast.dump(got) != ast.dump(want)


@PBT
@given(modules())
def test_generated_candidates_validate(src: bytes):
    for c in cands(src):
        v = validate_candidate(c, src)
        assert v["ok"] is True, (c.rule_id, v["messages"])
        assert v["runtime"] == "not_verified"


@PBT
@given(modules(), st.data())
def test_corruption_that_changes_ast_fails(src: bytes, data):
    # An empty module (e.g. after removing the only import) has no byte to corrupt.
    found = [c for c in cands(src) if c.new_bytes]
    assume(found)
    c = data.draw(st.sampled_from(found))
    index = data.draw(st.integers(0, len(c.new_bytes) - 1))
    value = data.draw(st.integers(0, 255))
    corrupted = c.new_bytes[:index] + bytes([value]) + c.new_bytes[index + 1:]
    assume(corrupted != c.new_bytes)
    if _changed(c.kind, corrupted, c.new_bytes):
        assert not struct(c, src, corrupted).passed
