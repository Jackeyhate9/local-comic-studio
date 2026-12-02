import copy
import hashlib
import json
from pathlib import Path
import pytest
from pydantic import ValidationError
from test_production import studio,prepare_page
from test_consistency import output_fixture
from test_layout import prepared,add_text
from services.api.production_schemas import Panel
from services.api.image_text import lettering
from services.api.providers import ComfyProvider,check_workflow
from services.api import font_library
from services.api.text_layout import inventory,font_info

SPEC=[{'text':'雨夜归书','placement':'书封下方，横排左到右，保留透视','typography':'小号黑色印刷宋体'}]


def test_explicit_text_policy_removes_conflicts_without_mutating_source(studio):
    c,p,story=studio;prod,_,person,style,asset,panel,raw=prepare_page(c,p,story)
    panel.update(image_text=SPEC,image_prompt='A book, no text, no lettering.',negative_prompt='text, letters, watermark, extra fingers, speech bubbles')
    style={'negative_constraints':'无文字、水印、畸形手指'};old=copy.deepcopy(style)
    base,negative,clean,rules=lettering(panel,style)
    assert 'no text' not in base and 'no lettering' not in base
    assert negative=='watermark, extra fingers, speech bubbles'
    assert clean['negative_constraints']=='水印, 畸形手指' and style==old
    assert '雨夜归书' in rules and 'Dialogue is added separately' in rules
    assert Panel.model_validate(panel).image_text[0].text=='雨夜归书'
    for invalid in [[dict(SPEC[0],text='字'*33)],SPEC*9]:
        with pytest.raises(ValidationError):Panel.model_validate(dict(panel,image_text=invalid))
    default=lettering(dict(panel,image_text=[]),style)
    assert 'No text' in default[3] and default[1]==panel['negative_prompt']


def test_minimax_adapter_uses_native_reference_labels_and_ports(studio):
    c,_,_=studio;w=c.app.state.production.workflow('minimax-local')
    check_workflow(w['graph'],w['mapping'])
    graph=ComfyProvider.compile(w['graph'],w['mapping'],['a.png','b.png'],'Edit <image_1>, compare <image_2>. 雨夜归书','watermark',76203,'local_comic_studio/test')
    inputs=graph['7']['inputs']
    assert '<Picture 1>' in inputs['prompt'] and '<Picture 2>' in inputs['prompt']
    assert 'negative_prompt' not in inputs and 'resolution' not in inputs
    assert inputs['images.image_2']==['ref_1',0]
    assert w['graph']['4']['inputs']['image']!='a.png'


def test_review_is_bound_to_output_and_requires_exact_manual_transcription(studio):
    c,p,story=studio;prod,asset=output_fixture(c,p,story)
    with prod.store.db() as db:
        metadata=json.loads(db.execute("SELECT metadata FROM panel_outputs WHERE id='output-test'").fetchone()[0])
        metadata['inputs']['panel']['data']['image_text']=SPEC
        db.execute("UPDATE panel_outputs SET metadata=?,adopted=0 WHERE id='output-test'",(json.dumps(metadata),))
    assert c.post('/api/production/outputs/output-test/adopt',json={}).status_code==409
    body={'decision':'accept','observed':['雨夜旧书'],'preservation_confirmed':True}
    url='/api/production/outputs/output-test/image-text-review'
    assert c.post(url,json=body).status_code==422
    body.update(observed=['雨夜归书'],preservation_confirmed=False)
    assert c.post(url,json=body).status_code==422
    body['preservation_confirmed']=True
    assert c.post(url,json=body).status_code==200
    assert c.post('/api/production/outputs/output-test/adopt',json={}).status_code==200
    assert c.post(url,json=dict(body,decision='reject',note='字形有误')).status_code==200
    assert c.post('/api/production/outputs/output-test/adopt',json={}).status_code==409
    state=c.get(f'/api/production/projects/{p}/state').json()
    assert state['outputs'][0]['image_text_review']['decision']=='reject'
    assert c.post('/api/production/outputs/missing/image-text-review',json=body).status_code==404


def test_font_download_validation_cache_and_context_isolation(studio,monkeypatch,tmp_path):
    c,p,story=studio
    raw=font_info(inventory()[0]['id'])['path'].read_bytes()
    async def fake(client,url,limit):return b'SIL OPEN FONT LICENSE test fixture' if url.endswith('OFL.txt') else raw
    monkeypatch.setattr(font_library,'fetch_font_bytes',fake)
    assert c.post('/api/layout/fonts/download',json={'catalog_id':'https://evil.invalid/font.ttf'}).status_code==422
    result=c.post('/api/layout/fonts/download',json={'catalog_id':'zcool-xiaowei'})
    assert result.status_code==200,result.text
    ident=result.json()['font']['id'];root=c.app.state.store.root/'fonts'
    assert (root/(ident+'.ttf')).read_bytes()==raw and (root/(ident+'.OFL.txt')).is_file()
    assert c.get('/api/layout/fonts/catalog').json()['fonts'][0]['installed_ids']==[ident]
    with font_library.font_context(root):assert font_info(ident)['sha256']==hashlib.sha256(raw).hexdigest()
    with font_library.font_context(tmp_path/'elsewhere'):
        with pytest.raises(ValueError):font_info(ident)
    (root/(ident+'.ttf')).write_bytes(b'broken')
    assert not any(f['id']==ident for f in c.get('/api/layout/fonts').json()['fonts'])


