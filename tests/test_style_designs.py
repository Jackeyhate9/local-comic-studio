"""Contract tests use synthetic pixels, never as real visual-quality evidence."""
import hashlib,io,json,uuid
import pytest
import asyncio
from PIL import Image
from test_production import studio,prepare_page
from services.api.style_designs import canvas,shift_references

def setup(c,p,story):
    prod,a,person,old,asset,panel,raw=prepare_page(c,p,story)
    bound=c.put(f'/api/styles/projects/{p}/binding',json={'catalog_id':'minimal-daily-v1','expected_revision':0,'color_mode':'monochrome'}).json()['binding']
    return prod,prod.item(person['id']),bound,asset

def draft(c,p,prod,char):
    response=c.post(f'/api/styles/projects/{p}/character-designs',json={'character_id':char['id'],'expected_revision':char['revision']});assert response.status_code==200,response.text
    jid=response.json()['id']
    with prod.store.db() as db:data=json.loads(db.execute('SELECT input FROM jobs WHERE id=?',(jid,)).fetchone()[0])
    return jid,data

def synthetic_output(prod,jid,data):
    aid=str(uuid.uuid4());im=Image.new('RGB',(200,200),'white');b=io.BytesIO();im.save(b,format='PNG');raw=b.getvalue();sha=hashlib.sha256(raw).hexdigest()
    (prod.store.root/'assets'/(aid+'.png')).write_bytes(raw)
    with prod.store.db() as db:
        db.execute('UPDATE jobs SET status=? WHERE id=?',('succeeded',jid))
        db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?)',(aid,data['panel']['id'],'generated',aid+'.png',sha,200,200,'now',1))
        db.execute('INSERT INTO panel_outputs VALUES(?,?,?,?,?,?,?,?)',(aid,data['panel']['id'],1,jid,aid,0,json.dumps({'inputs':data,'output_sha256':sha}),'now'))
    return aid,sha

def test_structural_library_has_distinct_person_independent_profiles(studio):
    c,p,story=studio;catalog=c.get('/api/styles/catalog',params={'family':'structural'}).json();rows=catalog['entries']
    assert len(rows)==6 and len({v['profile']['character_rendering'] for v in rows})==6
    assert len({v['profile']['composition'] for v in rows})==6
    assert all(v['validation']['status'] in ('passed','not_bundled') for v in rows)
    for v in rows:
        assert c.get('/api/styles/catalog/'+v['id']+'/preview').status_code==(200 if v['preview_available'] else 404)
    assert all('bob' not in v['profile']['character_rendering'] and 'one adult woman' not in v['profile']['character_rendering'] for v in rows)
    assert len(c.get('/api/styles/catalog',params={'family':'legacy'}).json()['entries'])==16
    assert c.get('/api/styles/catalog',params={'family':'structural','era':'1950s'}).json()['entries']
    assert c.get('/api/styles/catalog',params={'family':'invalid'}).status_code==422

def test_draft_is_explicit_queued_and_never_replaces_original(studio):
    c,p,story=studio;prod,char,bound,asset=setup(c,p,story);before=prod.consistency.asset(asset)
    jid,data=draft(c,p,prod,char);again,_=draft(c,p,prod,char);assert again==jid
    assert data['design_request'] and not data['references'] and data['manual_adoption']
    assert prod.item(data['panel']['id'])['kind']=='character_design' and not prod.item('panel-1')['data'].get('design_request')
    assert c.post(f'/api/styles/projects/{p}/character-designs',json={'character_id':char['id'],'expected_revision':char['revision'],'seed':42}).status_code==409
    assert prod.consistency.asset(asset)['sha256']==before['sha256']
    req={'expected_revision':1,'style_id':bound['style_id'],'asset_ids':[asset],'bypass':True}
    assert c.post('/api/production/panels/panel-1/generate',json=req).status_code==409

