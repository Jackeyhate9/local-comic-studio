"""Explicit, resumable character design drafts before structural-style panels.

Drafts use the existing image queue. Only hash-bound human confirmation can
promote a selected crop into a character asset for that exact style/revision.
"""
import hashlib,io,json,re,uuid,threading
from pathlib import Path
from fastapi import APIRouter,HTTPException
from pydantic import Field,model_validator
from typing import Literal
from PIL import Image
from .schemas import Strict
from .review_schemas import CropRequest
from .project_styles import fingerprint
from .store import now

def structural(binding):
    return (binding or {}).get('reference_policy',{}).get('identity_mode')=='approved_design'

def canvas(aspect):
    size={'portrait':(672,896),'square':(768,768),'landscape':(896,672)}[aspect]
    stream=io.BytesIO();Image.new('RGB',size,'white').save(stream,format='PNG');return stream.getvalue(),size

def shift_references(prompt):
    return re.sub(r'<image_(\d+)>',lambda m:f'<image_{int(m[1])+1}>',prompt)

class DesignRequest(Strict):
    character_id:str
    outfit_id:str|None=None
    expected_revision:int=Field(ge=1)
    seed:int=Field(default=95100,ge=0,le=9007199254740991)
    workflow_id:str='qwen-local'
    note:str=Field(default='',max_length=1000)
    performance_id:str|None=Field(default=None,max_length=80)

def performance_catalog():
    return json.loads((Path(__file__).resolve().parents[2]/'workflows/vnccs/performance.json').read_text(encoding='utf-8'))

class DesignApproval(Strict):
    expected_revision:int=Field(ge=1)
    output_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    checks:list[Literal['identity','face','proportions','gesture']]=Field(min_length=4,max_length=4)
    bbox:list[float]=Field(default_factory=lambda:[0,0,.44,1],min_length=4,max_length=4)
    @model_validator(mode='after')
    def crop_valid(self):
        CropRequest(bbox=self.bbox)
        if set(self.checks)!={'identity','face','proportions','gesture'}:raise ValueError('请核对身份、五官、头身比和动作')
        return self

class RegisterDesign(Strict):
    asset_id:str
    expected_revision:int=Field(ge=1)

