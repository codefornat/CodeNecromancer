"""Deterministic repair candidates (docstring stubs, final newline, unused imports).

Candidates are derived from findings and re-verified against the given source. Source is only
parsed (ast/tokenize); it is never imported or executed. Task 3.5 plugs in through `register`.
"""

from __future__ import annotations

import ast
import bisect
import hashlib
import io
import re
import tokenize
from collections.abc import Callable
from dataclasses import dataclass, field

from app.analysis import symbol_identities, unused_import_items
from app.repairs.models import BehaviourImpact, RepairKind, Risk

_LONE_CR = re.compile(rb"\r(?!\n)")
_LINE = re.compile(r"[^\n]*\n|[^\n]+")
_COOKIE = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+")


@dataclass(frozen=True)
class Candidate:
    """Everything needed to build a `Repair` row, except ids and validation."""

    file: str
    rule_id: str
    symbol_id: str
    line: int
    kind: RepairKind
    original_code: str
    proposed_code: str
    new_bytes: bytes = field(repr=False)
    explanation: str
    risk: Risk
    behaviour_impact: BehaviourImpact
    expected_benefit: str
    documentation_stub: bool
    base_sha256: str


@dataclass
class Context:
    """Decoded view of one file shared by all generators."""

    path: str
    source: bytes
    encoding: str
    lines: list[str]
    tree: ast.Module
    base_sha256: str
    _newline_lines: list[int] | None = None

    def newline_lines(self) -> list[int] | None:
        """Sorted line numbers of NEWLINE tokens (logical line ends); None if tokenize fails."""
        if self._newline_lines is None:
            try:
                toks = tokenize.generate_tokens(io.StringIO("".join(self.lines)).readline)
                self._newline_lines = sorted(t.start[0] for t in toks if t.type == tokenize.NEWLINE)
            except (tokenize.TokenError, SyntaxError, ValueError):
                return None
        return self._newline_lines

    def terminator(self, index: int) -> str:
        """Terminator for a line inserted before `index`: that line's own, else the previous one's."""
        for i in (index, index - 1):
            if 0 <= i < len(self.lines) and self.lines[i].endswith("\n"):
                return "\r\n" if self.lines[i].endswith("\r\n") else "\n"
        return self.dominant()

    def dominant(self) -> str:
        crlf = sum(line.endswith("\r\n") for line in self.lines)
        lf = sum(line.endswith("\n") for line in self.lines) - crlf
        return "\r\n" if crlf > lf else "\n"

    def build(self, new_lines: list[str]) -> bytes | None:
        try:
            return "".join(new_lines).encode(self.encoding)
        except (UnicodeEncodeError, LookupError):
            return None

    def make(self, rule_id: str, symbol_id: str, line: int, kind: RepairKind, original: str, proposed: str,
             new_lines: list[str], explanation: str, risk: Risk, impact: BehaviourImpact, benefit: str,
             stub: bool = False) -> Candidate | None:
        data = self.build(new_lines)
        if data is None:
            return None
        return Candidate(self.path, rule_id, symbol_id, line, kind, original, proposed, data, explanation,
                         risk, impact, benefit, stub, self.base_sha256)


Generator = Callable[[Context, dict], "Candidate | None"]
GENERATORS: dict[str, Generator] = {}


def register(rule_id: str) -> Callable[[Generator], Generator]:
    """Register a generator for a finding rule id (used by task 3.5 for trailing whitespace)."""
    def deco(fn: Generator) -> Generator:
        GENERATORS[rule_id] = fn
        return fn
    return deco


def make_context(path: str, source: bytes) -> Context | None:
    """Decode with PEP 263/BOM rules; None unless the byte round trip is exact and parsing succeeds."""
    if _LONE_CR.search(source):
        return None
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(source).readline)
        text = source.decode(encoding)
        if text.encode(encoding) != source:
            return None
        tree = ast.parse(source, filename=path)
    except (SyntaxError, ValueError, UnicodeError, LookupError, MemoryError, RecursionError):
        return None
    return Context(path, source, encoding, _LINE.findall(text), tree, hashlib.sha256(source).hexdigest())


