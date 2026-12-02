"""Deterministic API safeguards; model quality is measured separately on real images."""
import asyncio
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from test_production import studio, prepare_page
from services.api.production import encoded
from services.api.providers import ComfyProvider
from services.api.review_schemas import ReviewRequest
from services.api.store import now


def setup(c,p,story):
    prod,_,person,style,asset,panel,raw=prepare_page(c,p,story)
    asset_info=prod.consistency.asset(asset)
    return prod,person,style,asset,panel,raw,asset_info


def confirm(c,asset,role='identity_face',revision=0):
    result=c.put(f'/api/consistency/assets/{asset}/profile',json={'expected_revision':revision,'role':role,'confirmed':True})
    assert result.status_code==200,result.text
    return result.json()


def output_fixture(c,p,story):
    prod,person,style,asset,panel,raw,info=setup(c,p,story)
    job=c.post('/api/production/panels/panel-1/generate',json={'expected_revision':1,'style_id':style['id'],'asset_ids':[asset],'bypass':True}).json()['id']
    with prod.store.db() as db:
        inputs=json.loads(db.execute('SELECT input FROM jobs WHERE id=?',(job,)).fetchone()[0])
        db.execute('INSERT INTO panel_outputs VALUES(?,?,?,?,?,?,?,?)',('output-test','panel-1',1,job,asset,1,encoded({'inputs':inputs,'output_sha256':hashlib.sha256(raw).hexdigest()}),now()))
    # Explicit unit-level manual-acceptance simulation; never used as real-image quality evidence.
    from services.api.generation_contract import CHECKS
    accepted=c.post("/api/production/outputs/output-test/acceptance",json={"expected_output_sha256":hashlib.sha256(raw).hexdigest(),"decision":"accept","checks":list(CHECKS)})
    assert accepted.status_code==200,accepted.text
    return prod,asset


def test_reference_confirmation_role_revision_and_foreign_project(studio):
    c,p,story=studio;prod,person,style,asset,panel,raw,info=setup(c,p,story)
    body=[{'asset_id':asset,'role':'identity_face','character_id':person['id'],'source_revision':info['owner_revision']}]
    endpoint=f'/api/consistency/projects/{p}/bindings/preview?panel_id=panel-1&style_id={style["id"]}'
    assert c.post(endpoint,json=body).status_code==409
    confirm(c,asset)
    result=c.post(endpoint,json=body)
    assert result.status_code==200,result.text
    assert result.json()['references'][0]['slot']==1 and not result.json()['native_independent_weights']
    assert c.post(endpoint,json=body*2).status_code==422
    assert c.put(f'/api/consistency/assets/{asset}/profile',json={'role':'style','confirmed':True,'expected_revision':1}).status_code==422
    assert c.put(f'/api/consistency/assets/{asset}/profile',json={'role':'identity_face','confirmed':True}).status_code==409
    changed=c.put('/api/entities/'+person['id'],json={'expected_revision':info['owner_revision'],'data':dict(person['data'],hairstyle='短发')})
    assert changed.status_code==200
    assert c.post(endpoint,json=body).status_code==409


def test_crop_provenance_lock_and_original_unchanged(studio):
    c,p,story=studio;prod,person,style,asset,panel,raw,info=setup(c,p,story)
    created=c.post(f'/api/consistency/assets/{asset}/crop',json={'bbox':[0,0,.75,1]}).json()
    assert created['id']!=asset and created['profile']['derived_from']['sha256']==hashlib.sha256(raw).hexdigest()
    assert not created['profile']['confirmed'] and c.get('/api/assets/'+asset).content==raw
    assert c.post(f'/api/consistency/assets/{asset}/crop',json={'bbox':[0,0,.01,.01]}).status_code==422
    current=prod.item(person['id'])
    with prod.store.db() as db:db.execute('UPDATE entities SET locked=1 WHERE id=?',(person['id'],))
    assert c.post(f'/api/consistency/assets/{asset}/crop',json={'bbox':[0,0,1,1]}).status_code==409
    assert c.put(f'/api/consistency/assets/{asset}/profile',json={'role':'identity_face','confirmed':True}).status_code==409


