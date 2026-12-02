"""Curated era search and immutable project rendering profiles. Never changes models."""
import hashlib
import json
import uuid
import io
import re
from functools import lru_cache
from pathlib import Path
from fastapi import APIRouter,HTTPException,Query
from fastapi.responses import FileResponse
from pydantic import Field,model_validator
from .schemas import Strict,Style
from .store import now
from PIL import Image
from typing import Literal


def palette_check(raw,binding):
    constraints=(binding or {}).get('constraints',{})
    if not constraints.get('monochrome') and not constraints.get('require_color'):
        return {'status':'unknown','scope':'no deterministic palette constraint; full style requires human review'}
    with Image.open(io.BytesIO(raw)) as source:
        rgb=source.convert('RGB').resize((128,128)).tobytes()
        pixels=list(zip(rgb[0::3],rgb[1::3],rgb[2::3]))
    fraction=sum(max(p)-min(p)>12 for p in pixels)/len(pixels)
    if constraints.get('require_color'):
        return {'status':'pass' if fraction>=0.02 else 'fail','scope':'color presence only; not palette accuracy or full style verification','color_fraction':round(fraction,5),'min_color_fraction':0.02,'channel_spread_threshold':12}
    return {'status':'fail' if fraction>0.01 else 'pass','scope':'monochrome palette only; not identity or full style verification','color_fraction':round(fraction,5),'max_color_fraction':0.01,'channel_spread_threshold':12}


def rendering_contract(profile):
    return 'RENDERING CONTRACT FOR THE ENTIRE IMAGE, overriding the rendering and colors of identity references: '+ '\n'.join(k.upper()+': '+profile.get(k,'') for k in ['rendering','linework','color_palette','lighting','texture','character_rendering','background_rendering'])


def monochrome_description(text):
    """Translate incidental color instructions, never the source assets or exact lettering."""
    text=re.sub(r'\b(?:teal|turquoise|green|red|yellow|amber|blue|orange|pink|purple|brown|warm[- ]yellow|golden)\b','gray',text,flags=re.I)
    return re.sub(r'青绿色|青绿|绿色|红色|暖黄|黄色|蓝色|橙色|粉色|紫色|棕色|琥珀色','灰色',text)