# --- docstring stubs -------------------------------------------------------------------------

_STUB_EXPLANATION = (
    "Inserts a TODO placeholder docstring built from the signature only. It makes no claim about "
    "behaviour and needs human or AI completion. Adding a docstring changes `__doc__`, which code that "
    "reads `__doc__` could observe."
)
_STUB_BENEFIT = "Resolves the missing-docstring finding by docstring presence only, not quality."


def _stub_text(node: ast.AST) -> str:
    if isinstance(node, ast.ClassDef):
        return f"TODO: document class {node.name}."
    a = node.args  # type: ignore[attr-defined]
    params = [p.arg for p in a.posonlyargs + a.args]
    params += ["*" + a.vararg.arg] if a.vararg else []
    params += [p.arg for p in a.kwonlyargs]
    params += ["**" + a.kwarg.arg] if a.kwarg else []
    return f"TODO: document {node.name}({', '.join(params)})."  # type: ignore[attr-defined]


def _is_str_expr(stmt: ast.stmt) -> bool:
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str)


def _stub(ctx: Context, rule_id: str, symbol_id: str, line: int, index: int, indent: str, text: str) -> Candidate | None:
    term = ctx.terminator(index)
    new_line = f'{indent}"""{text}"""{term}'
    new_lines = ctx.lines[:index] + [new_line] + ctx.lines[index:]
    if index == len(ctx.lines) and ctx.lines and not ctx.lines[-1].endswith("\n"):
        return None
    return ctx.make(rule_id, symbol_id, line, RepairKind.DOCSTRING_STUB, "", new_line.rstrip("\r\n"), new_lines,
                    _STUB_EXPLANATION, Risk.LOW, BehaviourImpact.NONE_EXPECTED, _STUB_BENEFIT, stub=True)


@register("docstring.missing_module")
def _module_stub(ctx: Context, finding: dict) -> Candidate | None:
    body = ctx.tree.body
    if finding.get("symbol_id") != "module" or not body or ast.get_docstring(ctx.tree) or _is_str_expr(body[0]):
        return None
    index = 0
    if ctx.lines and ctx.lines[0].startswith("#!"):
        index = 1
    if index < len(ctx.lines) and _COOKIE.match(ctx.lines[index]) and index < 2:
        index += 1
    return _stub(ctx, "docstring.missing_module", "module", 1, index, "", "TODO: document this module.")


