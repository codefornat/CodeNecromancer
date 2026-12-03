import copy

from app.analysis import NEW_IN_V2, RULE_ALIASES, analyze
from app.comparison import compare_snapshots, resurrection_progress

BEFORE = {'a.py': b'def f():\n    pass\n\n\nclass C:\n    pass\n', 'b.py': b'x = 1 \n'}
AFTER = {'a.py': b'def f():\n    """Doc."""\n    pass\n\n\nclass C:\n    pass\n', 'b.py': b'x = 1 \n'}


def legacy(analysis: dict) -> dict:
    """Rewrite a ruleset 2 analysis into a ruleset 1 style snapshot."""
    old = copy.deepcopy(analysis)
    old['snapshot'].pop('ruleset_version')
    old['findings'] = [item for item in old['findings'] if item['rule_id'] not in NEW_IN_V2]
    for item in old['findings']:
        item['rule_id'] = RULE_ALIASES.get(item['rule_id'], item['rule_id'])
    return old


def sets(result: dict) -> tuple:
    changes = result['findings']
    ident = lambda item: (item['file'] or '', item['symbol_id'] or '', item['category'])  # noqa: E731
    return (sorted(ident(i['finding']) for i in changes['resolved']), sorted(ident(i['after']) for i in changes['persistent']), sorted(ident(i) for i in changes['new']))


def test_same_version_unchanged_by_default():
    before, after = analyze(BEFORE), analyze(AFTER)
    result = compare_snapshots(before, after)
    assert 'resurrection_progress' not in result
    assert 'non_comparable_rules' not in result['findings']
    assert result == compare_snapshots(before, after, include_progress=False)
    assert len(result['findings']['resolved']) == 1  # f's docstring finding


def test_legacy_vs_v2_matches_same_version_sets():
    old_before, old_after = legacy(analyze(BEFORE)), legacy(analyze(AFTER))
    same = compare_snapshots(old_before, old_after)
    mixed = compare_snapshots(old_before, analyze(AFTER))
    assert 'non_comparable_rules' not in same['findings']
    assert sets(mixed) == sets(same)
    assert mixed['score']['available'] is True
    assert mixed['findings']['non_comparable_rules'] == sorted(
        {i['rule_id'] for i in analyze(AFTER)['findings'] if i['rule_id'] in NEW_IN_V2})
    assert mixed['findings']['non_comparable_rules']
    reverse = compare_snapshots(analyze(BEFORE), old_after)
    assert sets(reverse) == sets(same)


def test_progress_formula_and_separation():
    before, after = analyze(BEFORE), analyze(AFTER)
    result = compare_snapshots(before, after, include_progress=True)
    progress = result['resurrection_progress']
    resolved, persistent = len(result['findings']['resolved']), len(result['findings']['persistent'])
    assert progress['status'] == 'measured'
    assert progress['percent'] == round(100 * resolved / (resolved + persistent), 2)
    assert progress['net_findings_delta'] == resolved - len(result['findings']['new'])
    assert result['score'] == compare_snapshots(before, after)['score']
    assert resurrection_progress(result['findings']) == progress


def test_progress_not_applicable_without_original_findings():
    progress = resurrection_progress({'available': True, 'resolved': [], 'persistent': [], 'new': [{}], 'unverifiable': []})
    assert progress['status'] == 'not_applicable' and progress['percent'] is None and progress['new_findings'] == 1


# ---------------------------------------------------------------------------------------------
# Task 3.9 extensions
# ---------------------------------------------------------------------------------------------
from pathlib import Path  # noqa: E402

from hypothesis import HealthCheck, given, settings, strategies as st  # noqa: E402

from app.repairs.deterministic import find_candidates  # noqa: E402

DEMO_ROOT = Path(__file__).resolve().parents[1] / 'demo'
CORE_KEYS = {'available', 'message', 'score', 'categories', 'metrics', 'findings', 'files', 'cycles', 'limitations'}
FINDING_KEYS = {'available', 'resolved', 'persistent', 'new', 'unverifiable', 'reason'}


def load(*parts: str) -> dict[str, bytes]:
    root = DEMO_ROOT.joinpath(*parts)
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob('*')) if p.is_file()}


def with_new_rule_flaws(files: dict[str, bytes]) -> dict[str, bytes]:
    """Add an unused import, trailing whitespace and no final newline to every .py file."""
    out = {}
    for path, data in files.items():
        if path.endswith('.py') and data.strip():
            data = b'import json as _unused_json\n' + data.rstrip(b'\r\n') + b'   '
        out[path] = data
    return out


