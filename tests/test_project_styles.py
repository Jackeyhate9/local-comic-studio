import asyncio
import json
import pytest
import io
from PIL import Image
from fastapi import HTTPException
from test_production import studio,prepare_page
from test_layout import prepared,queue_export


def bind(c,p,key='bw-manga-90',revision=0):
    result=c.put(f'/api/styles/projects/{p}/binding',json={'catalog_id':key,'expected_revision':revision})
    assert result.status_code==200,result.text
    return result.json()['binding']


def test_era_search_and_real_preview_only(studio):
    c,p,story=studio
    all=c.get('/api/styles/catalog').json();assert all['total']==22
    assert len(all['eras'])==8 and all['entries']
    result=c.get('/api/styles/catalog',params={'q':'黑白','era':'1990s'}).json()
    assert [v['id'] for v in result['entries']]==['bw-manga-90']
    assert c.get('/api/styles/catalog',params={'q':'watercolor','era':'2010s'}).json()['entries'][0]['id']=='watercolor-10'
    assert not c.get('/api/styles/catalog',params={'q':'does-not-exist'}).json()['entries']
    assert c.get('/api/styles/catalog',params={'era':'unknown'}).status_code==422
    assert c.get('/api/styles/catalog/not-a-style/preview').status_code==404


def test_binding_is_immutable_versioned_project_scoped_and_reusable(studio):
    c,p,story=studio;first=bind(c,p)
    assert first['profile_sha256'] and first['era']=='1990s'
    style=c.app.state.store.get(first['style_id']);assert style['locked']
    assert c.put('/api/entities/'+style['id'],json={'expected_revision':style['revision'],'data':dict(style['data'],texture='changed')}).status_code==409
    assert c.post('/api/entities/'+style['id']+'/lock',json={'expected_revision':style['revision'],'locked':False}).status_code==409
    assert c.put(f'/api/styles/projects/{p}/binding',json={'catalog_id':'webtoon-10','expected_revision':0}).status_code==409
    second=bind(c,p,'watercolor-10',1);third=bind(c,p,'bw-manga-90',2)
    assert third['style_id']==first['style_id'] and second['style_id']!=first['style_id']
    other=c.post('/api/projects',json={'data':{'name':'别的项目'}}).json()['id']
    assert c.put(f'/api/styles/projects/{other}/binding',json={'existing_style_id':first['style_id'],'expected_revision':0}).status_code==404
    assert c.get(f'/api/styles/projects/{p}/binding').json()['binding']['revision']==3


def test_generation_requires_pinned_style_even_when_confirmations_bypassed(studio):
    c,p,story=studio;prod,a,person,style,asset,panel,raw=prepare_page(c,p,story)
    fixed=bind(c,p)
    request={'expected_revision':1,'style_id':style['id'],'asset_ids':[asset],'bypass':True}
    assert c.post('/api/production/panels/panel-1/generate',json=request).status_code==409
    request['style_id']=fixed['style_id']
    result=c.post('/api/production/panels/panel-1/generate',json=request);assert result.status_code==200
    with prod.store.db() as db:row=dict(db.execute('SELECT * FROM jobs WHERE id=?',(result.json()['id'],)).fetchone())
    payload=json.loads(row['input']);assert payload['style_binding']==fixed
    bind(c,p,'watercolor-10',1)
    with pytest.raises(ValueError,match='画风已切换'):asyncio.run(prod.image(row,payload,{}))
    assert not c.get(f'/api/production/projects/{p}/state').json()['outputs']


