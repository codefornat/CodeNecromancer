"""Token-aware trailing-whitespace repair (tasks 3.5 and 3.8, Property 14)."""
import ast
import io
import tokenize

from hypothesis import HealthCheck, given, settings, strategies as st

from app.analysis import analyze
from app.repairs.deterministic import find_candidates
from app.repairs.models import BehaviourImpact, RepairKind, Risk

P = "pkg/mod.py"
RULE = "format.trailing_whitespace"
FINDING = {"file": P, "rule_id": RULE, "symbol_id": "module"}
STRING_TYPES = {tokenize.STRING, tokenize.FSTRING_MIDDLE}


def candidate(source: bytes):
    out = find_candidates(P, source, [FINDING])
    assert len(out) <= 1
    return out[0] if out else None


def decode(data: bytes) -> tuple[str, str]:
    enc, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    return enc, data.decode(enc)


def string_rows(text: str) -> set[int]:
    rows: set[int] = set()
    starts: list[int] = []
    for t in tokenize.generate_tokens(io.StringIO(text).readline):
        if t.type in STRING_TYPES:
            rows.update(range(t.start[0], t.end[0]))
        elif t.type == tokenize.FSTRING_START:
            starts.append(t.start[0])
        elif t.type == tokenize.FSTRING_END:
            rows.update(range(starts.pop(), t.end[0]))
    return rows


def string_texts(text: str) -> list[str]:
    return [t.string for t in tokenize.generate_tokens(io.StringIO(text).readline) if t.type in STRING_TYPES]


def split(text: str) -> list[str]:
    return text.splitlines(keepends=True) if "\r" not in text.replace("\r\n", "") else text.split("\n")


def check_invariants(old: bytes, new: bytes) -> None:
    old_enc, old_text = decode(old)
    new_enc, new_text = decode(new)
    assert old_enc == new_enc
    assert old.startswith(b"\xef\xbb\xbf") == new.startswith(b"\xef\xbb\xbf")
    assert ast.dump(ast.parse(old)) == ast.dump(ast.parse(new))
    assert string_texts(old_text) == string_texts(new_text)
    protected = string_rows(old_text)
    old_lines, new_lines = old_text.split("\n"), new_text.split("\n")
    assert len(old_lines) == len(new_lines)
    for row, (a, b) in enumerate(zip(old_lines, new_lines), 1):
        crlf = a.endswith("\r")
        assert crlf == b.endswith("\r")  # terminator preserved
        a_body, b_body = a.rstrip("\r"), b.rstrip("\r")
        if row in protected:
            assert a == b
        else:
            assert b_body == a_body.rstrip(" \t")
            assert b_body == b_body.rstrip(" \t")  # nothing left outside strings


# --- Property 14 -----------------------------------------------------------------------------

WS = st.text(alphabet=" \t", max_size=3)


@st.composite
def fragment(draw) -> str:
    w = [draw(WS) for _ in range(4)]
    return draw(st.sampled_from([
        "x = 1{0}",
        "y = 'a{0}'{1}",
        'y = "a{0}"{1}',
        'z = """a{0}\nb{1}"""{2}',
        "z = '''a{0}\n  b{1}'''{2}",
        'v = f"{{x}}{0}"{1}',
        'n = f"""a{0}\n{{x + 1}}{1}\n"""{2}',
        "m = f\"{{f'{{x}}{0}'}}\"{1}",
        'k = f"{{(1 +{0}\n 2)}}"{1}',
        "# comment{0}",
        "#{0}",
        "t = 1 + \\\n    2{0}",
        "s = 'a\\\nb{0}'{1}",
        "print(1,{0}\n      2){1}",
        "{0}",
        "if x:{0}\n    a = 1{1}\n    b = 2{2}",
        "# é{0}",
    ])).format(*w)


@st.composite
def sources(draw) -> bytes:
    body_lines = "\n".join(draw(st.lists(fragment(), min_size=1, max_size=6))).split("\n")
    crlf = draw(st.lists(st.booleans(), min_size=len(body_lines), max_size=len(body_lines)))
    flavour = draw(st.sampled_from(["utf-8", "utf-8-sig", "latin-1"]))
    if flavour == "latin-1":
        body_lines = ["# -*- coding: latin-1 -*-"] + body_lines
        crlf = [draw(st.booleans())] + crlf
    text = "".join(line + ("\r\n" if c else "\n") for line, c in zip(body_lines, crlf))
    if draw(st.booleans()):
        text = text.rstrip("\r\n")
    codec = "latin-1" if flavour == "latin-1" else "utf-8"
    data = text.encode(codec)
    return b"\xef\xbb\xbf" + data if flavour == "utf-8-sig" else data


# Feature: resurrection-workshop, Property 14: Whitespace repair preserves the AST and string literals
# **Validates: Requirements 3.42, 3.43, 3.44, 3.45**
@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much])
@given(sources())
def test_property_14_whitespace_repair_preserves_ast_and_strings(source: bytes) -> None:
    cand = candidate(source)
    if cand is None:
        return
    assert cand.kind is RepairKind.TRAILING_WHITESPACE
    assert cand.new_bytes != source
    check_invariants(source, cand.new_bytes)


# --- examples --------------------------------------------------------------------------------

