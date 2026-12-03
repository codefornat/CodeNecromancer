"""Syntax and structural validation of repair candidates (Requirements 3.7, 3.15, 3.21, 3.22, 3.43).

Pure functions over bytes. Source is only parsed (`ast`, `tokenize`); it is never imported or executed.
Runtime behaviour is never verified: `runtime` is always ``"not_verified"``.
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.analysis import symbol_identities, unused_import_items
from app.repairs.models import RepairKind, ValidationStatus

MAX_BYTES = 1024 * 1024
RUNTIME_NOT_VERIFIED = "not_verified"

_LINE = re.compile(rb"[^\n]*\n|[^\n]+")
_LONE_CR = re.compile(rb"\r(?!\n)")
_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_PARSE_ERRORS = (SyntaxError, ValueError, UnicodeError, LookupError, RecursionError, MemoryError)


@dataclass(frozen=True)
class ValidationResult:
    """Outcome of one validation level. `message` never contains source text."""

    status: ValidationStatus
    message: str = ""

    @property
    def passed(self) -> bool:
        return self.status is ValidationStatus.PASSED


class _Reject(Exception):
    """Internal: a check failed; the message is a fixed, source-free string."""


def _pass(message: str = "") -> ValidationResult:
    return ValidationResult(ValidationStatus.PASSED, message)


def _fail(message: str) -> ValidationResult:
    return ValidationResult(ValidationStatus.FAILED, message)


def _error_message(exc: BaseException) -> str:
    line = getattr(exc, "lineno", None)
    where = f" at line {line}" if isinstance(line, int) else ""
    return f"{type(exc).__name__}{where}"


def _parse(data: bytes) -> ast.Module:
    """Decode with BOM / PEP 263 rules, then `ast.parse`. Raises on any failure."""
    encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    return ast.parse(data.decode(encoding))


def _dump(tree: ast.AST) -> str:
    return ast.dump(tree, include_attributes=False)


def _is_docstring(stmt: ast.stmt) -> bool:
    return isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str)


def _has_docstring(node: ast.AST) -> bool:
    body = getattr(node, "body", None)
    return bool(body) and _is_docstring(body[0])


def strip_docstrings(tree: ast.Module) -> ast.Module:
    """Remove the leading string expression of every module, class and function body, in place."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, *_DEFS)) and _has_docstring(node):
            del node.body[0]
    return tree


def _get(declared: Any, key: str) -> Any:
    if isinstance(declared, Mapping):
        return declared.get(key)
    return getattr(declared, key, None)


# --- syntax ------------------------------------------------------------------------------------

def validate_syntax(new_bytes: bytes, path: str) -> ValidationResult:
    """Pass if `new_bytes` parses with `ast.parse`. `path` is only used for diagnostics context."""
    del path  # reserved; the message must not echo caller-supplied text
    if len(new_bytes) > MAX_BYTES:
        return _fail("Input exceeds the 1 MiB validation limit")
    try:
        _parse(new_bytes)
    except _PARSE_ERRORS as exc:
        return _fail(_error_message(exc))
    return _pass()


# --- structural --------------------------------------------------------------------------------

def _locate(tree: ast.Module, symbol_id: str) -> ast.AST | None:
    if symbol_id == "module":
        return tree
    identities = symbol_identities(tree)
    return next((n for n in ast.walk(tree) if isinstance(n, _DEFS) and identities.get(id(n)) == symbol_id), None)


def _check_docstring(old_bytes: bytes, new_bytes: bytes, declared: Any) -> None:
    symbol_id = _get(declared, "symbol_id")
    if not isinstance(symbol_id, str):
        raise _Reject("Declared docstring target is missing")
    old_tree, new_tree = _parse(old_bytes), _parse(new_bytes)
    old_target, new_target = _locate(old_tree, symbol_id), _locate(new_tree, symbol_id)
    if old_target is None or new_target is None:
        raise _Reject("Declared docstring target not found")
    if _has_docstring(old_target):
        raise _Reject("Declared target already has a docstring")
    if not _has_docstring(new_target):
        raise _Reject("Declared target has no docstring after the repair")
    del new_target.body[0]  # type: ignore[attr-defined]
    # Everything else, including every other docstring, must be identical to the original.
    if _dump(old_tree) != _dump(new_tree):
        raise _Reject("Tree differs outside the declared docstring")


def _check_import(old_bytes: bytes, new_bytes: bytes, declared: Any) -> None:
    symbol_id, file = _get(declared, "symbol_id"), _get(declared, "file")
    if not isinstance(symbol_id, str) or not isinstance(file, str):
        raise _Reject("Declared import is missing")
    old_tree, new_tree = _parse(old_bytes), _parse(new_bytes)
    item = next((i for i in unused_import_items(file, old_bytes, old_tree) if i[3] == symbol_id), None)
    if item is None:
        raise _Reject("Declared import not found in the original")
    node, alias, _bound, _ = item
    if len(node.names) == 1:
        old_tree.body.remove(node)
    else:
        node.names.remove(alias)
    if _dump(old_tree) != _dump(new_tree):
        raise _Reject("Tree differs from the original minus the declared import")