def rule_keys(items: list[dict], getter) -> list[tuple]:
    out = []
    for entry in items:
        item = getter(entry)
        if item['rule_id'] in NEW_IN_V2:
            continue
        out.append((item['file'], RULE_ALIASES.get(item['rule_id'], item['rule_id']), item['symbol_id']))
    return sorted(out, key=repr)


def comparable_sets(result: dict) -> tuple:
    changes = result['findings']
    return (rule_keys(changes['resolved'], lambda e: e['finding']),
            rule_keys(changes['persistent'], lambda e: e['before']),
            rule_keys(changes['new'], lambda e: e))


class TestScoringCompatibility:
    def test_demo_repos_score_unchanged_by_new_rule_flaws(self) -> None:
        for files in (load('flawed_project'), load('resurrection', 'original'), load('resurrection', 'recovered')):
            base, flawed = analyze(files), analyze(with_new_rule_flaws(files))
            assert {i['rule_id'] for i in flawed['findings']} & NEW_IN_V2
            assert flawed['score']['value'] == base['score']['value']
            assert flawed['score']['components'] == base['score']['components']

    def test_repo_lacking_conditions_has_no_new_findings_and_same_score(self) -> None:
        files = {'README.md': b'x', 'requirements.txt': b'', 'test_a.py': b'"""T."""\n',
                 'a.py': b'"""M."""\n\n\ndef f():\n    """D."""\n    return 1\n'}
        result = analyze(files)
        assert not {i['rule_id'] for i in result['findings']} & NEW_IN_V2
        assert analyze(with_new_rule_flaws(files))['score'] == result['score']

    # Feature: resurrection-workshop, scoring compatibility
    @settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(module_doc=st.booleans(), unused=st.lists(st.sampled_from(['os', 'sys', 'json', 're']), unique=True, max_size=3),
           trailing=st.booleans(), final_newline=st.booleans(), eol=st.sampled_from(['\n', '\r\n']))
    def test_any_new_rule_flaw_leaves_score_unchanged(self, module_doc, unused, trailing, final_newline, eol) -> None:
        clean = '"""M."""\n\n\ndef f(a):\n    """D."""\n    return a\n'
        lines = (['"""M."""'] if module_doc else []) + [f'import {m}' for m in unused] + [
            '', '', 'def f(a):', '    """D."""', '    return a' + ('  ' if trailing else '')]
        flawed = eol.join(lines) + (eol if final_newline else '')
        extra = {'README.md': b'x', 'requirements.txt': b''}
        base = analyze({**extra, 'a.py': clean.encode()})
        other = analyze({**extra, 'a.py': flawed.encode()})
        assert other['score']['value'] == base['score']['value']
        assert other['score']['components'] == base['score']['components']


class TestHistoricalCompatibility:
    @staticmethod
    def pair(name: str) -> tuple[dict, dict]:
        if name == 'resurrection':
            return analyze(load('resurrection', 'original')), analyze(load('resurrection', 'recovered'))
        before = load('flawed_project')
        after = dict(before)
        after['README.md'] = after.get('README.md', b'') + b'\nUpdated\n'
        return analyze(before), analyze(after)

    def four_way(self, name: str) -> dict[str, dict]:
        b2, a2 = self.pair(name)
        b1, a1 = legacy(b2), legacy(a2)
        return {'v1v1': compare_snapshots(b1, a1), 'v2v2': compare_snapshots(b2, a2),
                'v1v2': compare_snapshots(b1, a2), 'v2v1': compare_snapshots(b2, a1)}

    def test_four_way_sets_and_score_identical(self) -> None:
        for name in ('resurrection', 'flawed'):
            results = self.four_way(name)
            reference = comparable_sets(results['v1v1'])
            assert any(reference), name
            for label, result in results.items():
                assert comparable_sets(result) == reference, (name, label)
                assert result['score']['available'] is True, (name, label)
                assert result['score']['delta'] == results['v1v1']['score']['delta'], (name, label)
                assert result['categories'] == results['v1v1']['categories'], (name, label)
                assert result['metrics'] == results['v1v1']['metrics'], (name, label)

    def test_v1_vs_v1_output_shape_is_pre_milestone(self) -> None:
        result = self.four_way('resurrection')['v1v1']
        assert set(result) == CORE_KEYS
        assert set(result['findings']) == FINDING_KEYS
        assert result['findings']['available'] is True and result['findings']['reason'] is None
        assert all(set(item) == {'finding', 'reason'} for item in result['findings']['resolved'])
        assert all(set(item) == {'before', 'after'} for item in result['findings']['persistent'])
        assert result['findings']['resolved'] or result['findings']['persistent']
        b2, a2 = self.pair('resurrection')
        assert result == compare_snapshots(legacy(b2), legacy(a2), include_progress=False)

    def test_new_only_rules_are_non_comparable_only_when_versions_differ(self) -> None:
        b2, a2 = self.pair('resurrection')
        results = self.four_way('resurrection')
        for label in ('v1v1', 'v2v2'):
            assert 'non_comparable_rules' not in results[label]['findings'], label
        expected = sorted({i['rule_id'] for i in b2['findings'] + a2['findings'] if i['rule_id'] in NEW_IN_V2})
        assert expected
        for label in ('v1v2', 'v2v1'):
            changes = results[label]['findings']
            assert changes['non_comparable_rules'] == sorted({i['rule_id'] for i in (b2 if label == 'v2v1' else legacy(b2))['findings'] + (a2 if label == 'v1v2' else legacy(a2))['findings'] if i['rule_id'] in NEW_IN_V2})
            assert set(changes['non_comparable_rules']) <= NEW_IN_V2
            seen = ([e['finding'] for e in changes['resolved']] + [e['before'] for e in changes['persistent']]
                    + [e['after'] for e in changes['persistent']] + changes['new'] + [e['finding'] for e in changes['unverifiable']])
            assert not {i['rule_id'] for i in seen} & NEW_IN_V2
        v2v2 = results['v2v2']['findings']
        v2_seen = [e['finding'] for e in v2v2['resolved']] + [e['after'] for e in v2v2['persistent']] + v2v2['new']
        assert {i['rule_id'] for i in v2_seen} & NEW_IN_V2  # same version: new rules compared normally