def test_mixed_style_cannot_be_adopted_or_exported_but_originals_remain(studio):
    c,p,story=studio;prod,doc=prepared(c,p,story)
    state=c.get(f'/api/production/projects/{p}/state').json();original=state['outputs'][0];profile=original['metadata']['inputs']['style']
    fixed=bind(c,p)
    assert c.post('/api/production/outputs/'+original['id']+'/adopt',json={}).status_code==409
    result=c.post(f'/api/layout/projects/{p}/exports',json={'selections':[{'id':doc['id'],'revision':doc['revision']}],'format':'png','dpi':72})
    assert result.status_code==422 and '画风' in result.text
    assert c.get(f'/api/styles/projects/{p}/binding').json()['outdated_adopted']==2
    switch=c.put(f'/api/styles/projects/{p}/binding',json={'existing_style_id':profile['id'],'expected_revision':1});assert switch.status_code==200
    assert c.post('/api/production/outputs/'+original['id']+'/adopt',json={}).status_code==200
    doc=c.put('/api/layout/compositions/'+doc['id'],json={'expected_revision':doc['revision'],'data':dict(doc['data'],warnings_acknowledged=True)}).json()
    assert queue_export(c,p,doc)
    assert prod.item('panel-1')['revision']==1


def test_binding_detects_profile_tampering_and_can_be_repaired(studio):
    c,p,story=studio;first=bind(c,p)
    with c.app.state.store.db() as db:db.execute("UPDATE entities SET data=json_set(data,'$.texture','tampered') WHERE id=?",(first['style_id'],))
    status=c.get(f'/api/styles/projects/{p}/binding').json();assert not status['valid']
    fixed=bind(c,p,'bw-manga-90',1);assert fixed['style_id']!=first['style_id']
    assert c.get(f'/api/styles/projects/{p}/binding').json()['valid']


def test_monochrome_palette_check_is_narrow_and_blocks_color(studio):
    from services.api.project_styles import palette_check
    c,p,_=studio;binding=bind(c,p)
    def raw(color):
        buffer=io.BytesIO();Image.new('RGB',(64,64),color).save(buffer,format='PNG');return buffer.getvalue()
    assert palette_check(raw('gray'),binding)['status']=='pass'
    result=palette_check(raw('teal'),binding);assert result['status']=='fail' and result['color_fraction']==1
    assert palette_check(raw('teal'),None)['status']=='unknown'
    assert binding['reference_policy']['identity_grayscale'] is True


def test_preflight_read_error_retry_never_repeats_uncertain_submission():
    import httpx
    from services.api.scheduler import classify
    assert classify(httpx.ReadError(''),'image',{})==('transport',True)
    assert classify(httpx.ReadError(''),'image',{'stage':'submitting'})==('submission_uncertain',False)


def test_monochrome_description_removes_conflicting_colors():
    from services.api.project_styles import monochrome_description
    assert monochrome_description('teal coat, RED strap, warm yellow lamp 青绿色外套')=='gray coat, gray strap, gray lamp 灰色外套'


def test_export_rechecks_native_text_review_on_historical_candidate(studio):
    c,p,story=studio;prod,doc=prepared(c,p,story)
    state=c.get(f'/api/production/projects/{p}/state').json();o=state['outputs'][0];meta=o['metadata'];meta['inputs']['panel']={'data':{'image_text':[{'text':'雨夜归书','placement':'book','typography':''}]}}
    with prod.store.db() as db:
        db.execute('UPDATE panel_outputs SET metadata=?,adopted=0 WHERE id=?',(json.dumps(meta),o['id']))
    doc=c.put('/api/layout/compositions/'+doc['id'],json={'expected_revision':doc['revision'],'data':dict(doc['data'],warnings_acknowledged=True)}).json()
    body={'selections':[{'id':doc['id'],'revision':doc['revision']}],'format':'png','dpi':72}
    assert c.post(f'/api/layout/projects/{p}/exports',json=body).status_code==422
    assert c.post('/api/production/outputs/'+o['id']+'/image-text-review',json={'decision':'accept','observed':['雨夜归书'],'preservation_confirmed':True}).status_code==200
    result=c.post(f'/api/layout/projects/{p}/exports',json=body)
    assert result.status_code==200,result.text
    assert c.post('/api/production/outputs/'+o['id']+'/image-text-review',json={'decision':'reject','observed':['雨夜归书']}).status_code==200
    assert c.post(f'/api/layout/projects/{p}/exports',json=body).status_code==422
