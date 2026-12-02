import io
import json
from concurrent.futures import ThreadPoolExecutor
from docx import Document
from fastapi.testclient import TestClient
from PIL import Image
import pytest
from services.api.main import create_app
from services.api.store import Store, now


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path, worker_enabled=False)) as c:
        yield c


def project(c):
    r = c.post('/api/projects', json={'data': {'name': '雨夜书店'}})
    assert r.status_code == 200, r.text
    return r.json()


def create(c, p, kind, data):
    r = c.post(f'/api/projects/{p}/entities/{kind}', json={'data': data})
    assert r.status_code == 200, r.text
    return r.json()


def test_project_presets_and_persistence(client, tmp_path):
    p = project(client)
    assert len(client.get(f"/api/projects/{p['id']}/entities/style").json()) == 7
    assert Store(tmp_path).get(p['id'])['data']['name'] == '雨夜书店'


def test_schema_and_whitespace(client):
    assert client.post('/api/projects', json={'data': {'name': '   '}}).status_code == 422
    assert client.post('/api/projects', json={'data': {'name': 'x', 'unknown': True}}).status_code == 422
    assert client.get('/api/schema/character').json()['additionalProperties'] is False


def test_revisions_conflict_and_lock(client):
    p = project(client)['id']
    c = create(client, p, 'character', {'name': '林夏'})
    path = '/api/entities/' + c['id']
    r = client.put(path, json={'data': {'name': '林夏', 'hairstyle': '短发'}, 'expected_revision': 1})
    assert r.json()['revision'] == 2
    assert client.put(path, json={'data': {'name': '覆盖'}, 'expected_revision': 1}).status_code == 409
    r = client.post(path+'/lock', json={'expected_revision': 2, 'locked': True})
    assert r.json()['locked'] is True
    assert client.put(path, json={'data': {'name': '覆盖'}, 'expected_revision': 3}).status_code == 409
    assert len(client.get(path+'/revisions').json()) == 3


def test_outfit_and_relation_scope(client):
    p, p2 = project(client)['id'], project(client)['id']
    c = create(client, p, 'character', {'name': '甲'})
    c2 = create(client, p2, 'character', {'name': '乙'})
    assert client.post(f'/api/projects/{p}/entities/outfit', json={'data': {'name': '制服', 'character_id': c2['id']}}).status_code == 404
    assert client.post(f'/api/projects/{p}/entities/relation', json={'data': {'source_id': c['id'], 'target_id': c['id'], 'description': '朋友'}}).status_code == 422
    create(client, p, 'outfit', {'name': '制服', 'character_id': c['id'], 'clothing': '蓝色'})
    assert client.get(f'/api/projects/{p}/entities/character').json()[0]['data']['hairstyle'] == ''


def test_import_encoding_and_docx(client):
    p = project(client)['id']
    for encoding in ['utf-8-sig', 'gb18030']:
        r = client.post(f'/api/projects/{p}/import-story', files={'file': ('中文.txt', '她走进书店。'.encode(encoding))})
        assert r.status_code == 200
        assert r.json()['data']['text'] == '她走进书店。'
    doc = Document(); doc.add_paragraph('雨声渐近。')
    out = io.BytesIO(); doc.save(out)
    r = client.post(f'/api/projects/{p}/import-story', files={'file': ('story.docx', out.getvalue())})
    assert r.json()['data']['text'] == '雨声渐近。'
    assert client.post(f'/api/projects/{p}/import-story', files={'file': ('bad.docx', b'not a zip')}).status_code == 422
    assert client.post(f'/api/projects/{p}/import-story', files={'file': ('bad.exe', b'hello')}).status_code == 422


def test_assets_validation_and_path_safety(client):
    p = project(client)['id']; c = create(client, p, 'character', {'name': '林夏'})
    path = '/api/entities/' + c['id'] + '/assets'
    assert client.post(path, files={'file': ('bad.png', b'<script>bad</script>')}).status_code == 422
    buf = io.BytesIO(); Image.new('RGB', (20, 30), 'white').save(buf, format='PNG')
    r = client.post(path, files={'file': ('../../escape.png', buf.getvalue())})
    assert r.status_code == 200
    asset = client.get(path).json()[0]
    assert '/' not in asset['filename'] and '..' not in asset['filename']
    assert client.get('/api/assets/' + r.json()['id']).headers['content-type'] == 'image/png'
    assert asset['entity_revision'] == 2
    client.post('/api/entities/'+c['id']+'/lock', json={'expected_revision':2,'locked':True})
    assert client.post(path, files={'file': ('ref.png', buf.getvalue())}).status_code == 409