def fnd(file: str | None, symbol: str = 'module', rule: str = 'docstring.missing_function', category: str = 'documentation') -> dict:
    return {'file': file, 'symbol_id': symbol, 'rule_id': rule, 'category': category}


def block(resolved=(), persistent=(), new=(), unverifiable=(), **extra) -> dict:
    return {'available': True, 'reason': None, 'resolved': list(resolved), 'persistent': list(persistent),
            'new': list(new), 'unverifiable': list(unverifiable), **extra}


class TestResurrectionProgress:
    def test_zero_original_findings_not_applicable(self) -> None:
        progress = resurrection_progress(block())
        assert progress['status'] == 'not_applicable' and progress['percent'] is None
        assert progress['resolved'] == progress['persistent'] == progress['new_findings'] == 0

    def test_all_resolved_is_100(self) -> None:
        progress = resurrection_progress(block(resolved=[{'finding': fnd('a.py', 'f'), 'reason': 'no_longer_reported'}] * 3))
        assert progress['status'] == 'measured' and progress['percent'] == 100

    def test_none_resolved_is_0(self) -> None:
        pair = {'before': fnd('a.py'), 'after': fnd('a.py')}
        progress = resurrection_progress(block(persistent=[pair, pair]))
        assert progress['status'] == 'measured' and progress['percent'] == 0

    def test_new_findings_reported_separately_without_reducing_percent(self) -> None:
        resolved = [{'finding': fnd('a.py'), 'reason': 'no_longer_reported'}]
        pair = {'before': fnd('b.py'), 'after': fnd('b.py')}
        without = resurrection_progress(block(resolved=resolved, persistent=[pair]))
        with_new = resurrection_progress(block(resolved=resolved, persistent=[pair], new=[fnd('c.py')] * 4))
        assert with_new['percent'] == without['percent'] == 50
        assert (with_new['new_findings'], with_new['net_findings_delta']) == (4, 1 - 4)

    def test_file_removal_counts_as_resolved_and_is_labelled(self) -> None:
        resolved = [{'finding': fnd('gone.py'), 'reason': 'file_removed'}, {'finding': fnd('a.py'), 'reason': 'no_longer_reported'}]
        progress = resurrection_progress(block(resolved=resolved, persistent=[{'before': fnd('b.py'), 'after': fnd('b.py')}]))
        assert progress['resolved'] == 2 and progress['file_removed'] == 1
        assert progress['percent'] == round(100 * 2 / 3, 2)

    def test_unverifiable_excluded_from_percent(self) -> None:
        unverifiable = [{'side': 'before', 'finding': fnd('bad.py'), 'reason': 'Recovered file could not be parsed'}] * 5
        resolved = [{'finding': fnd('a.py'), 'reason': 'no_longer_reported'}]
        progress = resurrection_progress(block(resolved=resolved, unverifiable=unverifiable))
        assert progress['unverifiable'] == 5 and progress['percent'] == 100 and progress['resolved'] == 1
        only = resurrection_progress(block(unverifiable=unverifiable))
        assert only['status'] == 'not_applicable' and only['unverifiable'] == 5

    def test_unavailable_findings_not_applicable(self) -> None:
        progress = resurrection_progress({'available': False, 'reason': 'Finding matching methods differ'})
        assert progress == {'available': False, 'status': 'not_applicable', 'reason': 'Finding matching methods differ'}

    def test_deterministic_and_does_not_mutate_input(self) -> None:
        findings = block(resolved=[{'finding': fnd('a.py'), 'reason': 'file_removed'}], new=[fnd('c.py')])
        snapshot = copy.deepcopy(findings)
        assert resurrection_progress(findings) == resurrection_progress(findings)
        assert findings == snapshot

    def test_api_field_names_match_design_table(self) -> None:
        measured = resurrection_progress(block(resolved=[{'finding': fnd('a.py'), 'reason': 'x'}]))
        assert {'percent', 'resolved', 'persistent', 'new_findings', 'net_findings_delta', 'status'} <= set(measured)
        before, after = analyze(BEFORE), analyze(AFTER)
        result = compare_snapshots(before, after, include_progress=True)
        assert 'resurrection_progress' in result and 'resurrection_progress' not in result['score']
        assert result['score'] == compare_snapshots(before, after)['score']
        assert {k: v for k, v in result.items() if k != 'resurrection_progress'} == compare_snapshots(before, after)


