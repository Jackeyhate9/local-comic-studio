import asyncio
import copy
import io
import json
import re

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from services.api.main import create_app
from services.api.production import chunks_for, merge_bibles, validate_evidence
from services.api.production_schemas import Bible, PagePlan
from services.api.providers import ComfyProvider, check_workflow
from services.api.store import Store


def bible(chunk_id='chunk_1', quote='林夏走进书店。'):
    evidence=[{'chunk_id':chunk_id,'quote':quote}]
    return {'schema_version':'2','background':'雨夜书店','summary':'林夏发现旧漫画。',
        'characters':[{'key':'lin','name':'林夏','aliases':[],'description':'寻找旧书的顾客','personality':'好奇','voice_style':'简洁','appearance':'','face_features':'','hairstyle':'','body_shape':'','age_appearance':'','clothing':'','accessories':'','unknowns':['发型'],'evidence':evidence}],
        'chapters':[{'title':'雨夜','summary':'走进书店','scene_keys':['shop']}],
        'scenes':[{'key':'shop','title':'书店','location':'旧书店','time':'雨夜','character_keys':['lin'],'events':['进门','发现漫画'],'emotion':'好奇','evidence':evidence}],
        'relationships':[],'timeline':['进门后看见漫画'],'unknowns':[]}


@pytest.fixture
def studio(tmp_path):
    with TestClient(create_app(tmp_path,worker_enabled=False)) as client:
        p=client.post('/api/projects',json={'data':{'name':'生产测试'}}).json()['id']
        client.put('/api/connections',json={'model':'test-local'})
        story=client.post(f'/api/projects/{p}/entities/story',json={'data':{'text':'林夏走进书店。'}}).json()
        yield client,p,story


def insert_analysis(c,p,story):
    prod=c.app.state.production
    ident='analysis-test'
    prod.insert_result(ident,p,'analysis',{'bible':bible(),'chunks':chunks_for(story['data']['text']),'source':prod.snapshot(story),'coverage':{'complete':True,'covered':8,'characters':8}})
    prod.link(ident,story['id'],story['id'],story['revision'])
    return ident


def prepare_page(c,p,story):
    prod=c.app.state.production;a=insert_analysis(c,p,story)
    person=c.post(f'/api/projects/{p}/entities/character',json={'data':{'name':'林夏'}}).json()
    style=c.get(f'/api/projects/{p}/entities/style').json()[0]
    page='page-test';scene='scene-test'
    prod.insert_result(page,p,'page',{'title':'测试页'})
    panel={'panel_id':'panel-1','page_id':page,'scene_id':scene,'characters':[person['id']],'outfit_ids':[],'location':'书店','time':'雨夜','camera_shot':'medium','camera_angle':'平视','composition':'人物居左','character_pose':'推门','facial_expression':'好奇','action':'林夏推门','background':'书架','lighting':'暖光','dialogue':[],'emotional_intensity':3,'image_prompt':'One woman opens a bookshop door.','negative_prompt':'text','reference_assets':[],'narrative_purpose':'建立场景','continuity':'林夏左侧入场，门在右侧','size_hint':'normal','source_evidence':[{'chunk_id':'chunk_1','quote':'林夏走进书店。'}]}
    for i in range(2):
        data=dict(panel,panel_id='panel-'+str(i+1))
        prod.insert_result(data['panel_id'],p,'panel',data);prod.link(data['panel_id'],page,a,1,i)
    image=io.BytesIO();Image.new('RGB',(32,48),'white').save(image,format='PNG')
    uploaded=c.post('/api/entities/'+person['id']+'/assets',files={'file':('ref.png',image.getvalue())}).json()
    return prod,a,person,style,uploaded['id'],panel,image.getvalue()


def test_chunks_cover_every_character():
    text=('林夏走进书店。\n'*1200)+'结束'
    chunks=chunks_for(text)
    assert len(chunks)>2
    assert ''.join(c['text'] for c in chunks)==text
    assert all(a['end']==b['start'] for a,b in zip(chunks,chunks[1:]))


def test_evidence_and_merge():
    a=bible();b=bible('chunk_2','林夏停下脚步。')
    result=merge_bibles([a,b])
    assert len(result['characters'])==1 and len(result['scenes'])==2
    assert result['scenes'][1]['character_keys']==['character_1']
    with pytest.raises(ValueError):validate_evidence(Bible.model_validate(a),[{'id':'chunk_1','text':'没有这段引文'}])


def test_stage_confirmation_and_candidate_idempotency(studio):
    c,p,story=studio
    assert c.post(f'/api/production/projects/{p}/analyze',json={'story_id':story['id'],'expected_revision':1}).status_code==409
    assert c.post(f'/api/production/projects/{p}/analyze',json={'story_id':story['id'],'expected_revision':2,'bypass':True}).status_code==409
    a=insert_analysis(c,p,story)
    body={'expected_revision':1,'decisions':[{'key':'lin','action':'create'}]}
    first=c.post(f'/api/production/analyses/{a}/characters',json=body)
    second=c.post(f'/api/production/analyses/{a}/characters',json=body)
    assert first.status_code==200 and first.json()[0]['character_id']==second.json()[0]['character_id']
    assert len(c.get(f'/api/projects/{p}/entities/character').json())==1