@pytest.mark.parametrize('url', ['https://example.com', 'http://192.168.1.2:8188', 'http://127.0.0.1@evil.test', 'http://localhost:8188/path', 'http://localhost:99999'])
def test_provider_address_boundary(client, url):
    assert client.put('/api/connections', json={'comfy_url': url}).status_code == 422


def test_origin_host_and_size_guard(client):
    assert client.post('/api/projects', json={'data':{'name':'x'}}, headers={'Origin':'https://evil.test'}).status_code == 403
    assert client.get('/api/projects', headers={'Host':'evil.test'}).status_code == 403
    assert client.post('/api/projects', content=b'{}', headers={'Content-Length':str(17*1024*1024)}).status_code == 413


def test_approval_invalidated_by_revision(client):
    p=project(client)['id']; story=create(client,p,'story',{'text':'原稿'})
    path=f"/api/projects/{p}/approve/{story['id']}"
    assert client.post(path+'?revision=1', json={}).status_code == 200
    client.put('/api/entities/'+story['id'],json={'data':{'text':'修改'},'expected_revision':1})
    assert client.post(path+'?revision=1', json={}).status_code == 409
    assert client.get(f'/api/projects/{p}/approvals').json()[0]['revision'] == 1


def test_job_cancel_retry_recovery(client,tmp_path):
    p=project(client)['id']
    assert client.post(f'/api/projects/{p}/probe', json={'text':'故事'}).status_code == 422
    client.put('/api/connections', json={'model':'test-model'})
    ident=client.post(f'/api/projects/{p}/probe',json={'text':'她打开门。'}).json()['id']
    assert client.post(f'/api/jobs/{ident}/cancel',json={}).json()['status']=='cancelled'
    assert client.post(f'/api/jobs/{ident}/retry',json={}).json()['status']=='queued'
    store=client.app.state.store
    with store.db() as db:
        db.execute("UPDATE jobs SET status='running' WHERE id=?",(ident,))
    Store(tmp_path)
    assert client.get(f'/api/projects/{p}/jobs').json()[0]['status']=='interrupted'


def test_parallel_edit_only_one_wins(client):
    p=project(client)['id']; c=create(client,p,'character',{'name':'甲'})
    def edit(n):
        return client.put('/api/entities/'+c['id'],json={'data':{'name':str(n)},'expected_revision':1}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(edit,[1,2]))
    assert sorted(results)==[200,409]


def test_event_websocket(client):
    p=project(client)['id'];client.put('/api/connections',json={'model':'test'})
    client.post(f'/api/projects/{p}/probe',json={'text':'hello'})
    with client.websocket_connect('/api/events?after=0',headers={'origin':'http://127.0.0.1:3000'}) as ws:
        assert ws.receive_json()['events'][0]['status']=='queued'


@pytest.mark.parametrize('valid', [True, False])
def test_worker_validates_model_output(tmp_path, monkeypatch, valid):
    import httpx
    import time
    from services.api.resources import Resources
    monkeypatch.setattr(Resources,'reason',staticmethod(lambda *args:None))
    original = httpx.AsyncClient
    def response(request):
        payload = json.loads(request.content)
        assert payload['format']['additionalProperties'] is False
        assert payload['options']['num_ctx'] == 8192
        result = {'schema_version':'1','summary':'摘要','character_names':['甲']} if valid else {'summary':'缺少必填字段'}
        return httpx.Response(200, json={'response':json.dumps(result)})
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kwargs: original(transport=httpx.MockTransport(response), **kwargs))
    with TestClient(create_app(tmp_path)) as c:
        p=project(c)['id'];c.put('/api/connections',json={'model':'unit-test-model'})
        c.post(f'/api/projects/{p}/probe',json={'text':'甲走进书店。'})
        for _ in range(100):
            job=c.get(f'/api/projects/{p}/jobs').json()[0]
            if job['status'] in ('succeeded','failed'):
                break
            time.sleep(.02)
        assert job['status']==('succeeded' if valid else 'failed')
        assert json.loads(job['input'])['prompt_template_version']=='probe-1'