def test_font_download_failure_keeps_existing_inventory(studio,monkeypatch):
    c,p,story=studio;before=c.get('/api/layout/fonts').json()['fonts']
    async def fail(*args):raise OSError('offline test')
    monkeypatch.setattr(font_library,'fetch_font_bytes',fail)
    assert c.post('/api/layout/fonts/download',json={'catalog_id':'zcool-kuaile'}).status_code==422
    assert c.get('/api/layout/fonts').json()['fonts']==before
    assert not (c.app.state.store.root/'fonts').exists()


def test_project_font_sync_is_atomic_preserves_sizes_and_sets_default(studio):
    c,p,story=studio;prod,first=prepared(c,p,story);first=add_text(c,first,text='你好。')
    second=c.post('/api/layout/compositions/'+first['id']+'/duplicate?expected_revision='+str(first['revision']),json={}).json()
    selected=inventory()[1]
    revisions={v['id']:v['revision'] for v in [first,second]}
    endpoint=f'/api/layout/projects/{p}/dialogue-font'
    body={'font_id':selected['id'],'expected_revisions':revisions}
    assert c.post(endpoint,json=dict(body,expected_revisions={})).status_code==409
    assert c.post(endpoint,json=body).status_code==200
    assert c.get(f'/api/layout/projects/{p}/pages').json()['default_dialogue_font']==selected['id']
    for old in [first,second]:
        new=c.get('/api/layout/compositions/'+old['id']).json()
        assert new['revision']==old['revision']+1
        assert new['data']['balloons'][0]['font_id']==selected['id']
        assert new['data']['balloons'][0]['font_size']==old['data']['balloons'][0]['font_size']
        assert all(not f['face_checked'] for f in new['data']['frames'])
    assert c.post(endpoint,json=body).status_code==409
    # New pages use project default without changing the model/story source.
    panel=prod.item('panel-1');panel['data']['dialogue']=[{'speaker_id':panel['data']['characters'][0],'text':'你好。','kind':'speech'}]
    prod.store.write('panel',p,panel['data'],panel['id'],panel['revision'])
    new=c.post('/api/layout/pages/page-test/compositions',json={}).json()
    assert new['data']['balloons'][0]['font_id']==selected['id']


def test_font_sync_rejects_locked_pages_without_partial_update(studio):
    c,p,story=studio;prod,first=prepared(c,p,story);first=add_text(c,first,text='你好。')
    second=c.post('/api/layout/compositions/'+first['id']+'/duplicate?expected_revision='+str(first['revision']),json={}).json()
    c.post('/api/entities/'+second['id']+'/lock',json={'expected_revision':second['revision'],'locked':True})
    body={'font_id':inventory()[1]['id'],'expected_revisions':{d['id']:d['revision'] for d in [first,second]}}
    assert c.post(f'/api/layout/projects/{p}/dialogue-font',json=body).status_code==409
    assert c.get('/api/layout/compositions/'+first['id']).json()==first


def test_scene_edit_source_is_versioned_and_limited_to_current_panel(studio):
    c,p,story=studio;prod,doc=prepared(c,p,story)
    with prod.store.db() as db:db.execute("UPDATE panel_outputs SET adopted=0 WHERE id='output-test'")
    panel=prod.item('panel-1');before=prod.item('panel-2')
    update=c.put('/api/production/documents/panel-1',json={'expected_revision':panel['revision'],'data':dict(panel['data'],image_text=SPEC)})
    assert update.status_code==200
    style=c.get(f'/api/projects/{p}/entities/style').json()[0]['id']
    body={'expected_revision':update.json()['revision'],'style_id':style,'edit_output_id':'output-test','bypass':True}
    result=c.post('/api/production/panels/panel-1/generate',json=body)
    assert result.status_code==200,result.text
    with prod.store.db() as db:payload=json.loads(db.execute('SELECT input FROM jobs WHERE id=?',(result.json()['id'],)).fetchone()[0])
    assert payload['edit_output_id']=='output-test' and payload['references'][0]['kind']=='scene_edit'
    assert 'Edit <image_1>' in payload['condition_prompt']
    assert c.post('/api/production/panels/panel-1/generate',json=dict(body,edit_output_id='output-two')).status_code==422
    assert prod.item('panel-2')==before


def test_font_download_uses_only_official_fallback_on_timeout(monkeypatch):
    import asyncio,httpx
    urls=[]
    async def fake(client,url,limit):
        urls.append(url)
        if url.startswith(font_library.BASE):raise httpx.ReadTimeout('')
        return b'official-file-content'
    monkeypatch.setattr(font_library,'fetch_font_bytes',fake)
    result=asyncio.run(font_library.fetch_registered_file(None,'zcoolkuaile','ZCOOLKuaiLe-Regular.ttf',1024))
    assert result==b'official-file-content' and len(urls)==2
    assert urls[1].startswith('https://api.github.com/repos/google/fonts/contents/ofl/')


def test_font_timeout_has_actionable_nonempty_error(studio,monkeypatch):
    import httpx
    c,_,_=studio
    async def fail(*args):raise httpx.ReadTimeout('')
    monkeypatch.setattr(font_library,'fetch_font_bytes',fail)
    response=c.post('/api/layout/fonts/download',json={'catalog_id':'zcool-kuaile'})
    assert response.status_code==422 and '超时' in response.json()['detail']
