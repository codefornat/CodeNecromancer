import copy

import pytest
from fastapi.testclient import TestClient

from app import storage
from app.analysis import analyze
from app.comparison import compare_snapshots
from app.config import settings
from app.main import app
from tests.test_phase2a import archive_bytes


def test_identical_and_deterministic():
    snapshot = analyze({'a.py': b'def f():\n    pass\n'})
    compared = compare_snapshots(snapshot, copy.deepcopy(snapshot))
    assert compared == compare_snapshots(snapshot, snapshot)
    assert compared['score']['delta'] == 0
    assert len(compared['findings']['persistent']) == len(snapshot['findings'])
    assert compared['findings']['resolved'] == compared['findings']['new'] == []
    assert compared['files']['unchanged'] == ['a.py']


def test_line_changes_and_repeated_findings():
    source = b'class A:\n    def run(self):\n        pass\n\nclass B:\n    def run(self):\n        pass\n'
    before = analyze({'a.py': source})
    after = analyze({'a.py': b'\n\n' + source})
    result = compare_snapshots(before, after)
    assert len(result['findings']['persistent']) == len(before['findings'])
    assert not result['findings']['resolved'] and not result['findings']['new']
    documented = source.replace(b'class A:\n', b'class A:\n    """A class."""\n')
    changed = compare_snapshots(before, analyze({'a.py': documented}))
    assert len(changed['findings']['resolved']) == 1
    assert changed['findings']['resolved'][0]['finding']['explanation'] == 'A has no docstring'
    assert len(changed['findings']['persistent']) == len(before['findings']) - 1


def test_duplicate_identical_scopes_are_not_collapsed():
    before = analyze({'a.py': b'"""M."""\ndef same():\n    pass\ndef same():\n    pass\n'})
    after = analyze({'a.py': b'"""M."""\n\n\ndef same():\n    """Documented."""\n    pass\ndef same():\n    pass\n'})
    changes = compare_snapshots(before, after)['findings']
    assert len([item for item in changes['persistent'] if item['after']['file'] == 'a.py']) == 1
    assert len([item for item in changes['resolved'] if item['finding']['file'] == 'a.py']) == 1


def test_changing_complexity_value_keeps_finding_identity():
    def source(branches):
        return ('def f(x):\n' + ''.join(f'    if x == {i}:\n        return {i}\n' for i in range(branches)) + '    return None\n').encode()
    result = compare_snapshots(analyze({'a.py': source(12)}), analyze({'a.py': source(11)}))
    persistent = [item for item in result['findings']['persistent'] if item['after']['category'] == 'complexity']
    assert len(persistent) == 1
    assert persistent[0]['before']['explanation'] != persistent[0]['after']['explanation']
    assert not result['findings']['new']


def test_resolved_new_and_file_changes():
    before = analyze({'a.py': b'def f(:', 'removed.py': b'pass', 'same.py': b'pass'})
    after = analyze({'a.py': b'def f():\n    pass\n', 'added.py': b'pass', 'same.py': b'pass'})
    result = compare_snapshots(before, after)
    assert result['files']['added'] == ['added.py']
    assert result['files']['removed'] == ['removed.py']
    assert result['files']['modified'] == ['a.py']
    assert result['files']['unchanged'] == ['same.py']
    assert any(item['finding']['category'] == 'syntax' for item in result['findings']['resolved'])
    assert any(item['side'] == 'after' for item in result['findings']['unverifiable'])
    new = compare_snapshots(analyze({'a.py': b'pass'}), analyze({'a.py': b'pass', 'b.py': b'def undocumented():\n    pass\n'}))
    assert any(item['file'] == 'b.py' for item in new['findings']['new'])


def test_parse_failure_does_not_claim_docstring_resolution():
    before = analyze({'a.py': b'def f():\n    pass\n'})
    after = analyze({'a.py': b'def f(:'})
    result = compare_snapshots(before, after)
    assert any(item['finding']['category'] == 'documentation' for item in result['findings']['unverifiable'])
    assert not any(item['finding']['file'] == 'a.py' for item in result['findings']['resolved'])


def test_score_compatibility_and_optional_architecture():
    before = analyze({'a.py': b'pass'})
    after = analyze({'a.py': b'def f():\n    """Doc."""\n    pass\n'})
    changed = compare_snapshots(before, after)
    assert not changed['score']['available']  # Different applicable weights.
    assert changed['score']['delta'] is None
    altered = copy.deepcopy(before)
    altered['snapshot']['scoring_method'] = 'future-method'
    assert compare_snapshots(before, altered)['categories']['syntax']['available'] is False
    changed_weights = copy.deepcopy(before)
    changed_weights['score']['weights']['syntax'] = 10
    assert not compare_snapshots(before, changed_weights)['score']['available']
    old_arch = copy.deepcopy(before)
    old_arch.pop('architecture')
    assert compare_snapshots(before, old_arch)['metrics']['circular_dependencies']['available'] is False
    other_hash = copy.deepcopy(before)
    other_hash['snapshot']['hash_method'] = 'future-hash'
    assert compare_snapshots(before, other_hash)['files']['available'] is False


