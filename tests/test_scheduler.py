import asyncio,copy,io,json,time
import httpx,pytest
from PIL import Image
from test_production import studio,prepare_page
from test_layout import prepared,row,add_text
from services.api.production import encoded
from services.api.scheduler_schemas import BatchRequest,ResourcePolicy
from services.api.resources import Resources
from services.api.store import Store
from services.api.layout_schemas import Composition,Rect,Point
from services.api.layout_engine import render,preflight
from services.api import geometry

def batch_setup(studio):
    c,p,story=studio;prod,a,person,style,asset,panel,raw=prepare_page(c,p,story)
    body={'request_key':'batch-test-0001','items':[{'panel_id':v,'request':{'expected_revision':1,'style_id':style['id'],'asset_ids':[asset],'bypass':True}} for v in ('panel-1','panel-2')]}
    return c,p,prod,body

def test_batch_atomic_idempotence_frozen_and_dependency_dag(studio):
    c,p,prod,body=batch_setup(studio);body['items'][0]['depends_on']=['panel-2']
    b=c.post(f'/api/scheduler/projects/{p}/batches',json=body);assert b.status_code==200,b.text
    b=b.json();assert b['total']==2
    for j in b['jobs']:assert json.loads(j['input'])['manual_adoption'] is True
    assert c.post(f'/api/scheduler/projects/{p}/batches',json=body).json()['id']==b['id']
    body['items'][0]['request']['seed']=123
    assert c.post(f'/api/scheduler/projects/{p}/batches',json=body).status_code==409
    body['request_key']='different-batch';body['items'][1]['depends_on']=['panel-1']
    assert c.post(f'/api/scheduler/projects/{p}/batches',json=body).status_code==422
    body['items'][1]['depends_on']=[];body['items'][1]['request']['expected_revision']=99
    assert c.post(f'/api/scheduler/projects/{p}/batches',json=body).status_code==409
    assert len(c.get(f'/api/scheduler/projects/{p}/batches').json())==1

def test_admission_cpu_while_gpu_waits_and_pause(studio,monkeypatch):
    c,p,prod,body=batch_setup(studio);b=c.post(f'/api/scheduler/projects/{p}/batches',json=body).json()
    async def offline(*args):return {'gpus':{'error':'test offline'},'comfy_online':False,'ollama_online':False,'queue_running':[],'queue_pending':[]}
    monkeypatch.setattr(prod.scheduler.resources,'snapshot',offline)
    assert asyncio.run(prod.scheduler.claim(set())) is None
    assert all(j['status']=='waiting_resource' for j in prod.scheduler.batch(b['id'])['jobs'])
    export=prod.enqueue(p,'export',{'unit':'CPU dispatch only'})['id']
    claim=asyncio.run(prod.scheduler.claim(set()));assert claim['id']==export and claim['lane']=='cpu'
    assert asyncio.run(prod.scheduler.claim({'cpu'})) is None
    c.post('/api/scheduler/batches/'+b['id']+'/pause',json={})
    assert prod.scheduler.batch(b['id'])['state']=='paused'
    assert c.post('/api/scheduler/batches/'+b['id']+'/resume',json={}).status_code==200

def test_bounded_safe_retry_and_uncertain_submission(studio,monkeypatch):
    c,p,prod,body=batch_setup(studio);b=c.post(f'/api/scheduler/projects/{p}/batches',json=body).json();j=b['jobs'][0]
    exc=httpx.ConnectError('local unavailable')
    for _ in range(3):prod.scheduler.failed(j,exc,{})
    assert row(prod,j['id'])['status']=='failed'
    with prod.store.db() as db:assert db.execute('SELECT retries FROM job_controls WHERE job_id=?',(j['id'],)).fetchone()[0]==2
    prod.scheduler.failed(j,httpx.ReadTimeout('unknown receipt'),{'stage':'submitting'})
    assert row(prod,j['id'])['status']=='reconcile_required'
    prod.scheduler.failed(b['jobs'][1],ValueError('CUDA out of memory'),{})
    assert row(prod,b['jobs'][1]['id'])['status']=='failed'

