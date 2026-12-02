import json
import pytest
from test_production import studio
from test_layout import prepared
from services.api.generation_contract import contract,contract_prompt,CHECKS


@pytest.mark.parametrize('place,time,requirements',[
    ('mountain greenhouse','morning',['One closed watering can; no printed labels']),
    ('observatory roof','midnight',['One closed blue notebook; no duplicate props']),
    ('harbor memory','ten years earlier',['Outdoor flashback, never the reference room']),
])
def test_rules_are_story_independent_and_use_current_scene(place,time,requirements):
    panel={'location':place,'time':time,'scene_id':'new-scene','characters':['new-person'],
           'visual_requirements':requirements,'source_evidence':[{'chunk_id':'a','quote':'story evidence'}],
           'image_text':[{'text':'春日花房','placement':'sign','typography':'black'}]}
    value=contract(panel);prompt=contract_prompt(value)
    assert value['manual_acceptance_required'] and place in prompt and time in prompt
    assert requirements[0] in prompt and 'pseudo-writing' in prompt and 'Dialogue belongs to editable layers' in prompt
    assert '雨夜归书' not in prompt and 'Lin Xia' not in prompt


def test_new_contract_cannot_be_adopted_or_exported_without_review(studio):
    c,p,story=studio;prod,doc=prepared(c,p,story)
    state=c.get(f'/api/production/projects/{p}/state').json();o=state['outputs'][0];meta=o['metadata'];meta['inputs']['generation_contract']={'version':2,'manual_acceptance_required':True,'requirements':['Only a pictorial drawing']}
    with prod.store.db() as db:db.execute('UPDATE panel_outputs SET metadata=?,adopted=0 WHERE id=?',(json.dumps(meta),o['id']))
    doc=c.put('/api/layout/compositions/'+doc['id'],json={'expected_revision':doc['revision'],'data':dict(doc['data'],warnings_acknowledged=True)}).json()
    export={'selections':[{'id':doc['id'],'revision':doc['revision']}],'format':'png','dpi':72}
    assert c.post('/api/production/outputs/'+o['id']+'/adopt',json={}).status_code==409
    assert c.post(f'/api/layout/projects/{p}/exports',json=export).status_code==422
    body={'expected_output_sha256':meta['output_sha256'],'decision':'accept','checks':['text']}
    assert c.post('/api/production/outputs/'+o['id']+'/acceptance',json=body).status_code==422
    body['checks']=list(CHECKS);body['expected_output_sha256']='0'*64
    assert c.post('/api/production/outputs/'+o['id']+'/acceptance',json=body).status_code==409
    body['expected_output_sha256']=meta['output_sha256']
    assert c.post('/api/production/outputs/'+o['id']+'/acceptance',json=body).status_code==200
    assert c.post('/api/production/outputs/'+o['id']+'/adopt',json={}).status_code==200
    assert c.post(f'/api/layout/projects/{p}/exports',json=export).status_code==200
    body['decision']='reject';assert c.post('/api/production/outputs/'+o['id']+'/acceptance',json=body).status_code==200
    assert c.post(f'/api/layout/projects/{p}/exports',json=export).status_code==422


def test_visual_review_does_not_bypass_exact_text_gate(studio):
    c,p,story=studio;prod,doc=prepared(c,p,story)
    state=c.get(f'/api/production/projects/{p}/state').json();o=state['outputs'][0];meta=o['metadata'];meta['inputs']['generation_contract']={'version':2};meta['inputs']['panel']={'data':{'image_text':[{'text':'星空观测','placement':'sign','typography':''}]}}
    with prod.store.db() as db:db.execute('UPDATE panel_outputs SET metadata=? WHERE id=?',(json.dumps(meta),o['id']))
    body={'expected_output_sha256':meta['output_sha256'],'decision':'accept','checks':list(CHECKS)}
    assert c.post('/api/production/outputs/'+o['id']+'/acceptance',json=body).status_code==409
    assert c.post('/api/production/outputs/'+o['id']+'/image-text-review',json={'decision':'accept','observed':['星空观测'],'preservation_confirmed':True}).status_code==200
    assert c.post('/api/production/outputs/'+o['id']+'/acceptance',json=body).status_code==200


def test_rejection_feedback_is_scoped_to_latest_panel_and_style(studio):
    c,p,story=studio;prod,doc=prepared(c,p,story)
    state=c.get(f'/api/production/projects/{p}/state').json();o=next(v for v in state['outputs'] if v['id']=='output-test');meta=o['metadata']
    note='Remove the unwanted logo; retain the single closed object and correct scene.'
    assert c.post('/api/production/outputs/'+o['id']+'/acceptance',json={'expected_output_sha256':meta['output_sha256'],'decision':'reject','note':note}).status_code==200
    with prod.store.db() as db:asset=db.execute('SELECT id FROM assets WHERE entity_id=?',(prod.item('panel-1')['data']['characters'][0],)).fetchone()[0]
    body={'expected_revision':1,'style_id':meta['inputs']['style']['id'],'asset_ids':[asset],'bypass':True}
    queued=c.post('/api/production/panels/panel-1/generate',json=body);assert queued.status_code==200,queued.text
    with prod.store.db() as db:payload=json.loads(db.execute('SELECT input FROM jobs WHERE id=?',(queued.json()['id'],)).fetchone()[0])
    assert payload['generation_contract']['repair_feedback']['note']==note
    assert payload['generation_contract']['repair_feedback']['source_output_id']==o['id']
    other=c.post('/api/production/panels/panel-2/generate',json=body);assert other.status_code==200,other.text
    with prod.store.db() as db:other_payload=json.loads(db.execute('SELECT input FROM jobs WHERE id=?',(other.json()['id'],)).fetchone()[0])
    assert 'repair_feedback' not in other_payload['generation_contract']


def test_native_minimax_aspect_control_uses_adapter_schema():
    from pathlib import Path
    from services.api.providers import ComfyProvider
    graph=json.loads((Path(__file__).resolve().parents[1]/'workflows/minimax-one-reference.json').read_text(encoding='utf-8'))
    mapping={'encoder':'7','reference':'4','noise':'5','save':'10'}
    compiled=ComfyProvider.compile(graph,mapping,['test.png'],'keep source','',1,'test',aspect='landscape')
    assert (compiled['7']['inputs']['width'],compiled['7']['inputs']['height'])==(896,672)
    assert graph['7']['inputs']['width']==672
