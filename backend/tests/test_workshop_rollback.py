"""Rollback tests (task 4.8): Properties 6 and 12, plus dependent_repairs ordering and rollback_conflict."""
import hashlib

import pytest
from hypothesis import given, strategies as st

from app.repairs import engine, store
from app.repairs.models import RepairKind, RepairStatus
from tests.test_workshop_properties_apply import PBT, SESSION, attempt, env, workshop_env  # noqa: F401  (env is a fixture)

sha = lambda data: hashlib.sha256(data).hexdigest()  # noqa: E731


def accept_next(env, file=None):
    """Accept one proposed repair (optionally on ``file``), regenerating stale ones as needed. Returns it."""
    for _ in range(2):
        rows = [r for r in env.repairs(RepairStatus.PROPOSED) if file in (None, r.file)]
        if not rows:
            env.regenerate()
            env.generate()
            continue
        ok, code = attempt(engine.accept_repair, rows[0].id, SESSION, True)
        if ok:
            return store.find_repair(rows[0].id)
        assert code == "stale", code
        env.regenerate()
    raise AssertionError("no repair could be accepted")


# Feature: resurrection-workshop, Property 6: Accept/rollback round trip
@PBT
@given(st.lists(st.tuples(st.integers(0, 20), st.sampled_from([None, "a.py", "b.py", "c.py", "d.py"])), min_size=1, max_size=3))
def test_property_6_accept_then_rollback_in_reverse_order_restores_bytes(env, steps):  # noqa: F811
    """**Validates: Requirements 4.9, 4.10, 4.11, 4.12**"""
    env.reset()
    env.generate()
    snapshots = []  # (repair id, working bytes before its accept)
    for index, file in steps:
        before = {n: env.working.joinpath(n).read_bytes() for n in env.files}
        rows = [r for r in env.repairs(RepairStatus.PROPOSED) if file in (None, r.file)]
        if not rows:
            continue
        ok, code = attempt(engine.accept_repair, rows[index % len(rows)].id, SESSION, True)
        if ok:
            snapshots.append((rows[index % len(rows)].id, before))
        else:
            assert code == "stale"
        env.regenerate()  # accepted files change hash: later repairs on them must be regenerated
    accepted = sorted((r for r in env.repairs(RepairStatus.ACCEPTED)), key=lambda r: r.apply_seq, reverse=True)
    assert [r.id for r in accepted] == [i for i, _ in reversed(snapshots)]
    for repair, (_, before) in zip(accepted, reversed(snapshots)):
        done = engine.rollback_repair(repair.id, SESSION)
        assert done.status is RepairStatus.ROLLED_BACK
        assert {n: env.working.joinpath(n).read_bytes() for n in env.files} == before


LINES = ["x = 1", 'y = "é"', "z = [1, 2]", "def f():", "    return 3"]


@st.composite
def encoded_source(draw):
    codec = draw(st.sampled_from(["utf-8", "utf-8-sig", "latin-1"]))
    count = draw(st.integers(2, 6))
    endings = [draw(st.sampled_from(["\n", "\r\n"])) for _ in range(count)]
    body = ["x = 1", 'y = "é"'] + [draw(st.sampled_from(["z = [1, 2]", "w = 'abc'"])) for _ in range(count - 2)]
    head = ["# -*- coding: latin-1 -*-"] if codec == "latin-1" else []
    lines = head + body
    endings = (endings + ["\n"] * len(lines))[: len(lines)]
    text = "".join(line + end for line, end in zip(lines, endings))[: -len(endings[-1])]  # no final terminator
    return codec, text.encode(codec)


# Feature: resurrection-workshop, Property 12: Byte-exact rollback for any encoding or line ending
@PBT
@given(encoded_source())
def test_property_12_rollback_restores_exact_bytes(env, case):  # noqa: F811
    """**Validates: Requirements 4.9, 4.10, 4.11, 4.12**"""
    _, data = case
    env.set_working({"enc.py": data})
    env.generate()
    row = next(r for r in env.repairs(RepairStatus.PROPOSED) if r.kind is RepairKind.FINAL_NEWLINE)
    accepted = engine.accept_repair(row.id, SESSION, True)
    after = env.working.joinpath("enc.py").read_bytes()
    assert after != data and after.startswith(data) and sha(after) == accepted.post_sha256
    engine.rollback_repair(row.id, SESSION)
    restored = env.working.joinpath("enc.py").read_bytes()
    assert restored == data and sha(restored) == sha(data)
    assert data.startswith(b"\xef\xbb\xbf") == restored.startswith(b"\xef\xbb\xbf")


# --- examples ---------------------------------------------------------------------------------

@pytest.fixture
def one():
    with workshop_env() as e:
        e.generate()
        yield e


def accept_on(env, file, n):
    done = []
    for _ in range(n):
        done.append(accept_next(env, file))
        env.regenerate()
        env.generate()
    return done


def test_dependent_repairs_listed_in_reverse_apply_order(one):
    first, second, third = accept_on(one, "d.py", 3)
    assert [first.apply_seq < second.apply_seq < third.apply_seq] == [True]
    with pytest.raises(engine.DependentRepairs) as exc:
        engine.rollback_repair(first.id, SESSION)
    assert exc.value.dependents == [third.id, second.id]
    with pytest.raises(engine.DependentRepairs) as exc:
        engine.rollback_repair(second.id, SESSION)
    assert exc.value.dependents == [third.id]
    assert store.find_repair(first.id).status is RepairStatus.ACCEPTED
    final = one.working.joinpath("d.py").read_bytes()
    for repair in (third, second, first):
        assert engine.rollback_repair(repair.id, SESSION).status is RepairStatus.ROLLED_BACK
    assert one.working.joinpath("d.py").read_bytes() == one.files["d.py"] != final


def test_dependent_repairs_api_body(one):
    first, second, third = accept_on(one, "d.py", 3)
    response = one.client.post(f"/api/workshop/repairs/{first.id}/rollback")
    body = response.json()
    assert (response.status_code, body["code"], body["dependents"]) == (409, "dependent_repairs", [third.id, second.id])


def test_rollback_conflict_when_file_changed_after_apply(one):
    repair = accept_next(one, "b.py")
    one.modify("b.py", b"changed\n")
    with pytest.raises(Exception) as exc:
        engine.rollback_repair(repair.id, SESSION)
    assert (exc.value.status_code, exc.value.detail["code"]) == (409, "rollback_conflict")
    assert one.working.joinpath("b.py").read_bytes() == b"changed\n"
    assert store.find_repair(repair.id).status is RepairStatus.ACCEPTED


def test_rollback_requires_accepted_repair(one):
    row = one.repairs(RepairStatus.PROPOSED)[0]
    with pytest.raises(Exception) as exc:
        engine.rollback_repair(row.id, SESSION)
    assert exc.value.detail["code"] == "invalid_state"
