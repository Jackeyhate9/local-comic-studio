"""Workflow-first local Style Packages; no downloads or model-environment writes."""
import copy,hashlib,json,struct,uuid
from pathlib import Path
from typing import Literal
from fastapi import APIRouter,HTTPException
from fastapi.responses import JSONResponse
from pydantic import Field
from .schemas import Strict
from .project_styles import fingerprint

def file_hash(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(8*1024*1024),b''):h.update(block)
    return h.hexdigest()

def _header(path):
    with path.open('rb') as f:
        raw=f.read(8)
        if len(raw)!=8:raise ValueError('Safetensors 头缺失')
        size=struct.unpack('<Q',raw)[0]
        if not 2<=size<=32*1024*1024:raise ValueError('Safetensors 头大小无效')
        d=json.loads(f.read(size))
    if not isinstance(d,dict):raise ValueError('Safetensors 头必须是对象')
    end=path.stat().st_size-8-size
    for k,v in d.items():
        if k=='__metadata__':continue
        if not isinstance(v,dict) or not isinstance(v.get('shape'),list) or any(not isinstance(n,int) or n<0 for n in v['shape']):raise ValueError('Safetensors 张量形状无效')
        a,b=v['data_offsets']
        if not 0<=a<=b<=end:raise ValueError('Safetensors 张量越界')
    return d

def header(path):
    try:return _header(path)
    except (ValueError,KeyError,TypeError,OSError,struct.error) as exc:raise HTTPException(422,'Safetensors 文件结构无效或不可读取') from exc

def compatible_layers(lora,base):
    keys=[k for k in lora if k.endswith('.lora_A.weight')]
    if {k.replace('.lora_A.weight','.lora_B.weight') for k in keys}!={k for k in lora if k.endswith('.lora_B.weight')}:return 0
    for key in keys:
        target=key.removeprefix('diffusion_model.').replace('.lora_A.weight','.weight');other=key.replace('.lora_A.weight','.lora_B.weight')
        a=lora[key].get('shape',[]);b=lora.get(other,{}).get('shape',[]);shape=base.get(target,{}).get('shape',[])
        if len(a)!=2 or len(b)!=2 or len(shape)!=2 or a[0]!=b[1] or a[1]!=shape[1] or b[0]!=shape[0]:return 0
    return len(keys)

class Lora(Strict):
    filename:str=Field(min_length=1,max_length=300)
    weight:float=Field(default=.6,ge=-2,le=2)
    trigger:str=Field(default='',max_length=500)
    source:str=Field(default='',max_length=2000)
    license:str=Field(default='unknown',max_length=2000)
    sha256:str|None=Field(default=None,pattern='^[a-f0-9]{64}$')

class Package(Strict):
    name:str=Field(min_length=1,max_length=120)
    description:str=Field(default='',max_length=2000)
    workflow_id:str
    loras:list[Lora]=Field(min_length=1,max_length=4)
    positive:str=Field(default='',max_length=4000)
    negative:str=Field(default='',max_length=2000)
    sampler:str=Field(default='euler',max_length=80)
    scheduler:Literal['workflow','normal','simple','karras']='workflow'
    steps:int=Field(default=8,ge=1,le=60)
    cfg:float=Field(default=1,ge=0,le=20)
    parent_id:str|None=None
    base_sha256:str|None=Field(default=None,pattern='^[a-f0-9]{64}$')
    workflow_sha256:str|None=Field(default=None,pattern='^[a-f0-9]{64}$')
    base_source:str=Field(default='',max_length=2000)
    base_license:str=Field(default='unknown',max_length=2000)
    preview_asset_id:str|None=None
    reference_asset_ids:list[str]=Field(default_factory=list,max_length=3)

class Bind(Strict):
    package_id:str|None=None
    expected_revision:int=Field(ge=0)

class Favorite(Strict):
    favorite:bool