def test_restart_keeps_known_prompt_and_attempt_history(studio,monkeypatch):
    c,p,prod,body=batch_setup(studio);b=c.post(f'/api/scheduler/projects/{p}/batches',json=body).json();j=b['jobs'][0]
    monkeypatch.setattr(Resources,'reason',staticmethod(lambda *a:None))
    claim=asyncio.run(prod.scheduler.claim(set()))
    prod.update_job(claim['id'],external_id='already-submitted',checkpoint=encoded({'stage':'submitted'}))
    restored=Store(prod.store.root)
    with restored.db() as db:
        r=db.execute('SELECT status,external_id FROM jobs WHERE id=?',(claim['id'],)).fetchone();assert tuple(r)==('queued','already-submitted')
        assert db.execute('SELECT status FROM job_attempts WHERE job_id=?',(claim['id'],)).fetchone()[0]=='interrupted'
    restored.engine.dispose()

def test_known_error_retry_archives_prompt_and_uncertain_cannot_retry(studio,monkeypatch):
    from services.api.providers import ComfyProvider
    c,p,prod,body=batch_setup(studio);j=c.post(f'/api/scheduler/projects/{p}/batches',json=body).json()['jobs'][0]
    prod.update_job(j['id'],status='failed',external_id='known-failed',checkpoint=encoded({'stage':'submitted'}))
    async def history(*a):return {'status':{'status_str':'error'}}
    monkeypatch.setattr(ComfyProvider,'history',history)
    assert c.post('/api/jobs/'+j['id']+'/retry',json={}).json()['known_failed_resubmission']
    assert row(prod,j['id'])['external_id'] is None
    assert c.get('/api/scheduler/jobs/'+j['id']+'/attempts').json()[0]['external_id']=='known-failed'
    prod.update_job(j['id'],status='failed',checkpoint=encoded({'stage':'submitting'}))
    assert c.post('/api/jobs/'+j['id']+'/retry',json={}).status_code==409

def test_run_gates_revision_pause_and_dispatch_idempotence(studio):
    c,p,story=studio;prod=c.app.state.production;style=c.get(f'/api/projects/{p}/entities/style').json()[0]
    r=c.post(f'/api/agents/projects/{p}/runs',json={'story_id':story['id'],'style_id':style['id']}).json();url='/api/agents/runs/'+r['id']
    assert c.post(url+'/advance',json={'expected_revision':1}).status_code==409
    r=c.get(f'/api/agents/projects/{p}/runs').json()[0]
    assert r['data']['stage']=='story_ready'
    c.post(f'/api/projects/{p}/approve/{story["id"]}?revision=1',json={})
    ok=c.post(url+'/advance',json={'expected_revision':r['revision']});assert ok.status_code==200,ok.text
    r=ok.json();assert r['data']['stage']=='analyzing'
    assert c.post(url+'/advance',json={'expected_revision':r['revision']}).status_code==409
    r=c.post(url+f'/pause?expected_revision={r["revision"]}',json={}).json();assert r['data']['paused']
    assert c.post(url+'/advance',json={'expected_revision':r['revision']}).status_code==409
    with prod.store.db() as db:assert db.execute("SELECT count(*) FROM jobs WHERE kind='analysis'").fetchone()[0]==1

def test_quality_unknowns_and_current_revision(studio):
    c,p,story=studio;prod,doc=prepared(c,p,story)
    q=c.get('/api/quality/pages/page-test');assert q.status_code==200,q.text
    q=q.json();assert q['score_kind']=='technical_readiness_only' and not q['automatic_redraw']
    assert all(v['visual']['aesthetic_score'] is None and v['visual']['measured_coverage_percent']==0 for v in q['panels'])
    original=q['panels'][0]['fingerprint']
    with prod.store.db() as db:db.execute("UPDATE entities SET revision=revision+1 WHERE id='panel-1'")
    q=c.get('/api/quality/pages/page-test').json();assert q['panels'][0]['fingerprint']!=original

def test_polygon_real_intersections_and_invalid_topology():
    a=[(0,0),(1,0),(.4,1),(0,1)];b=[(.6,1),(1,0),(1,1)]
    assert geometry.intersection_area(a,b)<1e-8
    assert geometry.intersection_area(a,a)==pytest.approx(abs(geometry.area(a)))
    concave=[(0,0),(1,0),(1,1),(.5,.5),(0,1)]
    assert geometry.intersection_area(concave,geometry.RECT)==pytest.approx(.75)
    with pytest.raises(ValueError):geometry.validate([(0,0),(1,1),(1,0),(0,1)])