def test_hash_bound_confirmation_installs_only_current_character_style(studio):
    c,p,story=studio;prod,char,bound,asset=setup(c,p,story);jid,data=draft(c,p,prod,char);oid,sha=synthetic_output(prod,jid,data)
    url=f'/api/styles/projects/{p}/character-designs/{oid}/confirm';body={'expected_revision':char['revision'],'output_sha256':sha,'checks':['identity','face','proportions','gesture']}
    assert c.post(url,json=body|{'checks':['face']}).status_code==422
    assert c.post(url,json=body|{'output_sha256':'0'*64}).status_code==409
    assert c.post(url,json=body|{'bbox':[0,0,.01,.01]}).status_code==422
    result=c.post(url,json=body);assert result.status_code==200,result.text;approved=result.json()
    assert oid not in [v['id'] for v in c.get(f'/api/production/projects/{p}/state').json()['outputs']]
    assert prod.item(char['id'])['revision']==char['revision']+1
    assert approved['asset_id']!=asset and prod.consistency.asset(approved['asset_id'])['entity_id']==char['id']
    assert c.post('/api/production/outputs/'+oid+'/adopt',json={}).status_code==422
    req={'expected_revision':1,'style_id':bound['style_id'],'asset_ids':[asset],'bypass':True}
    queued=c.post('/api/production/panels/panel-1/generate',json=req);assert queued.status_code==200,queued.text
    with prod.store.db() as db:request=json.loads(db.execute('SELECT input FROM jobs WHERE id=?',(queued.json()['id'],)).fetchone()[0])
    assert request['references'][0]['id']==approved['asset_id'] and request['requested_reference_ids']==[asset]
    # Current character changes invalidate new generation, not the archived design pixels.
    current=prod.item(char['id']);c.put('/api/entities/'+char['id'],json={'expected_revision':current['revision'],'data':current['data']|{'hairstyle':'changed'}})
    assert c.post('/api/production/panels/panel-1/generate',json=req).status_code==409

def test_stale_or_cross_project_design_cannot_be_confirmed(studio):
    c,p,story=studio;prod,char,bound,asset=setup(c,p,story);jid,data=draft(c,p,prod,char);oid,sha=synthetic_output(prod,jid,data)
    body={'expected_revision':char['revision'],'output_sha256':sha,'checks':['identity','face','proportions','gesture']}
    other=c.post('/api/projects',json={'data':{'name':'Other'}}).json()['id'];c.put(f'/api/styles/projects/{other}/binding',json={'catalog_id':'minimal-daily-v1','expected_revision':0})
    assert c.post(f'/api/styles/projects/{other}/character-designs/{oid}/confirm',json=body).status_code==404
    c.post(f'/api/projects/{p}/entities/outfit',json={'data':{'character_id':char['id'],'name':'New','clothing':'new clothes'}})
    assert c.post(f'/api/styles/projects/{p}/character-designs/{oid}/confirm',json=body).status_code==409

def test_blank_canvas_and_reference_indices_are_separate():
    raw,size=canvas('landscape');assert size==(896,672)
    with Image.open(io.BytesIO(raw)) as im:assert im.getextrema()==((255,255),)*3
    assert shift_references('<image_1> identity; <image_2> prop')=='<image_2> identity; <image_3> prop'


def test_lock_and_extra_asset_do_not_invalidate_confirmed_content(studio):
    c,p,story=studio;prod,char,bound,asset=setup(c,p,story);jid,data=draft(c,p,prod,char);oid,sha=synthetic_output(prod,jid,data)
    body={'expected_revision':char['revision'],'output_sha256':sha,'checks':['identity','face','proportions','gesture']}
    assert c.post(f'/api/styles/projects/{p}/character-designs/{oid}/confirm',json=body).status_code==200
    extra=io.BytesIO();Image.new('RGB',(40,40),'white').save(extra,format='PNG');assert c.post('/api/entities/'+char['id']+'/assets',files={'file':('extra.png',extra.getvalue(),'image/png')}).status_code==200
    current=prod.item(char['id']);assert c.post('/api/entities/'+char['id']+'/lock',json={'expected_revision':current['revision'],'locked':True}).status_code==200
    listing=c.get(f'/api/styles/projects/{p}/character-designs').json();assert listing['characters'][0]['approved'] and not listing['characters'][0]['candidates'][0]['stale']
    req={'expected_revision':1,'style_id':bound['style_id'],'asset_ids':[asset],'bypass':True}
    assert c.post('/api/production/panels/panel-1/generate',json=req).status_code==200


def test_design_does_not_mix_multiple_outfits(studio):
    c,p,story=studio;prod,char,bound,asset=setup(c,p,story)
    outfits=[c.post(f'/api/projects/{p}/entities/outfit',json={'data':{'character_id':char['id'],'name':n}}).json() for n in ['one','two']]
    body={'character_id':char['id'],'expected_revision':char['revision']}
    assert c.post(f'/api/styles/projects/{p}/character-designs',json=body).status_code==422
    res=c.post(f'/api/styles/projects/{p}/character-designs',json=body|{'outfit_id':outfits[1]['id']});assert res.status_code==200
    with prod.store.db() as db:payload=json.loads(db.execute('SELECT input FROM jobs WHERE id=?',(res.json()['id'],)).fetchone()[0])
    assert len(payload['outfits'])==1 and payload['outfits'][0]['id']==outfits[1]['id']


