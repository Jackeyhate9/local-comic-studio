"""Semantic reference bindings and non-destructive reference assets."""
import hashlib
import io
import json
import uuid

from fastapi import APIRouter,HTTPException
from PIL import Image

from .review_schemas import CropRequest,ReferenceBinding,ReferenceProfile
from .store import now

ROLE_ORDER={'identity_face':0,'identity_body':1,'outfit':2,'style':3,'composition':4,'prop':5}


class Consistency:
    def __init__(self,production):
        self.production=production;self.store=production.store
        self.router=APIRouter(prefix='/api/consistency')
        self.routes()

    def asset(self,ident):
        with self.store.db() as db:
            row=db.execute('SELECT a.*,e.project_id,e.kind,e.revision AS owner_revision,e.locked,e.data AS owner_data FROM assets a JOIN entities e ON e.id=a.entity_id WHERE a.id=?',(ident,)).fetchone()
            profile=db.execute('SELECT * FROM reference_profiles WHERE asset_id=?',(ident,)).fetchone()
        if not row:raise HTTPException(404,'参考资产不存在')
        data=dict(row);data['owner_data']=json.loads(data['owner_data'])
        data['profile']=json.loads(profile['data']) if profile else None
        data['profile_revision']=profile['revision'] if profile else 0
        return data

    @staticmethod
    def role_owner(role,kind):
        return (role.startswith('identity_') and kind=='character') or (role=='outfit' and kind=='outfit') or (role=='style' and kind=='style') or (role in ('composition','prop') and kind in ('character','outfit','style','scene','panel','archived_panel'))

    def resolve(self,project,panel,style,bindings):
        if not 1<=len(bindings)<=4 or len({b.asset_id for b in bindings})!=len(bindings):raise HTTPException(422,'需要 1—4 张不重复的参考图')
        ordered=sorted(bindings,key=lambda b:(ROLE_ORDER[b.role],b.character_id or '',b.asset_id))
        references=[];descriptions=[]
        for index,binding in enumerate(ordered):
            asset=self.asset(binding.asset_id)
            if asset['project_id']!=project:raise HTTPException(422,'参考图不属于当前项目')
            if asset['owner_revision']!=binding.source_revision:raise HTTPException(409,'参考资料修订已变化')
            if not asset['profile'] or not asset['profile'].get('confirmed') or asset['profile']['role']!=binding.role:
                raise HTTPException(409,'请先确认每张参考图的实际用途')
            if not self.role_owner(binding.role,asset['kind']):raise HTTPException(422,'用途与资产归属不符')
            target=''
            if binding.role.startswith('identity_'):
                if binding.character_id!=asset['entity_id'] or binding.character_id not in panel['characters']:
                    raise HTTPException(422,'人物参考绑定错误')
                target=asset['owner_data']['name']
            elif binding.role=='outfit':
                if binding.outfit_id!=asset['entity_id'] or binding.outfit_id not in panel['outfit_ids'] or binding.character_id!=asset['owner_data']['character_id']:
                    raise HTTPException(422,'服装必须明确属于画格中的对应角色与服装档案')
                target=self.production.item(binding.character_id,'character',project)['data']['name']
            elif binding.role=='style':
                if binding.style_id!=style['id'] or asset['entity_id']!=style['id']:raise HTTPException(422,'画风参考绑定错误')
                target=style['data']['name']
            if binding.role.startswith('identity_'):
                instruction=f'Identity evidence for {target}. Preserve only identity; do NOT copy pose, clothes, background or put this portrait inside props.'
            elif binding.role=='outfit':instruction=f'Clothing evidence for {target} only; do NOT transfer this face or outfit to any other person.'
            elif binding.role=='style':instruction='Rendering/linework/palette evidence ONLY. Do NOT introduce its characters, outfits, objects or scene.'
            elif binding.role=='prop':instruction='Prop content evidence ONLY. Do not replace the prop with a portrait from other reference slots.'
            else:instruction='Composition/space evidence ONLY. Identity and clothing come from the named character conditions.'
            descriptions.append(f'<image_{index+1}>: {instruction}')
            references.append({k:asset[k] for k in ['id','entity_id','filename','sha256','entity_revision','kind','owner_revision','profile_revision','profile']} | {'role':binding.role,'binding':binding.model_dump(),'slot':index+1})
        return references,'\n'.join(descriptions)

    def routes(self):
        router=self.router
        @router.get('/projects/{project}/references')
        def references(project:str):
            self.production.item(project,'project')
            with self.store.db() as db:
                ids=[r[0] for r in db.execute("SELECT a.id FROM assets a JOIN entities e ON e.id=a.entity_id WHERE e.project_id=? AND e.kind IN ('character','outfit','style','scene','panel') ORDER BY a.created_at",(project,))]
            return [self.asset(ident) for ident in ids]

        @router.put('/assets/{ident}/profile')
        def profile(ident:str,body:ReferenceProfile):
            asset=self.asset(ident)
            if not self.role_owner(body.role,asset['kind']):raise HTTPException(422,'用途与资产归属不符')
            data=body.model_dump(exclude={'expected_revision'})
            if asset['profile'] and 'derived_from' in asset['profile']:data['derived_from']=asset['profile']['derived_from']
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE')
                if db.execute('SELECT locked FROM entities WHERE id=?',(asset['entity_id'],)).fetchone()[0]:raise HTTPException(409,'资产档案已锁定')
                if asset['kind']=='outfit' and self.production.item(asset['owner_data']['character_id'])['locked']:raise HTTPException(409,'所属人物已锁定')
                old=db.execute('SELECT revision FROM reference_profiles WHERE asset_id=?',(ident,)).fetchone()
                revision=old[0] if old else 0
                if revision!=body.expected_revision:raise HTTPException(409,'用途标注版本冲突')
                db.execute('INSERT OR REPLACE INTO reference_profiles VALUES(?,?,?,?)',(ident,revision+1,json.dumps(data,ensure_ascii=False),now()))
            return self.asset(ident)

        @router.post('/assets/{ident}/crop')
        def crop(ident:str,body:CropRequest):
            source=self.asset(ident)
            target=self.production.item(body.target_entity_id or source['entity_id'])
            if target['kind'] not in ('character','outfit','style','scene','panel') or target['project_id']!=source['project_id']:
                raise HTTPException(422,'裁剪目标必须是同项目的视觉档案')
            if target['locked']:raise HTTPException(409,'目标档案已锁定')
            raw=(self.store.root/'assets'/source['filename']).read_bytes()
            if hashlib.sha256(raw).hexdigest()!=source['sha256']:raise HTTPException(409,'原图哈希变化')
            with Image.open(io.BytesIO(raw)) as im:
                width,height=im.size
                box=(int(body.bbox[0]*width),int(body.bbox[1]*height),int(body.bbox[2]*width),int(body.bbox[3]*height))
                if box[2]-box[0]<16 or box[3]-box[1]<16:raise HTTPException(422,'裁剪区域至少 16×16 像素')
                image=im.crop(box).convert('RGB');buffer=io.BytesIO();image.save(buffer,format='PNG');raw=buffer.getvalue();w,h=image.size
            asset_id=str(uuid.uuid4());filename=asset_id+'.png';path=self.store.root/'assets'/filename
            data={'role':'identity_face' if target['kind']=='character' else 'outfit' if target['kind']=='outfit' else 'style' if target['kind']=='style' else 'prop','view':'detail','confirmed':False,'notes':'非破坏裁剪，需确认用途','derived_from':{'asset_id':ident,'sha256':source['sha256'],'bbox':body.bbox}}
            try:
                with self.store.db() as db:
                    db.execute('BEGIN IMMEDIATE')
                    current=db.execute('SELECT * FROM entities WHERE id=?',(target['id'],)).fetchone()
                    if current['locked']:raise HTTPException(409,'目标档案已锁定')
                    if target['kind']=='outfit' and self.production.item(target['data']['character_id'])['locked']:raise HTTPException(409,'所属人物已锁定')
                    path.write_bytes(raw);revision=current['revision']+1
                    db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?)',(asset_id,target['id'],'reference_crop',filename,hashlib.sha256(raw).hexdigest(),w,h,now(),revision))
                    db.execute('UPDATE entities SET revision=?,updated_at=? WHERE id=?',(revision,now(),target['id']))
                    db.execute('INSERT INTO revisions VALUES(?,?,?,?)',(target['id'],revision,current['data'],now()))
                    db.execute('INSERT INTO reference_profiles VALUES(?,?,?,?)',(asset_id,1,json.dumps(data,ensure_ascii=False),now()))
            except Exception:
                path.unlink(missing_ok=True);raise
            return self.asset(asset_id)

        @router.post('/projects/{project}/bindings/preview')
        def preview(project:str,panel_id:str,style_id:str,body:list[ReferenceBinding]):
            panel=self.production.item(panel_id,'panel',project);style=self.production.item(style_id,'style',project)
            refs,prompt=self.resolve(project,panel['data'],style,body)
            return {'references':refs,'condition_prompt':prompt,'native_independent_weights':False,'max_images':4}