class StyleEngine:
    def __init__(self,p):
        self.p=p;self.store=p.store;self.router=APIRouter(prefix='/api/style-engine');self.routes()

    def path(self,folder,name):
        config=self.store.root/'style-engine-roots.json'
        roots=json.loads(config.read_text(encoding='utf-8')) if config.exists() else []
        for root in roots:
            base=(Path(root)/folder).resolve();path=(base/name).resolve()
            if path.is_relative_to(base) and path.suffix=='.safetensors' and path.is_file():return path
        raise HTTPException(422,'模型不在已登记本地目录中，或不是 Safetensors')

    def workflow(self,project,ident):
        if ident not in ('qwen-local','minimax-local'):self.p.item(ident,'workflow',project)
        w=self.p.workflow(ident);loaders=[(i,n) for i,n in w['graph'].items() if n['class_type']=='UNETLoader']
        if len(loaders)!=1 or any(n['class_type'].startswith('LoraLoader') for n in w['graph'].values()):raise HTTPException(422,'P0 需要单底模、未内嵌 LoRA 的工作流；请将 LoRA 在画风包中独立配置')
        return w,loaders[0][0],loaders[0][1]['inputs']['unet_name']

    def binding(self,project,db=None):
        if db is None:
            with self.store.db() as c:return self.binding(project,c)
        row=db.execute('SELECT value FROM settings WHERE key=?',('style_engine:'+project,)).fetchone()
        return json.loads(row[0]) if row else {'revision':0,'package_id':None}

    def compile(self,package):
        data=package['data'];graph=copy.deepcopy(data['workflow']['graph']);source=data['model_node'];tail=[source,0]
        if not {'CFGGuider','KSamplerSelect','ManualSigmas'} <= {n['class_type'] for n in graph.values()}:raise HTTPException(422,'当前 P0 编译器需要 CFGGuider、KSamplerSelect 与 ManualSigmas 映射，不会忽略采样参数')
        original=list(graph)
        for index,lora in enumerate(data['manifest']['loras']):
            ident='style_engine_'+str(index)
            while ident in graph:ident='_'+ident
            graph[ident]={'class_type':'LoraLoaderModelOnly','inputs':{'model':tail,'lora_name':lora['filename'],'strength_model':lora['weight']}};tail=[ident,0]
        for ident in original:
            for k,v in list(graph[ident]['inputs'].items()):
                if v==[source,0]:graph[ident]['inputs'][k]=tail
            cls=graph[ident]['class_type'];inputs=graph[ident]['inputs'];m=data['manifest']
            if cls=='CFGGuider':inputs['cfg']=m['cfg']
            if cls=='KSamplerSelect':inputs['sampler_name']=m['sampler']
            if cls=='ManualSigmas':
                if m['scheduler']=='workflow':
                    if len(inputs['sigmas'].split(','))-1!=m['steps']:raise HTTPException(422,'固定 Sigma 工作流的 Steps 不匹配，请保留原步数或选择明确 Scheduler')
                else:graph[ident]={'class_type':'BasicScheduler','inputs':{'model':tail,'scheduler':m['scheduler'],'steps':m['steps'],'denoise':1.0}}
        return dict(data['workflow'],graph=graph,sha256=fingerprint(graph))

    def freeze(self,project,workflow_id):
        b=self.binding(project)
        if not b['package_id']:return None
        package=self.p.item(b['package_id'],'style_package',project);d=package['data']
        if workflow_id!=d['manifest']['workflow_id']:raise HTTPException(409,'请使用项目画风包指定工作流，或先显式更换画风包')
        for model in d['files']:
            if file_hash(self.path(model['folder'],model['filename']))!=model['sha256']:raise HTTPException(409,'画风包模型文件已改变，请建立新版本')
        references=[]
        for aid in d['manifest']['reference_asset_ids']:
            a=self.p.consistency.asset(aid)
            if a['project_id']!=project or a['kind']!='style':raise HTTPException(409,'画风包参考图已失效')
            references.append({k:a[k] for k in ('id','entity_id','filename','sha256','entity_revision','kind')})
        return {'package_id':package['id'],'manifest_sha256':fingerprint(d),'snapshot':d,'binding_revision':b['revision'],'reference_assets':references}

    def matches(self,project,metadata,db=None):
        binding=self.binding(project,db)
        return not binding['package_id'] or (metadata.get('inputs',{}).get('style_engine') or {}).get('package_id')==binding['package_id']

    def routes(self):
        r=self.router
        @r.get('/projects/{project}/options')
        def options(project:str,workflow_id:str='qwen-local'):
            self.p.item(project,'project');w,node,base=self.workflow(project,workflow_id)
            # Information pages work offline and never contact a model runtime.
            config=self.store.root/'style-engine-roots.json';roots=json.loads(config.read_text(encoding='utf-8')) if config.exists() else []
            names=sorted({str(p.relative_to(Path(root)/'loras')) for root in roots for p in (Path(root)/'loras').rglob('*.safetensors')})
            base_header=header(self.path('diffusion_models',base));compatible=[]
            for name in names:
                if 'nsfw' in name.casefold():continue
                try:
                    if compatible_layers(header(self.path('loras',name)),base_header):compatible.append(name)
                except (HTTPException,ValueError,KeyError,TypeError,OSError):continue
            return {'base_model':base,'workflow_sha256':w['sha256'],'loras':compatible,'compatibility':'tensor_precheck_only','excluded_count':len(names)-len(compatible),'workflows':[{'id':i,'name':self.p.workflow(i)['name']} for i in ('qwen-local','minimax-local')]+[{'id':x['id'],'name':x['data'].get('name',x['id'])} for x in self.store.list('workflow',project)]}
        @r.get('/projects/{project}/packages')
        def packages(project:str):
            self.p.item(project,'project')
            with self.store.db() as db:favorites={x[0] for x in db.execute("SELECT key FROM settings WHERE key LIKE 'style_favorite:%' AND value='true'")}
            return {'items':[dict(x,favorite='style_favorite:'+x['id'] in favorites) for x in self.store.list('style_package',project)],'binding':self.binding(project)}
        @r.post('/projects/{project}/packages')
        def create(project:str,body:Package):
            self.p.item(project,'project');w,node,base=self.workflow(project,body.workflow_id)
            if body.parent_id:self.p.item(body.parent_id,'style_package',project)
            base_path=self.path('diffusion_models',base);base_header=header(base_path);files=[{'folder':'diffusion_models','filename':base,'sha256':file_hash(base_path)}]
            if body.base_sha256 and body.base_sha256!=files[0]['sha256']:raise HTTPException(409,'底模哈希与清单不符')
            if body.workflow_sha256 and body.workflow_sha256!=w['sha256']:raise HTTPException(409,'工作流版本与清单不符')
            for aid in [x for x in [body.preview_asset_id,*body.reference_asset_ids] if x]:
                a=self.p.consistency.asset(aid)
                if a['project_id']!=project or a['kind']!='style':raise HTTPException(422,'预览与画风参考必须是本项目画风资产')
            for lora in body.loras:
                path=self.path('loras',lora.filename);d=header(path);matched=compatible_layers(d,base_header)
                if not matched:raise HTTPException(422,'LoRA 张量与所选工作流底模不匹配，或尚无可验证的兼容适配器')
                files.append({'folder':'loras','filename':lora.filename,'sha256':file_hash(path),'matched_layers':matched,'metadata':d.get('__metadata__',{})})
                if lora.sha256 and lora.sha256!=files[-1]['sha256']:raise HTTPException(409,'LoRA 哈希与清单不符')
            data={'schema_version':'1','manifest':body.model_dump(),'workflow':w,'model_node':node,'base_model':base,'files':files,'verification':'unverified','compatibility':'tensor_precheck_only'}
            data['manifest'].update(base_sha256=files[0]['sha256'],workflow_sha256=w['sha256'])
            for lora,file in zip(data['manifest']['loras'],files[1:]):lora['sha256']=file['sha256']
            candidate={'data':data};self.compile(candidate)
            return self.store.write('style_package',project,data)
        @r.put('/projects/{project}/binding')
        def bind(project:str,body:Bind):
            self.p.item(project,'project')
            if body.package_id:self.p.item(body.package_id,'style_package',project)
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE');old=self.binding(project,db)
                if old['revision']!=body.expected_revision:raise HTTPException(409,'画风包绑定已变化')
                value={'package_id':body.package_id,'revision':old['revision']+1};db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('style_engine:'+project,json.dumps(value)))
            return value
        @r.get('/projects/{project}/packages/{ident}/export')
        def export(project:str,ident:str):return JSONResponse(dict(self.p.item(ident,'style_package',project)['data']['manifest'],parent_id=None),headers={'Content-Disposition':'attachment; filename="style-package-'+str(uuid.UUID(ident))+'.json"'})
        @r.put('/projects/{project}/packages/{ident}/favorite')
        def favorite(project:str,ident:str,body:Favorite):
            self.p.item(ident,'style_package',project)
            with self.store.db() as db:db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('style_favorite:'+ident,json.dumps(body.favorite)))
            return {'favorite':body.favorite}
