import json,struct,asyncio,io
from PIL import Image
from pathlib import Path
import pytest
from test_production import studio,prepare_page

def tensor(path,keys):
 path.parent.mkdir(parents=True,exist_ok=True);offset=0;header={}
 for key,shape in keys.items():
  size=4
  for n in shape:size*=n
  header[key]={'dtype':'F32','shape':shape,'data_offsets':[offset,offset+size]};offset+=size
 raw=json.dumps(header).encode();path.write_bytes(struct.pack('<Q',len(raw))+raw+bytes(offset))

def local(c,tmp_path):
 engine=c.app.state.production.style_engine;root=tmp_path/'models'
 (engine.store.root/'style-engine-roots.json').write_text(json.dumps([str(root)]))
 base=c.app.state.production.workflow('qwen-local')['graph']['1']['inputs']['unet_name']
 tensor(root/'diffusion_models'/base,{'transformer_blocks.0.attn.to_k.weight':[2,2]})
 tensor(root/'loras'/'style.safetensors',{'diffusion_model.transformer_blocks.0.attn.to_k.lora_A.weight':[1,2],'diffusion_model.transformer_blocks.0.attn.to_k.lora_B.weight':[2,1]})
 return engine,root

def body(weight=.6):return {'name':'Test','workflow_id':'qwen-local','loras':[{'filename':'style.safetensors','weight':weight}]}

def test_workflow_first_package_versions_weights_and_graph(studio,tmp_path):
 c,p,_=studio;engine,root=local(c,tmp_path);a=c.post(f'/api/style-engine/projects/{p}/packages',json=body()).json()
 assert a['data']['verification']=='unverified'
 graph=engine.compile(a)['graph'];assert graph['style_engine_0']['inputs']['strength_model']==.6
 assert graph['6']['inputs']['model']==['style_engine_0',0]
 copied=c.post(f'/api/style-engine/projects/{p}/packages',json=body(0)|{'parent_id':a['id']}).json();assert copied['id']!=a['id']
 assert c.get(f'/api/style-engine/projects/{p}/packages/{a["id"]}/export').json()['loras'][0]['weight']==.6
 assert c.put(f'/api/style-engine/projects/{p}/packages/{a["id"]}/favorite',json={'favorite':True}).status_code==200
 assert c.get(f'/api/style-engine/projects/{p}/packages').json()['items'][0]['favorite']

def test_rejects_mismatch_traversal_and_incompatible_step_override(studio,tmp_path):
 c,p,_=studio;engine,root=local(c,tmp_path)
 bad=body();bad['loras'][0]['filename']='../outside.safetensors';assert c.post(f'/api/style-engine/projects/{p}/packages',json=bad).status_code==422
 tensor(root/'loras'/'wrong.safetensors',{'other_architecture.lora_A.weight':[1,4]})
 bad=body();bad['loras'][0]['filename']='wrong.safetensors';assert c.post(f'/api/style-engine/projects/{p}/packages',json=bad).status_code==422
 assert c.post(f'/api/style-engine/projects/{p}/packages',json=body()|{'steps':12}).status_code==422
 result=c.post(f'/api/style-engine/projects/{p}/packages',json=body()|{'steps':12,'scheduler':'karras'});assert result.status_code==200
 assert engine.compile(result.json())['graph']['21']['inputs']['steps']==12

def test_scope_freeze_file_change_and_project_binding(studio,tmp_path):
 c,p,story=studio;engine,root=local(c,tmp_path);package=c.post(f'/api/style-engine/projects/{p}/packages',json=body()).json()
 assert c.put(f'/api/style-engine/projects/{p}/binding',json={'package_id':package['id'],'expected_revision':0}).status_code==200
 assert engine.freeze(p,'qwen-local')['snapshot']['files'][1]['sha256']
 with pytest.raises(Exception):engine.freeze(p,'minimax-local')
 other=c.post('/api/projects',json={'data':{'name':'Other'}}).json()['id']
 assert c.put(f'/api/style-engine/projects/{other}/binding',json={'package_id':package['id'],'expected_revision':0}).status_code==404
 assert c.put(f'/api/style-engine/projects/{p}/binding',json={'package_id':None,'expected_revision':0}).status_code==409
 (root/'loras'/'style.safetensors').write_bytes(b'changed')
 with pytest.raises(Exception):engine.freeze(p,'qwen-local')