def test_reference_sort_and_dynamic_node_collision(studio):
    c,p,story=studio;prod,person,style,asset,panel,raw,info=setup(c,p,story)
    confirm(c,asset)
    other=c.post('/api/entities/'+style['id']+'/assets',files={'file':('style.png',raw)}).json()['id']
    style_ref=confirm(c,other,'style')
    body=[{'asset_id':other,'role':'style','style_id':style['id'],'source_revision':style_ref['owner_revision']},{'asset_id':asset,'role':'identity_face','character_id':person['id'],'source_revision':info['owner_revision']}]
    endpoint=f'/api/consistency/projects/{p}/bindings/preview?panel_id=panel-1&style_id={style["id"]}'
    a=c.post(endpoint,json=body).json();b=c.post(endpoint,json=list(reversed(body))).json()
    assert a==b and a['references'][0]['id']==asset
    w=prod.workflow('qwen-local');w['graph']['ref_1']={'class_type':'LoadImage','inputs':{'image':'existing.png'}}
    compiled=ComfyProvider.compile(w['graph'],w['mapping'],['one.png','two.png'],'test','',1,'test')
    assert compiled['ref_1']['inputs']['image']=='existing.png'
    assert compiled[w['mapping']['encoder']]['inputs']['images.image_2']==['comic_ref_1',0]


def test_default_off_schema_and_unknown_not_pass(studio,monkeypatch):
    c,p,story=studio;prod,asset=output_fixture(c,p,story);review=prod.review
    assert review.policy(p)['data']['auto_redraw'] is False
    with pytest.raises(ValidationError):ReviewRequest(categories=[])
    with pytest.raises(ValidationError):ReviewRequest(regions={'a':[0,0,1,1],'b':[0,0,1,1]})
    with prod.store.db() as db:db.execute('INSERT INTO review_policies VALUES(?,?,?,?)',(p,1,encoded({'model':'unit-test','auto_redraw':False}),now()))
    monkeypatch.setattr(review,'calibration',lambda:[{'model':'unit-test','qualified_categories':['outfit'],'digest':'test'}])
    async def verified(*args):pass
    monkeypatch.setattr(review,'verify_model',verified)
    job=review.enqueue_review('output-test',ReviewRequest(categories=['identity','outfit']))['id']
    with prod.store.db() as db:row=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone())
    result=asyncio.run(review.review_job(row,json.loads(row['input']),{}))
    assert result['status']=='unknown'
    reports=c.get(f'/api/review/projects/{p}/reports').json()['reports']
    assert len(reports)==1 and all(i['status']=='unknown' for i in reports[0]['data']['issues'])
    assert c.post('/api/review/reports/'+reports[0]['id']+'/repair',json={}).status_code==409
    confirm(c,asset)
    assert c.get(f'/api/review/projects/{p}/reports').json()['reports'][0]['stale']
    assert c.post('/api/review/reports/'+reports[0]['id']+'/decision',json={'decision':'accept'}).status_code==409


def test_spec_conflict_is_not_extra_person(studio):
    c,p,story=studio;prod,asset=output_fixture(c,p,story)
    person=c.post(f'/api/projects/{p}/entities/character',json={'data':{'name':'陈默'}}).json()
    old=prod.item('panel-1');old['data']['action']+='，陈默递出旧书'
    with prod.store.db() as db:db.execute('UPDATE entities SET data=? WHERE id=?',(encoded(old['data']),old['id']))
    review=prod.review;output=review.output('output-test')
    issues=review.spec_issues(output,review.expectations(output))
    assert issues[0]['status']=='spec_conflict' and '陈默' in issues[0]['observed']