class TestProgressEndToEnd:
    SOURCE = b'import os\n\n\ndef f():\n    pass\n'

    def apply_all(self, files: dict[str, bytes], rules: set[str]) -> dict[str, bytes]:
        out = dict(files)
        for path in [p for p in files if p.endswith('.py')]:
            while True:
                findings = [f for f in analyze(out)['findings'] if f['rule_id'] in rules]
                cands = find_candidates(path, out[path], findings)
                if not cands:
                    break
                out[path] = cands[0].new_bytes
        return out

    def test_repair_progress_from_real_finding_sets(self) -> None:
        files = {'README.md': b'x', 'requirements.txt': b'', 'test_a.py': b'"""T."""\n', 'a.py': self.SOURCE}
        before = analyze(files)
        rules = {i['rule_id'] for i in before['findings']}
        assert {'docstring.missing_function', 'import.unused'} <= rules
        after_files = self.apply_all(files, {'docstring.missing_function', 'import.unused'})
        assert after_files['a.py'] != self.SOURCE
        after = analyze(after_files)
        result = compare_snapshots(before, after, include_progress=True)
        changes, progress = result['findings'], result['resurrection_progress']
        resolved_rules = {e['finding']['rule_id'] for e in changes['resolved']}
        assert {'docstring.missing_function', 'import.unused'} <= resolved_rules
        total = len(changes['resolved']) + len(changes['persistent'])
        assert progress['status'] == 'measured'
        assert (progress['resolved'], progress['persistent'], progress['new_findings']) == (len(changes['resolved']), len(changes['persistent']), len(changes['new']))
        assert progress['percent'] == round(100 * len(changes['resolved']) / total, 2)
        assert progress['net_findings_delta'] == len(changes['resolved']) - len(changes['new'])
        # Health Score moves only through the documentation component, which a function docstring affects.
        doc_resolved = resolved_rules & {'docstring.missing_function', 'docstring.missing_class'}
        assert doc_resolved
        assert result['score']['delta'] == round(after['score']['value'] - before['score']['value'], 6)
        assert result['score']['delta'] > 0
        for key, comp in result['categories'].items():
            assert (comp['delta'] != 0) == (key == 'documentation'), key
        # progress does not feed back into the score
        assert result['score'] == compare_snapshots(before, after)['score']

    def test_import_only_repair_leaves_score_unchanged(self) -> None:
        files = {'README.md': b'x', 'requirements.txt': b'', 'test_a.py': b'"""T."""\n', 'a.py': b'import os\n\n\ndef f():\n    """D."""\n'}
        before = analyze(files)
        after = analyze(self.apply_all(files, {'import.unused'}))
        result = compare_snapshots(before, after, include_progress=True)
        assert {e['finding']['rule_id'] for e in result['findings']['resolved']} == {'import.unused'}
        assert result['score']['delta'] == 0 and result['score']['status'] == 'unchanged'
        assert after['score'] == before['score']
        assert result['resurrection_progress']['resolved'] == 1
        assert result['resurrection_progress']['percent'] == round(100 / (1 + len(result['findings']['persistent'])), 2)
