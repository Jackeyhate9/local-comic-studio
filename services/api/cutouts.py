"""Explicit manual contour masks. No automatic segmentation or model calls."""
import hashlib,io,json,uuid
from fastapi import APIRouter,HTTPException
from pydantic import Field,field_validator
from PIL import Image,ImageDraw,ImageChops
from .schemas import Strict
from .layout_schemas import Point
from .geometry import validate
from .production import encoded
from .store import now

class TraceCutout(Strict):
    source_asset_id:str
    source_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    polygon:list[Point]=Field(min_length=3,max_length=64)
    @field_validator('polygon')
    @classmethod
    def topology(cls,v):validate([(p.x,p.y) for p in v]);return v

class Cutouts:
    def __init__(self,layout):
        self.layout=layout;self.p=layout.production;self.store=layout.store
        self.router=APIRouter(prefix='/api/layout');self.routes()

    def provenance(self,asset_id):
        with self.store.db() as db:r=db.execute('SELECT * FROM cutout_masks WHERE asset_id=?',(asset_id,)).fetchone()
        return dict(r,polygon=json.loads(r['polygon']),method='manual_contour',automatic_segmentation=False) if r else {'method':'uploaded_transparent_png','automatic_segmentation':False}

    def routes(self):
        r=self.router
        @r.get('/projects/{project}/cutout-sources')
        def sources(project:str):
            self.p.item(project,'project')
            with self.store.db() as db:
                return [dict(v) for v in db.execute("SELECT a.id,a.sha256,a.width,a.height,e.kind,json_extract(e.data,'$.name') AS name FROM assets a JOIN entities e ON e.id=a.entity_id WHERE e.project_id=? AND e.kind IN ('character','outfit','panel','archived_panel') ORDER BY a.created_at DESC",(project,))]

        @r.post('/compositions/{ident}/trace-cutout')
        def trace(ident:str,body:TraceCutout):
            item=self.layout.document(ident)
            if item['locked']:raise HTTPException(409,'排版已锁定')
            asset=self.p.consistency.asset(body.source_asset_id)
            owner=self.p.item(asset['entity_id'],project=item['project_id'])
            if owner['kind'] not in ('character','outfit','panel','archived_panel'):raise HTTPException(422,'请选择人物或画格原图')
            path=(self.store.root/'assets'/asset['filename']).resolve()
            if path.parent!=(self.store.root/'assets').resolve() or not path.is_file():raise HTTPException(422,'原图文件不可用')
            raw=path.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=asset['sha256'] or asset['sha256']!=body.source_sha256:raise HTTPException(409,'原图哈希变化，请重新载入')
            with Image.open(io.BytesIO(raw)) as source:
                if source.width*source.height>20_000_000:raise HTTPException(422,'原图超过2000万像素')
                image=source.convert('RGBA');w,h=image.size;mask=Image.new('L',(w,h),0)
                ImageDraw.Draw(mask).polygon([(round(p.x*(w-1)),round(p.y*(h-1))) for p in body.polygon],fill=255)
                image.putalpha(ImageChops.multiply(image.getchannel('A'),mask))
                lo,hi=image.getchannel('A').getextrema()
                if lo==255 or hi==0:raise HTTPException(422,'轮廓需要分离可见人物和透明背景')
                out=io.BytesIO();image.save(out,format='PNG');raw=out.getvalue()
            aid=str(uuid.uuid4());filename=aid+'.png';target=self.store.root/'assets'/filename
            target.write_bytes(raw)
            try:
                with self.store.db() as db:
                    current=db.execute('SELECT locked FROM entities WHERE id=?',(ident,)).fetchone()
                    if not current or current[0]:raise HTTPException(409,'排版已锁定或不可用')
                    db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?)',(aid,ident,'breakout',filename,hashlib.sha256(raw).hexdigest(),w,h,now(),item['revision']))
                    db.execute('INSERT INTO cutout_masks VALUES(?,?,?,?,?)',(aid,body.source_asset_id,body.source_sha256,encoded([p.model_dump() for p in body.polygon]),now()))
            except Exception:
                target.unlink(missing_ok=True);raise
            return self.p.consistency.asset(aid)|{'provenance':self.provenance(aid)}