def fingerprint(profile):
    return hashlib.sha256(json.dumps(profile,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


@lru_cache(maxsize=1)
def library():
    data=json.loads((Path(__file__).resolve().parents[2]/'workflows/style-catalog.json').read_text(encoding='utf8'))
    for entry in data['entries']:Style.model_validate(entry['profile'])
    if len({e['id'] for e in data['entries']})!=len(data['entries']):raise ValueError('画风目录 ID 重复')
    return data


def variant(entry,color_mode):
    """Drawing grammar is shared; color treatment is a separate immutable variant."""
    if entry.get('family')!='structural':return dict(entry)
    value=json.loads(json.dumps(entry));value['color_mode']=color_mode
    if color_mode=='color':
        value['profile']['rendering']='Original full-color sequential-art character design. Redraw structure using this drawing grammar; retain expressive ink contours.'
        value['profile']['color_palette']=entry['color_treatment']['palette']
        value['profile']['lighting']=entry['color_treatment']['lighting']
        value['profile']['negative_constraints']=', '.join(p.strip() for p in value['profile']['negative_constraints'].split(',') if p.strip()!='color tint')
        value['constraints']={'require_color':True}
    value['preview_scope']='本地模型彩色单格' if color_mode=='color' else '黑白造型设定验证'
    return value


def preview_path(ident,color_mode='color'):
    if ident not in {e['id'] for e in library()['entries']}:raise HTTPException(404)
    entry=next(e for e in library()['entries'] if e['id']==ident)
    suffix='-color' if entry.get('family')=='structural' and color_mode=='color' else ''
    return Path(__file__).resolve().parents[2]/'docs/style-era-validation/previews'/(ident+suffix+'.png')


def output_style_hash(metadata):
    profile=metadata.get('inputs',{}).get('style',{}).get('data')
    return fingerprint(profile) if profile else None


class BindStyle(Strict):
    expected_revision:int=Field(ge=0)
    catalog_id:str|None=Field(default=None,max_length=100)
    existing_style_id:str|None=Field(default=None,max_length=100)
    color_mode:Literal['color','monochrome']|None=None
    @model_validator(mode='after')
    def one_source(self):
        if bool(self.catalog_id)==bool(self.existing_style_id):raise ValueError('请选择一个画风来源')
        if self.existing_style_id and self.color_mode:raise ValueError('自定义画风请直接编辑其配色档案')
        return self


class ProjectStyles:
    def __init__(self,production):
        self.production=production;self.store=production.store
        self.router=APIRouter(prefix='/api/styles');self.routes()

    def current(self,project,db=None):
        if db is None:
            with self.store.db() as connection:return self.current(project,connection)
        row=db.execute('SELECT value FROM settings WHERE key=?',('project_style:'+project,)).fetchone()
        return json.loads(row[0]) if row else None

    def validate(self,binding,db=None):
        if db is None:
            with self.store.db() as connection:return self.validate(binding,connection)
        row=db.execute('SELECT * FROM entities WHERE id=?',(binding['style_id'],)).fetchone()
        if not row or row['project_id']!=binding['project_id'] or row['kind']!='style' or not row['locked'] or row['revision']!=binding['style_revision'] or fingerprint(json.loads(row['data']))!=binding['profile_sha256']:
            raise HTTPException(409,'固定画风已变化或失效，请在画风管理器重新固定')
        return self.store.entity(row)

    def status(self,project):
        binding=self.current(project)
        if not binding:return {'binding':None,'valid':True,'outdated_adopted':0}
        try:self.validate(binding)
        except HTTPException as exc:return {'binding':binding,'valid':False,'outdated_adopted':0,'error':exc.detail}
        with self.store.db() as db:
            rows=db.execute('SELECT o.metadata FROM panel_outputs o JOIN entities e ON e.id=o.panel_id WHERE e.project_id=? AND o.adopted=1',(project,)).fetchall()
        return {'binding':binding,'valid':True,'outdated_adopted':sum(output_style_hash(json.loads(r[0]))!=binding['profile_sha256'] for r in rows)}

    def resolve(self,project,style_id):
        binding=self.current(project)
        if binding:
            style=self.validate(binding)
            if style_id!=binding['style_id']:raise HTTPException(409,'本项目已固定画风，请使用固定画风或先在画风管理器更换')
        else:style=self.production.item(style_id,'style',project)
        return style,binding

    def matches(self,project,profile,db=None):
        binding=self.current(project,db)
        if binding:self.validate(binding,db)
        return not binding or fingerprint(profile)==binding['profile_sha256']

    def check_asset(self,asset_id,binding,db=None):
        if not binding or not any(binding.get('constraints',{}).get(k) for k in ('monochrome','require_color')):return palette_check(b'',binding)
        if db is None:
            with self.store.db() as connection:return self.check_asset(asset_id,binding,connection)
        asset=db.execute('SELECT filename,sha256 FROM assets WHERE id=?',(asset_id,)).fetchone()
        if not asset:raise HTTPException(404,'画风检查素材不存在')
        root=(self.store.root/'assets').resolve();path=(root/asset['filename']).resolve()
        if path.parent!=root:raise HTTPException(422,'素材路径无效')
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=asset['sha256']:raise HTTPException(409,'素材文件已变化')
        return palette_check(raw,binding)

    def routes(self):
        r=self.router
        @r.get('/catalog')
        def catalog(q:str=Query(default='',max_length=120),era:str=Query(default='',max_length=20),family:str=Query(default='',pattern='^(|structural|legacy)$'),color_mode:Literal['color','monochrome']='color'):
            data=library();entries=data['entries'];terms=q.casefold().split()
            eras=sorted({e['era'] for e in entries})
            if era and era not in eras:raise HTTPException(422,'年代分类不存在')
            chosen=[e for e in entries if (not family or e.get('family','legacy')==family) and (not era or e['era']==era) and all(term in (' '.join([e['name'],e['era'],e['description'],*e['tags']])).casefold() for term in terms)]
            return {'version':data['version'],'eras':eras,'entries':[dict(variant(e,color_mode),preview_available=preview_path(e['id'],color_mode).is_file()) for e in chosen],'total':len(entries)}

        @r.get('/catalog/{ident}/preview')
        def preview(ident:str,color_mode:Literal['color','monochrome']='color'):
            file=preview_path(ident,color_mode)
            if not file.is_file():raise HTTPException(404,'此画风还没有本机验收样张')
            return FileResponse(file,media_type='image/png')

        @r.get('/projects/{project}/binding')
        def binding(project:str):
            self.production.item(project,'project');return self.status(project)

        @r.put('/projects/{project}/binding')
        def bind(project:str,body:BindStyle):
            self.production.item(project,'project');entry=None
            if body.catalog_id:
                entry=next((e for e in library()['entries'] if e['id']==body.catalog_id),None)
                if not entry:raise HTTPException(422,'画风不在目录中')
                if body.color_mode and entry.get('family')!='structural':raise HTTPException(422,'此预设的色彩由原画风档案定义，请选择造型画风使用彩色／黑白选项')
                entry=variant(entry,body.color_mode or 'color')
                profile=Style.model_validate(entry['profile']).model_dump()
            else:profile=self.production.item(body.existing_style_id,'style',project)['data']
            sha=fingerprint(profile);stamp=now()
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE');previous=self.current(project,db)
                if (previous['revision'] if previous else 0)!=body.expected_revision:raise HTTPException(409,'项目画风已被修改，请刷新后重试')
                if body.existing_style_id:
                    row=db.execute('SELECT * FROM entities WHERE id=? AND project_id=? AND kind=?',(body.existing_style_id,project,'style')).fetchone()
                    if not row or fingerprint(json.loads(row['data']))!=sha:raise HTTPException(409,'自定义画风已变化')
                else:
                    row=next((v for v in db.execute("SELECT * FROM entities WHERE project_id=? AND kind='style' AND locked=1",(project,)) if fingerprint(json.loads(v['data']))==sha),None)
                if row:
                    ident=row['id'];revision=row['revision']
                    if not row['locked']:
                        revision+=1
                        db.execute('UPDATE entities SET locked=1,revision=?,updated_at=? WHERE id=?',(revision,stamp,ident))
                        db.execute('INSERT INTO revisions VALUES(?,?,?,?)',(ident,revision,row['data'],stamp))
                else:
                    ident=str(uuid.uuid4());revision=1;raw=json.dumps(profile,ensure_ascii=False)
                    db.execute('INSERT INTO entities VALUES(?,?,?,?,?,1,?,?)',(ident,project,'style',raw,revision,stamp,stamp))
                    db.execute('INSERT INTO revisions VALUES(?,?,?,?)',(ident,revision,raw,stamp))
                value={'schema_version':'1','project_id':project,'style_id':ident,'style_revision':revision,'profile_sha256':sha,'name':profile['name'],
                       'catalog_id':entry['id'] if entry else None,'era':entry['era'] if entry else 'custom','library_version':library()['version'] if entry else None,
                       'reference_policy':entry.get('reference_policy',{}) if entry else {},'constraints':entry.get('constraints',{}) if entry else {},
                       'family':entry.get('family','legacy') if entry else 'custom','shape_signature':entry.get('shape_signature','') if entry else '',
                       'color_mode':entry.get('color_mode') if entry else None,
                       'revision':body.expected_revision+1,'bound_at':stamp}
                db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('project_style:'+project,json.dumps(value,ensure_ascii=False)))
                db.execute('INSERT OR REPLACE INTO approvals VALUES(?,?,?,?,?,?)',(project,'style',ident,revision,'confirmed',stamp))
            return self.status(project)