def test_repair_is_atomic_bounded_and_local(studio):
    c,p,story=studio;prod,asset=output_fixture(c,p,story);review=prod.review
    output=review.output('output-test');issue=review.issue('prop','fail','桥梁照片','人物肖像',['current'],'仅将照片内容换为桥梁')
    report={'issues':[issue]}
    with prod.store.db() as db:db.execute('INSERT INTO review_reports VALUES(?,?,?,?,?,?,?)',('report-test',output['id'],None,'fail',encoded(report),review.fingerprint(output),now()))
    before=prod.item('panel-2')
    def repair():
        try:return review.repair('report-test')
        except HTTPException as exc:return exc.status_code
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:repair(),range(2)))
    assert sum(isinstance(r,dict) for r in results)==1 and 409 in results
    assert prod.item('panel-2')==before and review.output('output-test')['adopted']==1
    with prod.store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM repair_attempts').fetchone()[0]==1
        data=json.loads(db.execute("SELECT input FROM jobs WHERE kind='image' ORDER BY created_at DESC LIMIT 1").fetchone()[0])
    assert data['repair_root']=='output-test' and data['panel']['id']=='panel-1'
    assert data['references']==output['metadata']['inputs']['references']


def test_review_checkpoint_and_default_off_for_visual_failure(studio,monkeypatch):
    import services.api.visual_review as module
    c,p,story=studio;prod,asset=output_fixture(c,p,story);review=prod.review
    with prod.store.db() as db:db.execute('INSERT INTO review_policies VALUES(?,?,?,?)',(p,1,encoded({'model':'unit-test','auto_redraw':False}),now()))
    monkeypatch.setattr(review,'calibration',lambda:[{'model':'unit-test','qualified_categories':['prop'],'digest':'test'}])
    async def verified(*args):pass
    calls=[]
    async def infer(*args):
        calls.append(True)
        return {'status':'fail','observation':'肖像替代了桥梁照片'},{'model':'unit-test'}
    monkeypatch.setattr(review,'verify_model',verified);monkeypatch.setattr(module,'vision_json',infer)
    job=review.enqueue_review('output-test',ReviewRequest(categories=['prop']))['id']
    with prod.store.db() as db:row=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone())
    result=asyncio.run(review.review_job(row,json.loads(row['input']),{}))
    with prod.store.db() as db:
        checkpoint=json.loads(db.execute('SELECT checkpoint FROM jobs WHERE id=?',(job,)).fetchone()[0])
        assert db.execute('SELECT COUNT(*) FROM repair_attempts').fetchone()[0]==0
    asyncio.run(review.review_job(row,json.loads(row['input']),checkpoint))
    assert len(calls)==1 and result['status']=='fail' and result['repair_job_id'] is None


def test_model_digest_changed_blocks_inference(studio,monkeypatch):
    import services.api.visual_review as module
    c,p,story=studio;review=c.app.state.production.review
    monkeypatch.setattr(review,'calibration',lambda:[{'model':'unit-test','digest':'original'}])
    class Response:
        def raise_for_status(self):pass
        def json(self):return {'models':[{'name':'unit-test','digest':'changed'}]}
    class Client:
        def __init__(self,*a,**k):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def get(self,*args):return Response()
    monkeypatch.setattr(module.httpx,'AsyncClient',Client)
    with pytest.raises(ValueError,match='重新校准'):asyncio.run(review.verify_model('http://localhost:11434','unit-test'))


def test_cross_project_and_outfit_role_binding(studio):
    c,p,story=studio;prod,person,style,asset,panel,raw,info=setup(c,p,story)
    other=c.post('/api/projects',json={'data':{'name':'其他项目'}}).json()['id']
    outsider=c.post(f'/api/projects/{other}/entities/character',json={'data':{'name':'路人'}}).json()
    assert c.post(f'/api/consistency/assets/{asset}/crop',json={'bbox':[0,0,1,1],'target_entity_id':outsider['id']}).status_code==422
    outfit=c.post(f'/api/projects/{p}/entities/outfit',json={'data':{'name':'灰色针织衫','character_id':person['id']}}).json()
    outfref=c.post('/api/entities/'+outfit['id']+'/assets',files={'file':('outfit.png',raw)}).json()['id']
    a=confirm(c,outfref,'outfit')
    endpoint=f'/api/consistency/projects/{p}/bindings/preview?panel_id=panel-1&style_id={style["id"]}'
    body=[{'asset_id':outfref,'role':'outfit','character_id':person['id'],'outfit_id':outfit['id'],'source_revision':a['owner_revision']}]
    assert c.post(endpoint,json=body).status_code==422  # outfit not assigned to panel