def test_generation_snapshots_scope_and_order(studio):
    c,p,story=studio;prod,a,person,style,asset,panel,raw=prepare_page(c,p,story)
    request={'expected_revision':1,'style_id':style['id'],'asset_ids':[asset],'seed':123,'bypass':True}
    r=c.post('/api/production/panels/panel-1/generate',json=request)
    assert r.status_code==200,r.text
    jobs=c.get(f'/api/projects/{p}/jobs').json();payload=json.loads(jobs[0]['input'])
    assert payload['seed']==123 and payload['references'][0]['sha256']
    assert payload['workflow']['sha256']
    assert c.post('/api/production/panels/panel-1/move?direction=1',json={}).json()['order']==['panel-2','panel-1']
    other=c.post('/api/projects',json={'data':{'name':'另一个项目'}}).json()['id']
    outsider=c.get(f'/api/projects/{other}/entities/style').json()[0]['id']
    assert c.post('/api/production/panels/panel-1/generate',json=dict(request,style_id=outsider)).status_code==404
    assert c.app.state.store.get('panel-2')['revision']==1


def test_panel_edit_rejects_bad_speaker_and_source(studio):
    c,p,story=studio;prod,a,person,style,asset,panel,raw=prepare_page(c,p,story)
    panel['dialogue']=[{'speaker_id':'unknown','text':'你好','kind':'speech'}]
    assert c.put('/api/production/documents/panel-1',json={'expected_revision':1,'data':panel}).status_code==422
    panel['dialogue']=[];panel['source_evidence'][0]['quote']='伪造引文'
    assert c.put('/api/production/documents/panel-1',json={'expected_revision':1,'data':panel}).status_code==422


def test_workflow_rejects_network_nodes_and_compiles_refs(studio):
    c,p,story=studio;w=c.app.state.production.workflow('qwen-local')
    graph=ComfyProvider.compile(w['graph'],w['mapping'],['a.png','b.png'],'new prompt','negative',42,'safe/output')
    encoder=graph[w['mapping']['encoder']]['inputs']
    assert encoder['images.image_2']==['ref_1',0] and encoder['prompt']=='new prompt'
    assert w['graph'][w['mapping']['encoder']]['inputs']['prompt']!='new prompt'
    graph['network']={'class_type':'HTTPDownload','inputs':{'url':'https://example.test'}}
    with pytest.raises(ValueError):check_workflow(graph,w['mapping'])


def test_submission_uncertainty_not_retried(studio,tmp_path):
    c,p,story=studio;prod,a,person,style,asset,panel,raw=prepare_page(c,p,story)
    ident=c.post('/api/production/panels/panel-1/generate',json={'expected_revision':1,'style_id':style['id'],'asset_ids':[asset],'bypass':True}).json()['id']
    with prod.store.db() as db:db.execute("UPDATE jobs SET status='running',checkpoint=? WHERE id=?",(json.dumps({'stage':'submitting'}),ident))
    other=Store(tmp_path)
    with other.db() as db:assert db.execute('SELECT status FROM jobs WHERE id=?',(ident,)).fetchone()[0]=='reconcile_required'
    other.engine.dispose()
    assert c.post(f'/api/jobs/{ident}/retry',json={}).status_code==409


def test_image_resume_downloads_without_resubmit(studio,monkeypatch):
    import services.api.production as module
    c,p,story=studio;prod,a,person,style,asset,panel,raw=prepare_page(c,p,story)
    ident=c.post('/api/production/panels/panel-1/generate',json={'expected_revision':1,'style_id':style['id'],'asset_ids':[asset],'bypass':True}).json()['id']
    with prod.store.db() as db:
        db.execute("UPDATE jobs SET external_id='known-prompt' WHERE id=?",(ident,))
        row=dict(db.execute('SELECT * FROM jobs WHERE id=?',(ident,)).fetchone())
    class FakeComfy:
        def __init__(self,url):self.url=url
        async def watch(self,*args):await asyncio.sleep(20)
        async def history(self,pid):
            assert pid=='known-prompt'
            return {'status':{'completed':True,'status_str':'success'},'outputs':{'10':{'images':[{'filename':'result.png','type':'output','subfolder':''}]}}}
        async def download(self,output):return raw
    monkeypatch.setattr(module,'ComfyProvider',FakeComfy)
    asyncio.run(prod.run(row));asyncio.run(prod.run(row))
    with prod.store.db() as db:assert db.execute('SELECT COUNT(*) FROM panel_outputs').fetchone()[0]==1
    assert prod.store.get('panel-2')['revision']==1