def test_legacy_requests_reimport():
    snapshot = analyze({'a.py': b'pass'})
    legacy = copy.deepcopy(snapshot)
    legacy.pop('snapshot')
    result = compare_snapshots(legacy, snapshot)
    assert not result['available'] and 'Reimport' in result['message']


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, 'database_path', str(tmp_path / 'projects.sqlite3'))
    with TestClient(app) as test_client:
        yield test_client


def upload(client, files, name='Original'):
    response = client.post(f'/api/projects?name={name}', content=archive_bytes(files), headers={'Content-Type': 'application/zip'})
    assert response.status_code == 201
    return response.json()


def test_version_persistence_and_existing_contracts(client):
    original = upload(client, {'a.py': b'def f():\n    pass\n'})
    original_analysis = client.get(f"/api/projects/{original['id']}/analysis").json()
    version = client.post(f"/api/projects/{original['id']}/versions?name=Recovered", content=archive_bytes({'a.py': b'def f():\n    """Doc."""\n    pass\n'}), headers={'Content-Type': 'application/zip'})
    assert version.status_code == 201
    recovered = version.json()
    assert recovered['parent_id'] == recovered['root_id'] == original['id']
    assert client.get(f"/api/projects/{original['id']}/analysis").json() == original_analysis
    history = client.get(f"/api/projects/{recovered['id']}/versions").json()
    assert [item['id'] for item in history['versions']] == [original['id'], recovered['id']]
    url = f"/api/projects/{original['id']}/comparisons/{recovered['id']}"
    assert client.get(url).json() == client.get(url).json()
    assert client.get(url).json()['comparison']['score']['delta'] > 0
    assert storage.get_project(recovered['id'])['analysis']['snapshot']['file_hashes']
    unrelated = upload(client, {'other.py': b'pass'})
    assert client.get(f"/api/projects/{original['id']}/comparisons/{unrelated['id']}").status_code == 409
    assert client.get('/api/projects/missing/versions').status_code == 404
    assert client.delete(f"/api/projects/{original['id']}").status_code == 204
    assert client.get(f"/api/projects/{recovered['id']}/analysis").status_code == 200


def test_unsafe_and_legacy_uploads(client, monkeypatch):
    original = upload(client, {'a.py': b'pass'})
    url = f"/api/projects/{original['id']}/versions?name=Recovered"
    unsafe = client.post(url, content=archive_bytes({'../escape.py': b'pass'}), headers={'Content-Type': 'application/zip'})
    assert unsafe.status_code == 400
    assert client.post(url, content=b'bad', headers={'Content-Type': 'text/plain'}).status_code == 415
    monkeypatch.setattr(settings, 'max_compressed_bytes', 5)
    assert client.post(url, content=b'x' * 6, headers={'Content-Type': 'application/zip'}).status_code == 413
    assert len(client.get(f"/api/projects/{original['id']}/versions").json()['versions']) == 1
    legacy_analysis = analyze({'a.py': b'pass'})
    legacy_analysis.pop('snapshot')
    legacy = storage.create_project('Legacy', legacy_analysis)
    response = client.post(f"/api/projects/{legacy['id']}/versions?name=New", content=b'anything', headers={'Content-Type': 'application/zip'})
    assert response.status_code == 409 and 'Reimport' in response.json()['detail']
    comparison = client.get(f"/api/projects/{legacy['id']}/comparisons/{legacy['id']}")
    assert comparison.json()['comparison']['available'] is False
    assert client.get(f"/api/projects/{legacy['id']}/comparisons/{legacy['id']}/report").status_code == 409


def test_exports_do_not_expose_private_source_or_identifiers(client):
    original = upload(client, {'secret_TOKEN.py': b'def private_symbol():\n    return "private-source-token"\n'}, name='PrivateRepository')
    url = f"/api/projects/{original['id']}/comparisons/{original['id']}/report"
    for format in ('json', 'markdown'):
        response = client.get(f'{url}?format={format}')
        assert response.status_code == 200
        for private in ('secret_TOKEN', 'private_symbol', 'private-source-token', 'PrivateRepository', 'file_hashes', 'symbol_id'):
            assert private not in response.text
        assert 'attachment' in response.headers['content-disposition']
        assert 'File 001' in response.text
    assert client.get(f'{url}?format=html').status_code == 422


def test_full_demo_workflow(client):
    response = client.post('/api/demo/resurrection')
    assert response.status_code == 201
    result = response.json()
    data = result['comparison']
    assert data['score']['available'] and data['score']['delta'] > 0
    assert data['metrics']['syntax_errors']['delta'] < 0
    assert data['metrics']['complexity_max']['delta'] < 0
    assert data['categories']['documentation']['delta'] > 0
    assert data['metrics']['circular_dependencies']['delta'] < 0
    history = client.get(f"/api/projects/{result['original']['id']}/versions").json()
    assert len(history['versions']) == 2
    for id in (result['original']['id'], result['recovered']['id']):
        assert storage.get_project(id)['analysis']['snapshot']['file_hashes']