def test_stale_style_proposal_and_locked_style(studio):
    c,p,story=studio;prod=c.app.state.production;style=prod.store.list('style',p)[0]
    prod.insert_result('proposal-test',p,'style_proposal',{'style_id':style['id'],'source_revision':style['revision'],'draft':{'profile':style['data']}})
    assert c.post('/api/review/style-proposals/proposal-test/apply?expected_revision=99',json={}).status_code==409
    with prod.store.db() as db:db.execute('UPDATE entities SET locked=1 WHERE id=?',(style['id'],))
    assert c.post('/api/review/style-proposals/proposal-test/apply?expected_revision=1',json={'confirmed_identity_separation':True}).status_code==409


def test_automatic_redraw_is_not_open_until_production_qualified(studio,monkeypatch):
    c,p,story=studio
    monkeypatch.setattr(c.app.state.production.review,'calibration',lambda:[{'model':'unit-test','qualified_categories':['prop'],'digest':'test','automation_qualified':False}])
    model=c.get('/api/review/calibration').json()['qualified'][0]['model']
    assert c.put(f'/api/review/projects/{p}/policy',json={'model':model,'auto_redraw':True}).status_code==409


def test_followup_review_enqueue_is_idempotent(studio,monkeypatch):
    c,p,story=studio;prod,asset=output_fixture(c,p,story);review=prod.review
    with prod.store.db() as db:db.execute('INSERT INTO review_policies VALUES(?,?,?,?)',(p,1,encoded({'model':'unit-test','auto_redraw':False}),now()))
    monkeypatch.setattr(review,'calibration',lambda:[{'model':'unit-test','qualified_categories':['prop'],'digest':'test'}])
    a=review.enqueue_review('output-test',ReviewRequest(),followup=True)
    b=review.enqueue_review('output-test',ReviewRequest(),followup=True)
    assert a==b


def test_hands_only_never_gets_face_pass(studio,monkeypatch):
    c,p,story=studio;prod,asset=output_fixture(c,p,story);review=prod.review
    current=prod.item('panel-1');current['data']['visible_subjects']=[{'character_id':current['data']['characters'][0],'outfit_id':None,'visibility':'hands','position':''}]
    with prod.store.db() as db:
        db.execute('UPDATE entities SET data=? WHERE id=?',(encoded(current['data']),current['id']))
        db.execute('INSERT INTO review_policies VALUES(?,?,?,?)',(p,1,encoded({'model':'unit-test','auto_redraw':False}),now()))
    monkeypatch.setattr(review,'calibration',lambda:[{'model':'unit-test','qualified_categories':['visibility'],'digest':'test'}])
    async def verified(*args):pass
    monkeypatch.setattr(review,'verify_model',verified)
    job=review.enqueue_review('output-test',ReviewRequest(categories=['visibility']))['id']
    with prod.store.db() as db:row=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone())
    result=asyncio.run(review.review_job(row,json.loads(row['input']),{}))
    assert result['status']=='unknown'


def test_style_draft_requires_manual_separation_and_accepts_edits(studio):
    c,p,story=studio;prod=c.app.state.production;style=prod.store.list('style',p)[0]
    prod.insert_result('editable-proposal',p,'style_proposal',{'style_id':style['id'],'source_revision':1,'draft':{'profile':style['data']}})
    endpoint='/api/review/style-proposals/editable-proposal/apply?expected_revision=1'
    assert c.post(endpoint,json={}).status_code==422
    edited=dict(style['data'],color_palette='黑白灰，仅用于渲染，不改变人物身份')
    result=c.post(endpoint,json={'confirmed_identity_separation':True,'profile':edited})
    assert result.status_code==200 and result.json()['data']['color_palette']==edited['color_palette']
    assert result.json()['revision']==2