def _def_stub(ctx: Context, finding: dict) -> Candidate | None:
    rule_id, symbol_id = finding["rule_id"], finding.get("symbol_id")
    identities = symbol_identities(ctx.tree)
    node = next((n for n in ast.walk(ctx.tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                 and identities.get(id(n)) == symbol_id), None)
    is_class = isinstance(node, ast.ClassDef)
    if node is None or is_class != (rule_id == "docstring.missing_class") or ast.get_docstring(node) or _is_str_expr(node.body[0]):
        return None
    newlines = ctx.newline_lines()
    if not newlines:
        return None
    k = bisect.bisect_left(newlines, node.lineno)
    first = node.body[0]
    first_line = min([first.lineno] + [d.lineno for d in getattr(first, "decorator_list", [])])
    if k >= len(newlines) or first_line <= newlines[k] or first_line > len(ctx.lines):
        return None
    text = ctx.lines[first_line - 1]
    indent = text[: len(text) - len(text.lstrip(" \t"))]
    if not indent or first.col_offset != len(indent.encode("utf-8")) and first_line == first.lineno:
        return None
    return _stub(ctx, rule_id, symbol_id, node.lineno, first_line - 1, indent, _stub_text(node))


register("docstring.missing_function")(_def_stub)
register("docstring.missing_class")(_def_stub)


# --- final newline ---------------------------------------------------------------------------

@register("format.missing_final_newline")
def _final_newline(ctx: Context, finding: dict) -> Candidate | None:
    if not ctx.source or ctx.source.endswith((b"\n", b"\r")):
        return None
    last = ctx.lines[-1]
    term = next((("\r\n" if ln.endswith("\r\n") else "\n") for ln in reversed(ctx.lines) if ln.endswith("\n")), "\n")
    return ctx.make("format.missing_final_newline", "module", len(ctx.lines), RepairKind.FINAL_NEWLINE, last,
                    last + term, ctx.lines[:-1] + [last + term],
                    "Appends the file's own line terminator at the end of the file. No other bytes change.",
                    Risk.LOW, BehaviourImpact.NONE_EXPECTED, "Adds the missing final newline.")


# --- trailing whitespace ---------------------------------------------------------------------

_WS_EXPLANATION = (
    "Removes trailing spaces and tabs from lines whose line terminator is outside every string literal "
    "(comments included; lines inside multi-line strings and f-strings are never touched). Equality of the "
    "parsed syntax tree is verified, but runtime behaviour is not."
)
_STRING_TYPES = {tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", tokenize.STRING)}
_FSTART, _FEND = getattr(tokenize, "FSTRING_START", None), getattr(tokenize, "FSTRING_END", None)
Span = tuple[tuple[int, int], tuple[int, int]]


def _string_spans(text: str) -> tuple[set[int], list[Span], list[tuple[int, str]]]:
    """(rows whose terminator is inside a string, string spans, string token texts). Raises on tokenize failure."""
    rows: set[int] = set()
    spans: list[Span] = []
    texts: list[tuple[int, str]] = []
    starts: list[tuple[int, int]] = []
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type in _STRING_TYPES:
            rows.update(range(tok.start[0], tok.end[0]))
            spans.append((tok.start, tok.end))
            texts.append((tok.type, tok.string))
        elif _FSTART is not None and tok.type == _FSTART:
            starts.append(tok.start)
        elif _FEND is not None and tok.type == _FEND and starts:
            begin = starts.pop()
            rows.update(range(begin[0], tok.end[0]))
            spans.append((begin, tok.end))
    return rows, spans, texts


def _hits_span(row: int, lo: int, hi: int, spans: list[Span]) -> bool:
    """True if columns [lo, hi) of `row` overlap any string span."""
    for (sr, sc), (er, ec) in spans:
        if sr <= row <= er and max(lo, sc if row == sr else 0) < min(hi, ec if row == er else hi):
            return True
    return False


def _strip_line(line: str) -> str:
    term = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
    body = line[: len(line) - len(term)]
    return body.rstrip(" \t") + term


def _equivalent(old: bytes, new: bytes) -> bool:
    try:
        return ast.dump(ast.parse(old)) == ast.dump(ast.parse(new))
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        return False


def _whitespace_edit(ctx: Context) -> tuple[list[str], list[int]] | None:
    """New lines and changed (0-based) indexes, or None if nothing to do or unsafe."""
    text = "".join(ctx.lines)
    try:
        rows, spans, texts = _string_spans(text)
    except (tokenize.TokenError, SyntaxError, ValueError):
        return None
    new_lines, changed = list(ctx.lines), []
    for i, line in enumerate(ctx.lines):
        row = i + 1
        # A whitespace-only line after a continuation backslash is part of the statement; emptying it changes it.
        after_continuation = (i > 0 and i not in rows and not line.strip()
                              and ctx.lines[i - 1].rstrip("\r\n").endswith("\\"))
        if row in rows or after_continuation:
            continue
        stripped = _strip_line(line)
        if stripped == line:
            continue
        end = len(line.rstrip("\r\n"))
        if _hits_span(row, len(stripped.rstrip("\r\n")), end, spans):
            return None
        new_lines[i] = stripped
        changed.append(i)
    if not changed:
        return None
    try:
        if _string_spans("".join(new_lines))[2] != texts:
            return None
    except (tokenize.TokenError, SyntaxError, ValueError):
        return None
    return new_lines, changed


@register("format.trailing_whitespace")
def _trailing_whitespace(ctx: Context, finding: dict) -> Candidate | None:
    edit = _whitespace_edit(ctx)
    if edit is None:
        return None
    new_lines, changed = edit
    first, last = changed[0], changed[-1]
    original = "".join(ctx.lines[first:last + 1]).rstrip("\r\n")
    proposed = "".join(new_lines[first:last + 1]).rstrip("\r\n")
    cand = ctx.make("format.trailing_whitespace", "module", first + 1, RepairKind.TRAILING_WHITESPACE, original,
                    proposed, new_lines, _WS_EXPLANATION, Risk.LOW, BehaviourImpact.NONE_EXPECTED,
                    "Removes trailing spaces and tabs outside string literals.")
    if cand is None or not _equivalent(ctx.source, cand.new_bytes):
        return None
    return cand


# --- unused imports --------------------------------------------------------------------------

def _defines_all(tree: ast.Module) -> bool:
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, (ast.AugAssign, ast.AnnAssign)) else []
        if any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
            return True
    return False


def _fmt_alias(a: ast.alias) -> str:
    return f"{a.name} as {a.asname}" if a.asname else a.name


@register("import.unused")
def _unused_import(ctx: Context, finding: dict) -> Candidate | None:
    symbol_id = finding.get("symbol_id")
    item = next((i for i in unused_import_items(ctx.path, ctx.source, ctx.tree) if i[3] == symbol_id), None)
    if item is None:
        return None
    node, alias, bound, _ = item
    if node.lineno != node.end_lineno or node.end_lineno > len(ctx.lines):
        return None
    if any(o is not node and (o.lineno <= node.end_lineno and o.end_lineno >= node.lineno) for o in ctx.tree.body):
        return None
    index, line = node.lineno - 1, ctx.lines[node.lineno - 1]
    raw = line.encode("utf-8")
    try:
        head, tail = raw[: node.col_offset].decode("utf-8"), raw[node.end_col_offset:].decode("utf-8")
    except UnicodeDecodeError:
        return None
    rest = tail.rstrip("\r\n").strip()
    if head.strip() or (rest and not rest.startswith("#")):
        return None
    remaining = [a for a in node.names if a is not alias]
    risk = Risk.HIGH if _defines_all(ctx.tree) else Risk.MEDIUM
    explanation = (f"Removes the unused import {bound}. Imports can have side effects (module initialisation, "
                   "registration, re-exports), so removing one may change behaviour that static analysis cannot see.")
    original = line.rstrip("\r\n")
    if remaining:
        names = ", ".join(_fmt_alias(a) for a in remaining)
        stmt = f"import {names}" if isinstance(node, ast.Import) else f"from {'.' * node.level}{node.module or ''} import {names}"
        new_line = head + stmt + tail
        new_lines, proposed = ctx.lines[:index] + [new_line] + ctx.lines[index + 1:], new_line.rstrip("\r\n")
    else:
        new_lines, proposed = ctx.lines[:index] + ctx.lines[index + 1:], ""
    return ctx.make("import.unused", symbol_id, node.lineno, RepairKind.UNUSED_IMPORT, original, proposed, new_lines,
                    explanation, risk, BehaviourImpact.POTENTIALLY_CHANGING, "Removes an import that is never used in this module.")


# --- entry point -----------------------------------------------------------------------------

def find_candidates(path: str, source: bytes, findings: list[dict]) -> list[Candidate]:
    """Candidates for genuine findings of `path` whose condition still holds in `source`."""
    wanted = [f for f in findings if f.get("file") == path and f.get("rule_id") in GENERATORS]
    if not wanted:
        return []
    ctx = make_context(path, source)
    if ctx is None:
        return []
    out: dict[tuple[str, str], Candidate] = {}
    for f in wanted:
        cand = GENERATORS[f["rule_id"]](ctx, f)
        if cand is not None:
            out.setdefault((cand.rule_id, cand.symbol_id), cand)
    return sorted(out.values(), key=lambda c: (c.line, c.kind.value, c.symbol_id, c.rule_id))