def test_real_image_handler_prepares_blank_canvas_before_any_network_submission(studio,monkeypatch):
    from services.api.providers import ComfyProvider
    c,p,story=studio;prod,char,bound,asset=setup(c,p,story);jid,data=draft(c,p,prod,char);uploads=[]
    async def preflight(self,*args):return None
    async def upload(self,path):
        uploads.append(path.read_bytes());raise RuntimeError('sentinel: canvas reached upload')
    monkeypatch.setattr(ComfyProvider,'preflight',preflight);monkeypatch.setattr(ComfyProvider,'upload',upload)
    with pytest.raises(RuntimeError,match='sentinel'):
        asyncio.run(prod.image({'id':jid,'project_id':p,'external_id':None},data,{}))
    assert len(uploads)==1
    with Image.open(io.BytesIO(uploads[0])) as image:assert image.size==(896,672) and image.getextrema()==((255,255),)*3


def test_manual_design_correction_reaches_frozen_model_prompt(studio):
    c,p,story=studio;prod,char,bound,asset=setup(c,p,story);note='Use dot eyes and shorten the limbs; retain this identity.'
    response=c.post(f'/api/styles/projects/{p}/character-designs',json={'character_id':char['id'],'expected_revision':char['revision'],'seed':95711,'note':note});assert response.status_code==200
    with prod.store.db() as db:payload=json.loads(db.execute('SELECT input FROM jobs WHERE id=?',(response.json()['id'],)).fetchone()[0])
    assert note in payload['panel']['data']['image_prompt'] and payload['design_note']==note and payload['seed']==95711


def test_character_design_cannot_load_another_projects_custom_workflow(studio):
    c,p,story=studio;prod,char,bound,asset=setup(c,p,story)
    other=c.post('/api/projects',json={'data':{'name':'Private workflow'}}).json()['id'];w=prod.workflow('qwen-local')
    private=prod.store.write('workflow',other,{k:w[k] for k in ['graph','mapping','name']})
    response=c.post(f'/api/styles/projects/{p}/character-designs',json={'character_id':char['id'],'expected_revision':char['revision'],'workflow_id':private['id']})
    assert response.status_code==404


def test_uploaded_style_sheet_has_no_fabricated_generation_job(studio):
    c,p,story=studio;prod,char,bound,asset=setup(c,p,story);before=len(c.get(f'/api/projects/{p}/jobs').json())
    image=io.BytesIO();Image.new('RGB',(200,200),'white').save(image,format='PNG')
    uploaded=c.post('/api/entities/'+char['id']+'/assets?purpose=character_sheet',files={'file':('sheet.png',image.getvalue(),'image/png')}).json()
    register=c.post(f'/api/styles/projects/{p}/character-designs/from-asset',json={'asset_id':uploaded['id'],'expected_revision':uploaded['entity']['revision']});assert register.status_code==200,register.text;candidate=register.json()
    assert candidate['source']=='uploaded_reference' and len(c.get(f'/api/projects/{p}/jobs').json())==before
    listing=c.get(f'/api/styles/projects/{p}/character-designs').json()['characters'][0];assert listing['candidates'][0]['source']=='uploaded_reference'
    body={'expected_revision':uploaded['entity']['revision'],'output_sha256':candidate['output_sha256'],'checks':['identity','face','proportions','gesture'],'bbox':[0,0,1,1]}
    result=c.post(f'/api/styles/projects/{p}/character-designs/{candidate["id"]}/confirm',json=body);assert result.status_code==200,result.text
    assert result.json()['source']=='uploaded_reference'
    assert candidate['id'] not in [v['id'] for v in c.get(f'/api/production/projects/{p}/state').json()['outputs']]
    other=c.post('/api/projects',json={'data':{'name':'Other upload'}}).json()['id'];c.put(f'/api/styles/projects/{other}/binding',json={'catalog_id':'minimal-daily-v1','expected_revision':0})
    assert c.post(f'/api/styles/projects/{other}/character-designs/{candidate["id"]}/confirm',json=body).status_code==404