def test_alpha_breakout_page_bubble_clipping_and_export(studio):
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item,text='你好')
    data=copy.deepcopy(item['data']);data['frames'][0]['polygon']=[{'x':0,'y':0},{'x':1,'y':0},{'x':0,'y':1}]
    opaque=io.BytesIO();Image.new('RGB',(100,100),'red').save(opaque,format='PNG')
    url='/api/layout/compositions/'+item['id']
    assert c.post(url+'/cutout-assets',files={'file':('bad.png',opaque.getvalue())}).status_code==422
    pic=Image.new('RGBA',(100,100),(0,0,0,0));from PIL import ImageDraw
    ImageDraw.Draw(pic).ellipse((10,5,90,95),fill=(255,0,0,255));buf=io.BytesIO();pic.save(buf,format='PNG')
    a=c.post(url+'/cutout-assets',files={'file':('cutout.png',buf.getvalue())});assert a.status_code==200,a.text
    a=a.json();data['breakouts']=[{'id':'cutout','panel_id':'panel-1','asset_id':a['id'],'asset_sha256':a['sha256'],'rect':{'x':.4,'y':.4,'w':.2,'h':.2},'face_checked':True}]
    data['balloons'][0].update(placement='page',rect={'x':.35,'y':.66,'w':.3,'h':.1})
    doc=Composition.model_validate(data);checks=preflight(doc,prod.layout.load_image);assert not checks['errors'],checks
    rendered=Image.open(io.BytesIO(render(doc,prod.layout.load_image,72)))
    assert rendered.getpixel((round(rendered.width*.5),round(rendered.height*.5)))[:3]==(255,0,0)
    data['breakouts'][0]['protected_regions']=[{'x':0,'y':0,'w':1,'h':1}];data['balloons'][0]['rect']={'x':.41,'y':.41,'w':.18,'h':.1}
    assert any('遮挡' in v['message'] for v in preflight(Composition.model_validate(data),prod.layout.load_image)['errors'])


def test_diagonal_template_allows_overlapping_bounds_without_polygon_overlap(studio):
    from services.api.layout_engine import arrange_frames,overlap,box
    c,p,story=studio;prod,item=prepared(c,p,story);doc=Composition.model_validate(item['data']);doc.template='diagonal';doc=arrange_frames(doc)
    assert overlap(box(doc.frames[0].rect,1,1),box(doc.frames[1].rect,1,1))
    assert not any('重叠' in v['message'] for v in preflight(doc,prod.layout.load_image)['errors'])


def test_resource_wait_timeout_pauses_instead_of_looping(studio,monkeypatch):
    c,p,prod,body=batch_setup(studio);b=c.post(f'/api/scheduler/projects/{p}/batches',json=body).json()
    async def state(*a):return {'gpus':{'error':'unavailable'}}
    monkeypatch.setattr(prod.scheduler.resources,'snapshot',state)
    with prod.store.db() as db:db.execute('UPDATE job_controls SET waiting_since=?',(time.time()-400,))
    assert asyncio.run(prod.scheduler.claim(set())) is None
    assert all(v['status']=='paused' for v in prod.scheduler.batch(b['id'])['jobs'])


def test_controlled_run_generating_through_manual_quality_and_cpu_export(studio):
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item,text='你好')
    style=prod.store.list('style',p)[0]
    for panel in prod.store.list('panel',p):c.post('/api/production/documents/'+panel['id']+'/approve?expected_revision=1',json={})
    c.post(f'/api/projects/{p}/approve/{style["id"]}?revision={style["revision"]}',json={})
    with prod.store.db() as db:asset=db.execute("SELECT id FROM assets LIMIT 1").fetchone()[0]
    r=c.post(f'/api/agents/projects/{p}/runs',json={'page_id':'page-test','style_id':style['id']}).json();url='/api/agents/runs/'+r['id']
    batch={'request_key':'run-manual-gates','items':[{'panel_id':v['id'],'request':{'expected_revision':v['revision'],'style_id':style['id'],'asset_ids':[asset]}} for v in prod.store.list('panel',p)]}
    r=c.post(url+'/advance',json={'expected_revision':r['revision'],'batch':batch}).json();assert r['data']['stage']=='generating'
    # Unit-level completed dependency simulation; image quality acceptance is measured separately on ComfyUI.
    with prod.store.db() as db:db.execute("UPDATE jobs SET status='succeeded' WHERE id IN (SELECT job_id FROM job_controls WHERE batch_id=?)",(r['data']['batch_id'],))
    r=c.get(f'/api/agents/projects/{p}/runs').json()[0];assert r['data']['stage']=='outputs_review'
    assert c.post(url+'/advance',json={'expected_revision':r['revision']}).status_code==422
    r=c.get(f'/api/agents/projects/{p}/runs').json()[0]
    r=c.post(url+'/advance',json={'expected_revision':r['revision'],'accept_outputs':True,'skip_visual_review':True}).json();assert r['data']['stage']=='quality_review'
    r=c.post(url+'/advance',json={'expected_revision':r['revision'],'accept_quality':True}).json();assert r['data']['stage']=='layout_review'
    assert not r['data']['quality_snapshot']['automatic_redraw']
    r=c.post(url+'/advance',json={'expected_revision':r['revision'],'composition_id':item['id'],'dpi':72}).json();assert r['data']['stage']=='exporting'
    asyncio.run(prod.run(row(prod,r['data']['pending_jobs'][0])))
    r=c.get(f'/api/agents/projects/{p}/runs').json()[0];assert r['data']['stage']=='complete'