class StyleDesigns:
    def __init__(self,production):
        self.p=production;self.store=production.store;self.router=APIRouter(prefix='/api/styles');self.submit_lock=threading.Lock();self.routes()

    def outfits(self,project,character):
        return [o for o in self.store.list('outfit',project) if o['data']['character_id']==character]

    def outfit_hash(self,project,character):
        return fingerprint([{'id':o['id'],'data':o['data']} for o in sorted(self.outfits(project,character),key=lambda o:o['id'])])

    def key(self,character,style_hash):return 'style_character:'+character+':'+style_hash

    def upload_candidate(self,project,ident,db):
        row=db.execute('SELECT value FROM settings WHERE key=?',('uploaded_style_design:'+ident,)).fetchone()
        if not row:raise HTTPException(404,'上传设定不存在')
        result=json.loads(row[0])
        if result['project_id']!=project:raise HTTPException(404,'上传设定不属于当前项目')
        return result

    def approved(self,character,binding,db):
        row=db.execute('SELECT value FROM settings WHERE key=?',(self.key(character['id'],binding['profile_sha256']),)).fetchone()
        if not row:return None
        value=json.loads(row[0])
        if value.get('character_sha256')!=fingerprint(character['data']) or value['outfits_sha256']!=self.outfit_hash(character['project_id'],character['id']):return None
        return value

    def references(self,project,panel,binding):
        result=[]
        with self.store.db() as db:
            for cid in panel['characters']:
                char=self.p.item(cid,'character',project);approved=self.approved(char,binding,db)
                if not approved:raise HTTPException(409,'请先在画风选择区为每个人物生成本画风设定，核对五官、头身比和动作后确认；旧画风全身图不会直接套滤镜')
                a=self.p.consistency.asset(approved['asset_id'])
                if a['entity_id']!=cid or a['sha256']!=approved['asset_sha256']:raise HTTPException(409,'人物画风参考已失效，请重新确认')
                result.append({k:a[k] for k in ['id','entity_id','filename','sha256','entity_revision','kind']}|{'role':'identity_body','design_output_id':approved['output_id'],'design_source':approved.get('source','model_generated'),'design_source_asset_id':approved.get('source_asset_id'),'style_profile_sha256':binding['profile_sha256']})
        return result

    def binding(self,project):
        b=self.p.styles.current(project)
        if not structural(b):raise HTTPException(422,'请先固定一项造型画风')
        return b,self.p.styles.validate(b)

    def routes(self):
        r=self.router
        @r.get('/performance-catalog')
        def catalog():return performance_catalog()
        @r.get('/projects/{project}/character-designs')
        def list_designs(project:str):
            self.p.item(project,'project');b,style=self.binding(project);result=[]
            with self.store.db() as db:
                for char in self.store.list('character',project):
                    candidates=[]
                    for row in db.execute("SELECT o.* FROM panel_outputs o JOIN entities e ON e.id=o.panel_id WHERE e.project_id=? AND e.kind='character_design' ORDER BY o.created_at DESC",(project,)):
                        meta=json.loads(row['metadata']);request=meta['inputs']
                        if request['characters'][0]['id']==char['id'] and fingerprint(request['style']['data'])==b['profile_sha256']:
                            candidates.append({'output_id':row['id'],'asset_id':row['asset_id'],'sha256':meta['output_sha256'],'character_revision':request['characters'][0]['revision'],'stale':fingerprint(request['characters'][0]['data'])!=fingerprint(char['data']) or request.get('outfit_catalog_sha256')!=self.outfit_hash(project,char['id'])})
                            candidates[-1]['performance_label']=request.get('performance_source',{}).get('preset',{}).get('label','基础设定')
                    uploads=[]
                    for row in db.execute("SELECT value FROM settings WHERE key LIKE 'uploaded_style_design:%' AND json_extract(value,'$.project_id')=? AND json_extract(value,'$.data.characters[0].id')=? AND json_extract(value,'$.style_profile_sha256')=? ORDER BY json_extract(value,'$.created_at') DESC",(project,char['id'],b['profile_sha256'])):
                        v=json.loads(row[0]);request=v['data'];uploads.append({'output_id':v['id'],'asset_id':v['asset_id'],'sha256':v['output_sha256'],'character_revision':request['characters'][0]['revision'],'stale':fingerprint(request['characters'][0]['data'])!=fingerprint(char['data']) or request['outfit_catalog_sha256']!=self.outfit_hash(project,char['id']),'source':'uploaded_reference'})
                    jobs=[dict(v) for v in db.execute("SELECT id,status,error FROM jobs WHERE project_id=? AND kind='image' AND json_extract(input,'$.design_request')=1 AND json_extract(input,'$.characters[0].id')=? AND json_extract(input,'$.style_binding.profile_sha256')=? ORDER BY created_at DESC LIMIT 3",(project,char['id'],b['profile_sha256']))]
                    result.append({'character':char,'outfits':self.outfits(project,char['id']),'approved':self.approved(char,b,db),'candidates':uploads[:3]+candidates[:16],'jobs':jobs})
            return {'characters':result,'shape_signature':b.get('shape_signature',''),'style':style['data']['name']}

        @r.post('/projects/{project}/character-designs/from-asset')
        def register(project:str,body:RegisterDesign):
            b,style=self.binding(project);asset=self.p.consistency.asset(body.asset_id)
            if asset['project_id']!=project or asset['kind']!='character' or asset['purpose']!='character_sheet':raise HTTPException(404,'请选择本项目人物的设定图资产')
            char=self.p.item(asset['entity_id'],'character',project);self.p.same_revision(char,body.expected_revision)
            if char['locked']:raise HTTPException(409,'人物档案已锁定')
            data={'design_request':False,'characters':[self.p.snapshot(char)],'style':self.p.snapshot(style),'outfits':[self.p.snapshot(v) for v in self.outfits(project,char['id'])],'outfit_catalog_sha256':self.outfit_hash(project,char['id'])}
            ident='upload-'+str(uuid.uuid5(uuid.NAMESPACE_URL,asset['id']+b['profile_sha256']+fingerprint(char['data'])+data['outfit_catalog_sha256']))
            value={'id':ident,'project_id':project,'asset_id':asset['id'],'output_sha256':asset['sha256'],'style_profile_sha256':b['profile_sha256'],'data':data,'source':'uploaded_reference','created_at':now()}
            with self.store.db() as db:db.execute('INSERT OR IGNORE INTO settings VALUES(?,?)',('uploaded_style_design:'+ident,json.dumps(value,ensure_ascii=False)))
            return value

        @r.post('/projects/{project}/character-designs')
        def create(project:str,body:DesignRequest):
            with self.submit_lock:return create_locked(project,body)

        def create_locked(project:str,body:DesignRequest):
            b,style=self.binding(project);char=self.p.item(body.character_id,'character',project);self.p.same_revision(char,body.expected_revision)
            if char['locked']:raise HTTPException(409,'人物档案已锁定，请先解锁再建立画风设定')
            performance=None;references=[]
            if body.performance_id:
                performance=next((x for x in performance_catalog()['items'] if x['id']==body.performance_id),None)
                if not performance:raise HTTPException(422,'未知人物表演预设')
                references=self.references(project,{'characters':[char['id']]},b)
            outfits=self.outfits(project,char['id'])
            if body.outfit_id:
                outfits=[o for o in outfits if o['id']==body.outfit_id]
                if not outfits:raise HTTPException(422,'设定服装不属于当前人物')
            elif len(outfits)>1:raise HTTPException(422,'人物有多套服装，请明确选择设定服装，不能混合生成')
            if body.workflow_id not in ('qwen-local','minimax-local'):self.p.item(body.workflow_id,'workflow',project)
            workflow=self.p.workflow(body.workflow_id)
            if workflow['graph'][workflow['mapping']['encoder']]['class_type']!='TextEncodeQwenImage21':raise HTTPException(422,'此结构设定流程尚未验证所选工作流，请使用当前已验证的本地参考图工作流')
            with self.store.db() as db:
                active=db.execute("SELECT id,input FROM jobs WHERE project_id=? AND status IN ('queued','running','paused','waiting_resource','waiting_dependencies') AND json_extract(input,'$.design_request')=1 AND json_extract(input,'$.characters[0].id')=? AND json_extract(input,'$.style_binding.profile_sha256')=?",(project,char['id'],b['profile_sha256'])).fetchone()
                if active:
                    previous=json.loads(active['input'])
                    same=(previous.get('performance_id')==body.performance_id and previous['seed']==body.seed and previous.get('design_note','')==body.note and previous['workflow']['sha256']==workflow['sha256'] and previous['characters'][0]['data']==char['data'] and previous.get('outfit_catalog_sha256')==self.outfit_hash(project,char['id']) and [v['id'] for v in previous['outfits']]==[v['id'] for v in outfits])
                    if not same:raise HTTPException(409,'当前人物已有不同输入的设定任务，请等待完成或在任务队列取消后再提交')
                    return {'id':active['id'],'reused':True}
            prompt='Draw FROM SCRATCH on the blank canvas. ORIGINAL character design board with THREE studies of the SAME character from the supplied Character Bible: LEFT a complete front standing full body including feet; UPPER RIGHT a large surprised face close-up; LOWER RIGHT a complete full-body action study lunging to catch a falling blank object. No labels, written text, speech bubbles or panel borders. Use the target facial abstraction and head/body construction in all studies. Preserve the supplied age, identity anchors and outfits, do not invent a different character. This is a character-design draft, never a story event.'
            panel={'characters':[char['id']],'outfit_ids':[],'location':'character design board','time':'not a story event','scene_id':'character-design','image_aspect':'landscape','image_text':[],'source_evidence':[], 'image_prompt':prompt,'negative_prompt':'labels, words, watermark, style mixing', 'camera_shot':'character studies','camera_angle':'front and action','composition':'standing body left, close-up upper right, action lower right','character_pose':'standing and lunging studies','facial_expression':'neutral and surprised studies','action':'character design studies','background':'white','lighting':'graphic style values','continuity':'same character across studies'}
            if body.note:panel['image_prompt']+='\nManual correction note (must preserve the Bible identity and selected drawing language): '+json.dumps(body.note,ensure_ascii=False)
            if performance:
                panel.update(image_prompt='Create ONE character performance study, not a comic page or character sheet. '+performance['prompt']+' Preserve the confirmed reference identity, age, hairstyle, outfit and drawing grammar. Plain background. No labels, text or bubbles.',composition='one subject only',action=performance['prompt'],character_pose=performance['prompt'],facial_expression=performance['prompt'] if performance['kind']=='expression' else 'natural',camera_shot='close-up' if performance['kind'] in ('expression','view') else 'full body')
            design=self.store.write('character_design',project,{'character_id':char['id'],'style_profile_sha256':b['profile_sha256']})
            payload={'panel':{'id':design['id'],'kind':'character_design','revision':1,'data':panel},'style':self.p.snapshot(style),'characters':[self.p.snapshot(char)],'outfits':[self.p.snapshot(o) for o in outfits],'outfit_catalog_sha256':self.outfit_hash(project,char['id']),'references':[],'condition_prompt':'','workflow':workflow,'seed':body.seed,'config':self.p.settings().model_dump(),'bypass':False,'edit_output_id':None,'style_binding':b,'design_request':True,'manual_adoption':True,'generation_contract':{'version':2,'manual_acceptance_required':True,'image_aspect':'landscape','purpose':'character_design'}}
            payload['design_note']=body.note
            payload.update(performance_id=body.performance_id)
            if performance:
                payload.update(references=references,condition_prompt='<image_1> is the confirmed character identity and drawing grammar. Change only the requested performance.',performance_source={'repository':performance_catalog()['source'],'commit':performance_catalog()['commit'],'preset':performance})
                if performance['kind'] in ('expression','view'):payload['generation_contract']['image_aspect']='square'
            return self.p.enqueue(project,'image',payload)

        @r.post('/projects/{project}/character-designs/{output}/confirm')
        def confirm(project:str,output:str,body:DesignApproval):
            b,_=self.binding(project)
            if output.startswith('upload-'):
                # Uploaded references have no model job and no panel_outputs row.
                with self.store.db() as db:uploaded=self.upload_candidate(project,output,db)
                data=uploaded['data'];meta={'output_sha256':uploaded['output_sha256']};o={'asset_id':uploaded['asset_id']};cid=data['characters'][0]['id'];source_kind='uploaded_reference'
            else:
                o=self.p.review.output(output);meta=o['metadata'];data=meta['inputs'];owner=self.p.item(o['panel_id'],'character_design',project)
                if not data.get('design_request'):raise HTTPException(422,'请选择人物设定候选')
                cid=owner['data']['character_id'];source_kind='model_generated'
            if fingerprint(data['style']['data'])!=b['profile_sha256']:raise HTTPException(409,'设定不属于当前固定画风')
            asset=self.p.consistency.asset(o['asset_id']);path=(self.store.root/'assets'/asset['filename']).resolve();asset_root=(self.store.root/'assets').resolve()
            if path.parent!=asset_root or not path.is_file():raise HTTPException(422,'设定图片不可用')
            raw=path.read_bytes()
            if body.output_sha256!=meta['output_sha256'] or hashlib.sha256(raw).hexdigest()!=body.output_sha256:raise HTTPException(409,'设定图片已变化，请重新查看')
            # A monochrome shape reference is valid for color output; references
            # are deliberately grayscaled and final output color is checked separately.
            if b.get('constraints',{}).get('monochrome') and self.p.styles.check_asset(asset['id'],b)['status']=='fail':raise HTTPException(409,'黑白颜色泄漏，请保留候选并手动修订')
            with Image.open(io.BytesIO(raw)) as source_image:
                x1,y1,x2,y2=body.bbox;crop=(round(x1*source_image.width),round(y1*source_image.height),round(x2*source_image.width),round(y2*source_image.height))
                if crop[2]-crop[0]<32 or crop[3]-crop[1]<32:raise HTTPException(422,'人物参考裁剪太小')
                pic=source_image.crop(crop).convert('RGB');stream=io.BytesIO();pic.save(stream,format='PNG');derived=stream.getvalue();size=pic.size
            aid=str(uuid.uuid4());filename=aid+'.png';dest=asset_root/filename
            try:
                with self.store.db() as db:
                    db.execute('BEGIN IMMEDIATE');current=self.p.item(cid,'character',project);self.p.same_revision(current,body.expected_revision)
                    if current['locked']:raise HTTPException(409,'人物档案已锁定')
                    if fingerprint(current['data'])!=fingerprint(data['characters'][0]['data']):raise HTTPException(409,'人物档案已变化，请重新生成设定')
                    if self.outfit_hash(project,cid)!=data.get('outfit_catalog_sha256'):raise HTTPException(409,'服装档案已变化，请重新生成设定')
                    if self.p.styles.current(project,db)['profile_sha256']!=b['profile_sha256']:raise HTTPException(409,'固定画风已变化')
                    dest.write_bytes(derived);revision=current['revision']+1;stamp=now();sha=hashlib.sha256(derived).hexdigest()
                    db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?)',(aid,cid,'character_sheet',filename,sha,*size,stamp,revision))
                    encoded=json.dumps(current['data'],ensure_ascii=False);db.execute('UPDATE entities SET revision=?,updated_at=? WHERE id=?',(revision,stamp,cid));db.execute('INSERT INTO revisions VALUES(?,?,?,?)',(cid,revision,encoded,stamp))
                    db.execute('INSERT OR REPLACE INTO approvals VALUES(?,?,?,?,?,?)',(project,'character',cid,revision,'confirmed',stamp))
                    value={'asset_id':aid,'asset_sha256':sha,'output_id':output,'output_sha256':body.output_sha256,'character_revision':revision,'character_sha256':fingerprint(current['data']),'outfits_sha256':self.outfit_hash(project,cid),'style_profile_sha256':b['profile_sha256'],'checks':body.checks,'bbox':body.bbox,'confirmed_at':stamp}
                    value.update(source=source_kind,source_asset_id=o['asset_id'])
                    db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(self.key(cid,b['profile_sha256']),json.dumps(value,ensure_ascii=False)))
                return value
            except BaseException:
                dest.unlink(missing_ok=True);raise