def _string_terminator_rows(text: str) -> set[int]:
    """Rows whose line terminator lies inside a string or f-string token."""
    rows: set[int] = set()
    starts: list[int] = []
    fstart, fend = getattr(tokenize, "FSTRING_START", None), getattr(tokenize, "FSTRING_END", None)
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.STRING:
            rows.update(range(tok.start[0], tok.end[0]))
        elif fstart is not None and tok.type == fstart:
            starts.append(tok.start[0])
        elif fend is not None and tok.type == fend and starts:
            rows.update(range(starts.pop(), tok.end[0]))
    return rows


def _split_term(line: bytes) -> tuple[bytes, bytes]:
    term = b"\r\n" if line.endswith(b"\r\n") else b"\n" if line.endswith(b"\n") else b""
    return (line[: len(line) - len(term)], term)


def _check_whitespace_bytes(old_bytes: bytes, new_bytes: bytes) -> None:
    if _LONE_CR.search(old_bytes) or _LONE_CR.search(new_bytes):
        raise _Reject("Lone carriage return")
    old_lines, new_lines = _LINE.findall(old_bytes), _LINE.findall(new_bytes)
    if len(old_lines) != len(new_lines):
        raise _Reject("Line count changed")
    encoding, _ = tokenize.detect_encoding(io.BytesIO(old_bytes).readline)
    protected = _string_terminator_rows(old_bytes.decode(encoding))
    for row, (old, new) in enumerate(zip(old_lines, new_lines), start=1):
        if old == new:
            continue
        (old_body, old_term), (new_body, new_term) = _split_term(old), _split_term(new)
        if old_term != new_term or new_body != old_body.rstrip(b" \t") or new_body == old_body:
            raise _Reject("A change is not trailing whitespace removal")
        if row in protected:
            raise _Reject("A change lies inside a string literal")


def _check_final_newline(old_bytes: bytes, new_bytes: bytes) -> None:
    if not old_bytes or old_bytes.endswith((b"\n", b"\r")):
        raise _Reject("Original already ends with a newline")
    if new_bytes not in (old_bytes + b"\n", old_bytes + b"\r\n"):
        raise _Reject("Change is not a single appended line terminator")


def _check_text_only(kind: RepairKind, old_bytes: bytes, new_bytes: bytes) -> None:
    old_tree, new_tree = _parse(old_bytes), _parse(new_bytes)
    if _dump(old_tree) != _dump(new_tree):
        raise _Reject("AST changed")
    if kind is RepairKind.FINAL_NEWLINE:
        _check_final_newline(old_bytes, new_bytes)
    else:
        _check_whitespace_bytes(old_bytes, new_bytes)


def validate_structural(kind: RepairKind | str, old_bytes: bytes, new_bytes: bytes, declared: Any) -> ValidationResult:
    """Check that the repair changed exactly what it declared.

    `declared` is a `Candidate` or a mapping with `symbol_id` (docstring and import kinds) and
    `file` (import kind). Docstring text itself is not compared (Requirement 3.21), only its
    presence on the declared target. Any other difference, such as an added top-level statement
    or an undeclared removal, fails. Returns a result; never raises.
    """
    try:
        repair_kind = RepairKind(kind)
    except ValueError:
        return _fail("Unknown repair kind")
    if len(old_bytes) > MAX_BYTES or len(new_bytes) > MAX_BYTES:
        return _fail("Input exceeds the 1 MiB validation limit")
    if old_bytes == new_bytes:
        return _fail("Repair does not change the file")
    try:
        if repair_kind is RepairKind.DOCSTRING_STUB:
            _check_docstring(old_bytes, new_bytes, declared)
        elif repair_kind is RepairKind.UNUSED_IMPORT:
            _check_import(old_bytes, new_bytes, declared)
        else:
            _check_text_only(repair_kind, old_bytes, new_bytes)
    except _Reject as exc:
        return _fail(str(exc))
    except (*_PARSE_ERRORS, tokenize.TokenError) as exc:
        return _fail(_error_message(exc))
    return _pass()


# --- combined ----------------------------------------------------------------------------------

def validate_candidate(candidate: Any, old_bytes: bytes) -> dict[str, Any]:
    """Validate a `Candidate` against the original bytes.

    Returns `{syntax, structural, runtime, ok, messages}`. `runtime` is always ``"not_verified"``.
    `ok` is True when syntax and structural validation both passed. It does NOT imply that runtime
    behaviour is preserved: nothing is executed, and a syntax pass alone never makes a repair
    behaviour-preserving (Requirement 3.15).
    """
    syntax = validate_syntax(candidate.new_bytes, candidate.file)
    structural = validate_structural(candidate.kind, old_bytes, candidate.new_bytes, candidate)
    return {
        "syntax": syntax.status,
        "structural": structural.status,
        "runtime": RUNTIME_NOT_VERIFIED,
        "ok": syntax.passed and structural.passed,
        "messages": {"syntax": syntax.message, "structural": structural.message},
    }
