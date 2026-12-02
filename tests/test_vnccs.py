import json
from test_production import studio
from test_style_designs import setup,draft,synthetic_output

def test_catalog_is_offline_data_with_pinned_upstream_provenance(studio):
 c,p,_=studio;d=c.get('/api/styles/performance-catalog').json()
 assert len(d['commit'])==40 and d['license']=='MIT'
 assert len(d['items'])==10
 assert len({x['id'] for x in d['items']})==10
 assert sum(x['kind']=='expression' for x in d['items'])==4

def test_performance_requires_confirmed_character_and_rejects_unknown_preset(studio):
 c,p,story=studio;prod,char,bound,asset=setup(c,p,story)
 body={'character_id':char['id'],'expected_revision':char['revision'],'performance_id':'expression-smile'}
 assert c.post(f'/api/styles/projects/{p}/character-designs',json=body).status_code==409
 assert c.post(f'/api/styles/projects/{p}/character-designs',json=body|{'performance_id':'not-valid'}).status_code==422

def test_performance_freezes_confirmed_reference_and_upstream_prompt_without_auto_adoption(studio):
 c,p,story=studio;prod,char,bound,asset=setup(c,p,story);jid,data=draft(c,p,prod,char);oid,sha=synthetic_output(prod,jid,data)
 approved=c.post(f'/api/styles/projects/{p}/character-designs/{oid}/confirm',json={'expected_revision':char['revision'],'output_sha256':sha,'checks':['identity','face','proportions','gesture']}).json()
 body={'character_id':char['id'],'expected_revision':prod.item(char['id'])['revision'],'performance_id':'expression-smile'}
 result=c.post(f'/api/styles/projects/{p}/character-designs',json=body);assert result.status_code==200,result.text
 with prod.store.db() as db:payload=json.loads(db.execute('SELECT input FROM jobs WHERE id=?',(result.json()['id'],)).fetchone()[0])
 assert payload['references'][0]['id']==approved['asset_id']
 assert payload['performance_source']['preset']['source_key']=='smile'
 assert 'ONE character performance' in payload['panel']['data']['image_prompt']
 assert c.post(f'/api/styles/projects/{p}/character-designs',json=body|{'performance_id':'pose-run'}).status_code==409
 assert not payload.get('auto_adopt')