def test_full_analysis_checkpoints_and_idempotent_result(studio,monkeypatch):
    import services.api.production as module
    c,p,story=studio;prod=c.app.state.production
    text='林夏走进书店。\n'*900
    updated=c.put('/api/entities/'+story['id'],json={'data':{'text':text},'expected_revision':1}).json()
    ident=c.post(f'/api/production/projects/{p}/analyze',json={'story_id':story['id'],'expected_revision':2,'bypass':True}).json()['id']
    calls=[]
    async def fake_structured(url,model,prompt,schema,validator):
        chunk=re.search(r'chunk_\d+',prompt)[0];calls.append(chunk)
        parsed=Bible.model_validate(bible(chunk))
        validator(parsed)
        return parsed.model_dump(),{'model':'unit-test'}
    monkeypatch.setattr(module,'structured',fake_structured)
    with prod.store.db() as db:row=dict(db.execute('SELECT * FROM jobs WHERE id=?',(ident,)).fetchone())
    result=asyncio.run(prod.analyze(row,json.loads(row['input']),{}))
    analysis=prod.store.get(result['analysis_id'])['data']
    assert len(calls)==len(chunks_for(text))>1
    assert analysis['coverage']['covered']==len(text)>5000
    with prod.store.db() as db:checkpoint=json.loads(db.execute('SELECT checkpoint FROM jobs WHERE id=?',(ident,)).fetchone()[0])
    asyncio.run(prod.analyze(row,json.loads(row['input']),checkpoint))
    assert len(calls)==len(chunks_for(text))


def test_stale_source_blocks_storyboard(studio):
    c,p,story=studio;a=insert_analysis(c,p,story)
    c.post(f'/api/production/documents/{a}/approve?expected_revision=1',json={})
    c.put('/api/entities/'+story['id'],json={'data':{'text':'修改后的原稿'},'expected_revision':1})
    style=c.get(f'/api/projects/{p}/entities/style').json()[0]
    r=c.post(f'/api/production/projects/{p}/storyboard',json={'analysis_id':a,'expected_revision':1,'style_id':style['id']})
    assert r.status_code==409 and '上游' in r.json()['detail']


def test_duplicate_archive_restore_preserves_original(studio):
    c,p,story=studio;prod,a,person,style,asset,panel,raw=prepare_page(c,p,story)
    duplicate=c.post('/api/production/panels/panel-1/duplicate?expected_revision=1',json={})
    assert duplicate.status_code==200
    ident=duplicate.json()['id'];assert ident!='panel-1'
    assert prod.store.get('panel-1')['revision']==1
    c.post(f'/api/production/panels/{ident}/visibility?archived=true&expected_revision=1',json={}).raise_for_status()
    state=c.get(f'/api/production/projects/{p}/state').json()
    assert any(x['id']==ident for x in state['archived_panel'])
    c.post(f'/api/production/panels/{ident}/visibility?archived=false&expected_revision=2',json={}).raise_for_status()
    assert prod.store.get(ident)['kind']=='panel' and prod.store.get(ident)['revision']==3


def test_candidate_outfit_is_separate_entity(studio):
    c,p,story=studio;prod=c.app.state.production;a=insert_analysis(c,p,story)
    data=prod.store.get(a)['data'];data['bible']['characters'][0]['clothing']='青绿色雨衣'
    prod.store.write('analysis',p,data,a,1)
    c.post(f'/api/production/analyses/{a}/characters',json={'expected_revision':2,'decisions':[{'key':'lin','action':'create'}]}).raise_for_status()
    outfits=c.get(f'/api/projects/{p}/entities/outfit').json()
    person=c.get(f'/api/projects/{p}/entities/character').json()[0]
    assert outfits[0]['data']['clothing']=='青绿色雨衣'
    assert outfits[0]['data']['character_id']==person['id']
    assert 'clothing' not in person['data']


@pytest.mark.parametrize('valid',[True,False])
def test_structured_provider_capabilities_and_bounded_repair(monkeypatch,valid):
    import httpx
    import services.api.providers as module
    from services.api.schemas import Probe
    original=httpx.AsyncClient;calls=[]
    def handler(request):
        if request.url.path=='/api/show':return httpx.Response(200,json={'capabilities':['thinking']})
        payload=json.loads(request.content);calls.append(payload)
        assert payload['think'] is False and payload['format']['additionalProperties'] is False
        value={'schema_version':'1','summary':'原文摘要','character_names':['甲']} if valid else {'unexpected':True}
        return httpx.Response(200,json={'response':json.dumps(value),'model':'unit-test'})
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs:original(transport=httpx.MockTransport(handler),**kwargs))
    if valid:
        result,trace=asyncio.run(module.structured('http://localhost:11434','unit-test','story',Probe,lambda _:None))
        assert result['summary']=='原文摘要' and trace['raw_response']
        assert len(calls)==1
    else:
        with pytest.raises(ValueError):asyncio.run(module.structured('http://localhost:11434','unit-test','story',Probe,lambda _:None))
        assert len(calls)==2