class TestCandidateShape:
    def test_basic(self):
        src = b"x = 1  \ny = 2\t\n\nz = 3\n"
        c = candidate(src)
        assert c is not None
        assert c.new_bytes == b"x = 1\ny = 2\n\nz = 3\n"
        assert (c.line, c.symbol_id, c.rule_id) == (1, "module", RULE)
        assert c.behaviour_impact is BehaviourImpact.NONE_EXPECTED and c.risk is Risk.LOW
        assert "not" in c.explanation and "runtime" in c.explanation
        assert (c.original_code, c.proposed_code) == ("x = 1  \ny = 2\t", "x = 1\ny = 2")

    def test_clean_file_no_candidate(self):
        assert candidate(b"x = 1\n") is None

    def test_deterministic(self):
        src = b"x = 1 \ny = 2 \n"
        assert candidate(src).new_bytes == candidate(src).new_bytes

    def test_comment_and_blank_line_stripped(self):
        assert candidate(b"x = 1\n   \n# note \t\n").new_bytes == b"x = 1\n\n# note\n"

    def test_no_final_newline(self):
        assert candidate(b"x = 1  ").new_bytes == b"x = 1"


class TestStringsPreserved:
    def test_triple_quoted_docstring_interior_kept(self):
        src = b'def f():\n    """Doc  \n    more\t\n    """  \n    return 1  \n'
        assert candidate(src).new_bytes == b'def f():\n    """Doc  \n    more\t\n    """\n    return 1\n'

    def test_only_string_whitespace_gives_no_candidate(self):
        assert candidate(b'x = """a  \nb"""\n') is None

    def test_multiline_call_whitespace_stripped(self):
        assert candidate(b"print(1,  \n      2)  \n").new_bytes == b"print(1,\n      2)\n"

    def test_fstring_spanning_lines(self):
        src = b'v = f"""a  \n{x}  \n"""  \nw = 1 \n'
        assert candidate(src).new_bytes == b'v = f"""a  \n{x}  \n"""\nw = 1\n'

    def test_fstring_replacement_field_spanning_lines_untouched(self):
        src = b'v = f"{(1 +  \n 2)}"  \n'
        assert candidate(src).new_bytes == b'v = f"{(1 +  \n 2)}"\n'

    def test_nested_fstring(self):
        src = b"v = f\"{f'{x}  '}\"  \n"
        assert candidate(src).new_bytes == b"v = f\"{f'{x}  '}\"\n"

    def test_backslash_continuation_unchanged(self):
        src = b"t = 1 + \\\n    2  \n"
        assert candidate(src).new_bytes == b"t = 1 + \\\n    2\n"
        assert candidate(b"t = 1 + \\\n    2\n") is None


class TestEncodingsAndTerminators:
    def test_crlf_preserved(self):
        assert candidate(b"x = 1 \r\ny = 2\r\n").new_bytes == b"x = 1\r\ny = 2\r\n"

    def test_mixed_terminators_preserved(self):
        assert candidate(b"x = 1 \r\ny = 2 \nz = 3 \r\n").new_bytes == b"x = 1\r\ny = 2\nz = 3\r\n"

    def test_bom_preserved(self):
        src = b"\xef\xbb\xbfx = 1 \n"
        assert candidate(src).new_bytes == b"\xef\xbb\xbfx = 1\n"

    def test_latin1_cookie(self):
        src = "# -*- coding: latin-1 -*-\nx = 'é' \n".encode("latin-1")
        assert candidate(src).new_bytes == "# -*- coding: latin-1 -*-\nx = 'é'\n".encode("latin-1")

    def test_cookie_line_itself_stripped_and_still_valid(self):
        src = b"# coding: latin-1  \nx = 1\n"
        new = candidate(src).new_bytes
        assert new == b"# coding: latin-1\nx = 1\n"
        assert decode(new)[0] == "iso-8859-1"

    def test_undecodable_file_no_candidate(self):
        assert candidate(b"x = '\xff' \n") is None

    def test_round_trip_failure_no_candidate(self):
        assert candidate(b"# coding: ascii\nx = 1 \n\xff") is None

    def test_lone_cr_no_candidate(self):
        assert candidate(b"x = 1 \ry = 2\n") is None
        assert candidate(b"x = 1 \r\ny = 2 \r") is None

    def test_syntax_error_no_candidate(self):
        assert candidate(b"def f(:  \n") is None

    def test_tokenize_failure_no_candidate(self, monkeypatch):
        import app.repairs.deterministic as d

        def boom(_text):
            raise tokenize.TokenError("boom", (1, 0))

        monkeypatch.setattr(d, "_string_spans", boom)
        assert candidate(b"x = 1 \n") is None

    def test_ast_difference_drops_candidate(self, monkeypatch):
        import app.repairs.deterministic as d

        monkeypatch.setattr(d, "_equivalent", lambda old, new: False)
        assert candidate(b"x = 1 \n") is None


class TestEndToEnd:
    def test_finding_resolved_after_apply(self):
        src = b'"""Doc."""\nx = 1  \ny = """a  \nb"""  \n# c\t\n'
        before = [f for f in analyze({P: src})["findings"] if f["rule_id"] == RULE]
        assert len(before) == 1
        c = find_candidates(P, src, before)[0]
        after = [f for f in analyze({P: c.new_bytes})["findings"] if f["rule_id"] == RULE]
        assert after == []