def test_crash_after_enqueue_recovers_same_dispatch_key(studio,monkeypatch):
    from services.api.scheduler_schemas import AdvanceRun
    c,p,story=studio;prod=c.app.state.production;style=prod.store.list('style',p)[0]
    c.post(f'/api/projects/{p}/approve/{story["id"]}?revision=1',json={})
    r=c.post(f'/api/agents/projects/{p}/runs',json={'story_id':story['id'],'style_id':style['id']}).json()
    save=prod.runs.save
    def crash(run,data):
        if data['stage']=='analyzing':raise RuntimeError('unit crash after durable enqueue')
        return save(run,data)
    monkeypatch.setattr(prod.runs,'save',crash)
    with pytest.raises(RuntimeError):prod.runs.advance(r['id'],AdvanceRun(expected_revision=1))
    monkeypatch.setattr(prod.runs,'save',save)
    r=prod.runs.get(r['id']);assert r['data']['stage']=='dispatching'
    r=prod.runs.advance(r['id'],AdvanceRun(expected_revision=r['revision']))
    assert r['data']['stage']=='analyzing'
    with prod.store.db() as db:assert db.execute("SELECT COUNT(*) FROM jobs WHERE kind='analysis'").fetchone()[0]==1


def test_manual_contour_is_non_destructive_and_records_source_hash(studio):
    import hashlib
    c,p,story=studio;prod,item=prepared(c,p,story)
    sources=c.get(f'/api/layout/projects/{p}/cutout-sources').json();source=sources[0]
    original=c.get('/api/assets/'+source['id']).content
    body={'source_asset_id':source['id'],'source_sha256':source['sha256'],'polygon':[{'x':.1,'y':.1},{'x':.9,'y':.1},{'x':.8,'y':.9},{'x':.2,'y':.9}]}
    url='/api/layout/compositions/'+item['id']+'/trace-cutout'
    r=c.post(url,json=body);assert r.status_code==200,r.text
    a=r.json();assert a['provenance']['method']=='manual_contour' and not a['provenance']['automatic_segmentation']
    assert c.get('/api/assets/'+source['id']).content==original
    result=Image.open(io.BytesIO(c.get('/api/assets/'+a['id']).content));assert result.mode=='RGBA' and result.getchannel('A').getextrema()==(0,255)
    assert a['provenance']['source_sha256']==hashlib.sha256(original).hexdigest()
    body['source_sha256']='0'*64;assert c.post(url,json=body).status_code==409
    body['source_sha256']=source['sha256'];body['polygon']=[{'x':0,'y':0},{'x':1,'y':1},{'x':1,'y':0},{'x':0,'y':1}]
    assert c.post(url,json=body).status_code==422


def test_manual_contour_blocks_cross_project_source(studio):
    c,p,story=studio;prod,item=prepared(c,p,story)
    other=c.post('/api/projects',json={'data':{'name':'other'}}).json()['id']
    person=c.post(f'/api/projects/{other}/entities/character',json={'data':{'name':'foreign'}}).json()
    b=io.BytesIO();Image.new('RGB',(32,32),'red').save(b,format='PNG')
    aid=c.post('/api/entities/'+person['id']+'/assets',files={'file':('foreign.png',b.getvalue())}).json()['id']
    asset=prod.consistency.asset(aid)
    r=c.post('/api/layout/compositions/'+item['id']+'/trace-cutout',json={'source_asset_id':aid,'source_sha256':asset['sha256'],'polygon':[{'x':0,'y':0},{'x':1,'y':0},{'x':0,'y':1}]})
    assert r.status_code==404