def test_regular_generation_freezes_engine_and_refuses_old_adoption(studio,tmp_path,monkeypatch):
 c,p,story=studio;prod,a,person,style,asset,panel,raw=prepare_page(c,p,story);engine,root=local(c,tmp_path)
 package=c.post(f'/api/style-engine/projects/{p}/packages',json=body()).json();c.put(f'/api/style-engine/projects/{p}/binding',json={'package_id':package['id'],'expected_revision':0})
 result=c.post('/api/production/panels/panel-1/generate',json={'expected_revision':1,'style_id':style['id'],'asset_ids':[asset],'bypass':True});assert result.status_code==200,result.text
 with prod.store.db() as db:data=json.loads(db.execute('SELECT input FROM jobs WHERE id=?',(result.json()['id'],)).fetchone()[0])
 assert data['style_engine']['package_id']==package['id']
 assert data['workflow']['graph']['style_engine_0']['class_type']=='LoraLoaderModelOnly'
 assert not engine.matches(p,{'inputs':{}})
 from services.api.providers import ComfyProvider
 uploaded=[]
 async def preflight(self,*args):return None
 async def upload(self,path):uploaded.append(path.read_bytes());raise RuntimeError('blank canvas reached')
 monkeypatch.setattr(ComfyProvider,'preflight',preflight);monkeypatch.setattr(ComfyProvider,'upload',upload)
 with pytest.raises(RuntimeError,match='blank canvas'):
  asyncio.run(prod.image({'id':result.json()['id'],'project_id':p,'external_id':None},data,{}))
 with Image.open(io.BytesIO(uploaded[0])) as im:assert im.getextrema()==((255,255),)*3

def test_information_page_lists_local_compatible_files_without_comfy(studio,tmp_path):
 c,p,_=studio;engine,root=local(c,tmp_path)
 tensor(root/'loras'/'other-base.safetensors',{'wrong.lora_A.weight':[1,3],'wrong.lora_B.weight':[3,1]})
 result=c.get(f'/api/style-engine/projects/{p}/options');assert result.status_code==200,result.text
 assert result.json()['loras']==['style.safetensors']
 assert result.json()['excluded_count']==1

def test_information_mode_blocks_jobs_without_inserting_queue_rows(studio,monkeypatch):
 c,p,_=studio;prod=c.app.state.production
 before=c.get(f'/api/projects/{p}/jobs').json();monkeypatch.setenv('STUDIO_INFORMATION_ONLY','1')
 assert c.get('/api/health').json()['information_only']
 from fastapi import HTTPException
 with pytest.raises(HTTPException) as exc:prod.enqueue(p,'image',{})
 assert exc.value.status_code==423
 assert c.get(f'/api/projects/{p}/jobs').json()==before
 monkeypatch.delenv('STUDIO_INFORMATION_ONLY');(prod.store.root/'.information-only').touch()
 with pytest.raises(HTTPException):prod.enqueue(p,'image',{})

def test_import_rejects_changed_hash_and_malformed_safetensors(studio,tmp_path):
 c,p,_=studio;engine,root=local(c,tmp_path)
 package=c.post(f'/api/style-engine/projects/{p}/packages',json=body()).json()
 manifest=c.get(f'/api/style-engine/projects/{p}/packages/{package["id"]}/export').json();manifest['loras'][0]['sha256']='0'*64
 assert c.post(f'/api/style-engine/projects/{p}/packages',json=manifest).status_code==409
 raw=json.dumps({'bad':{'shape':'invalid','data_offsets':[0,0]}}).encode();(root/'loras'/'style.safetensors').write_bytes(struct.pack('<Q',len(raw))+raw)
 assert c.post(f'/api/style-engine/projects/{p}/packages',json=body()).status_code==422
