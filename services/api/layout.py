"""Local page editing API. Typography and export never change production images."""
import base64
import hashlib
import json
import uuid
from pathlib import Path
from fastapi import APIRouter,HTTPException,UploadFile,File
from PIL import Image,UnidentifiedImageError
import io
from .store import now
from fastapi.responses import FileResponse,Response

from .layout_schemas import Composition,CreateComposition,LayoutWrite,PreviewRequest,ArrangeRequest,ExportRequest,Frame,Balloon,Rect
from .layout_engine import arrange_frames,arrange_balloons,mobile_layout,preflight,render,VERSION
from .text_layout import inventory,font_info
from .production import encoded,digest
from .font_routes import register as register_fonts


class Layout:
    def __init__(self,production):
        self.production=production;self.store=production.store;self.router=APIRouter(prefix='/api/layout');self.routes()

    def document(self,ident):return self.production.item(ident,'page_composition')

    def output(self,frame):
        output=self.production.review.output(frame.output_id)
        if output['panel_id']!=frame.panel_id:raise HTTPException(422,'图片版本不属于此画格')
        asset=self.production.consistency.asset(output['asset_id'])
        if asset['sha256']!=frame.asset_sha256:raise HTTPException(409,'图片哈希与排版绑定不符')
        return output,asset

    def load_image(self,frame):
        if hasattr(frame,'asset_id'):
            asset=self.production.consistency.asset(frame.asset_id)
            if asset['sha256']!=frame.asset_sha256:raise HTTPException(409,'出框素材哈希变化')
        else:_,asset=self.output(frame)
        path=(self.store.root/'assets'/asset['filename']).resolve()
        if path.parent!=(self.store.root/'assets').resolve():raise HTTPException(422,'无效资产路径')
        return path.read_bytes()

    def validate(self,doc,project):
        self.production.item(doc.page_id,'page',project)
        for frame in doc.frames:
            panel=self.production.item(frame.panel_id,project=project)
            if panel['kind'] not in ('panel','archived_panel') or panel['data']['page_id']!=doc.page_id:raise HTTPException(422,'格位不属于当前页')
            self.output(frame)
        for layer in doc.breakouts:
            asset=self.production.consistency.asset(layer.asset_id)
            owner=self.production.item(asset['entity_id'],project=project)
            if asset['purpose']!='breakout' or owner['kind']!='page_composition':raise HTTPException(422,'请选择本项目透明出框素材')
            if asset['sha256']!=layer.asset_sha256:raise HTTPException(409,'出框素材哈希变化')
        panels={f.panel_id:self.production.item(f.panel_id,project=project) for f in doc.frames}
        for b in doc.balloons:
            if b.kind!='narration' and not b.speaker_id:raise HTTPException(422,'对白/内心独白需要明确说话者')
            if b.speaker_id:
                self.production.item(b.speaker_id,'character',project)
                panel=panels[b.panel_id]['data']
                if b.speaker_id not in panel['characters'] and b.speaker_id not in {v['character_id'] for v in panel.get('visible_subjects',[])}:raise HTTPException(422,'说话者不属于该格，请先明确画外发言人物')

    def check(self,doc,project,final=False):
        self.validate(doc,project);result=preflight(doc,self.load_image,final=False)
        page=self.production.item(doc.page_id)
        if page['revision']!=doc.source_page_revision:result['warnings'].append({'id':'page','message':'源页面顺序/修订已变化；当前排版保留自己的顺序'})
        for f in doc.frames:
            panel=self.production.item(f.panel_id);out,_=self.output(f)
            if not self.production.acceptance.accepted(out):
                (result['errors'] if final else result['warnings']).append({'id':f.id,'message':'本版本尚未完成通用画面验收，不能作为成品导出'})
            if self.production.styles.check_asset(out['asset_id'],self.production.styles.current(project))['status']=='fail':
                (result['errors'] if final else result['warnings']).append({'id':f.id,'message':'黑白画风存在颜色泄漏，请修改本格后再验收'})
            if out['metadata'].get('inputs',{}).get('panel',{}).get('data',{}).get('image_text'):
                with self.store.db() as db:
                    lettering=db.execute('SELECT output_sha256,data FROM image_text_reviews WHERE output_id=?',(out['id'],)).fetchone()
                if not lettering or lettering['output_sha256']!=out['metadata']['output_sha256'] or json.loads(lettering['data']).get('decision')!='accept':
                    (result['errors'] if final else result['warnings']).append({'id':f.id,'message':'此图片的画内指定文字尚未通过逐字验收，请先在漫画生产中验收此版本'})
            profile=out['metadata'].get('inputs',{}).get('style',{}).get('data',{})
            if not self.production.style_engine.matches(project,out['metadata']):
                (result['errors'] if final else result['warnings']).append({'id':f.id,'message':'图片与项目固定模型画风包不符，请重新生成并替换'})
            if not self.production.styles.matches(project,profile):
                (result['errors'] if final else result['warnings']).append({'id':f.id,'message':'图片与项目固定画风不符，请重新生成并在排版中替换此格；旧图仍保留'})
            if panel['revision']!=f.source_revision or panel['kind']=='archived_panel':result['warnings'].append({'id':f.id,'message':'源分镜已变化或归档；请核对历史图片与对白后继续'})
            if not out['adopted']:result['warnings'].append({'id':f.id,'message':'该格固定使用历史候选，不会自动切换到新采用图片'})
            if out['panel_revision']!=panel['revision']:result['warnings'].append({'id':f.id,'message':'固定图片来自旧分镜修订，请人工核对当前剧情'})
            if final and (any(b.panel_id==f.panel_id for b in doc.balloons) or any(s.panel_id==f.panel_id for s in doc.sfx)) and not f.face_checked:result['errors'].append({'id':f.id,'message':'请人工核对全部文字/尾巴与脸部、关键道具的关系'})
        if final and result['warnings'] and not doc.warnings_acknowledged:result['errors'].append({'id':'page','message':'请人工确认页面预检提示'})
        return result

    def create(self,page,title,template='grid'):
        fonts=inventory()
        if not fonts:raise HTTPException(409,'没有已登记中文字体')
        font=fonts[0];frames=[];balloons=[]
        with self.store.db() as db:
            setting=db.execute('SELECT value FROM settings WHERE key=?',('dialogue_font:'+page['project_id'],)).fetchone()
            if setting:
                configured=json.loads(setting[0]);font=next((f for f in fonts if f['id']==configured['id'] and f['sha256']==configured['sha256']),None)
                if not font:raise HTTPException(409,'项目默认字体不可用，请重新选择字体')
            panels=[self.store.entity(r) for r in db.execute("SELECT e.* FROM entities e JOIN production_links l ON l.entity_id=e.id WHERE l.parent_id=? AND e.kind='panel' ORDER BY l.ordinal,e.id",(page['id'],))]
            for p in panels:
                out=db.execute('SELECT o.*,a.sha256 FROM panel_outputs o JOIN assets a ON a.id=o.asset_id WHERE o.panel_id=? AND o.adopted=1',(p['id'],)).fetchone()
                if not out:raise HTTPException(409,'每个有效画格需要已有采用图片；缺图时不生成占位成品')
                frames.append(Frame(id=str(uuid.uuid4()),panel_id=p['id'],source_revision=p['revision'],output_id=out['id'],asset_sha256=out['sha256'],rect=Rect()))
                for i,d in enumerate(p['data']['dialogue']):
                    balloons.append(Balloon(id=str(uuid.uuid4()),panel_id=p['id'],text=d['text'],speaker_id=d['speaker_id'] or None,kind=d['kind'],shape='box' if d['kind']=='narration' else 'thought' if d['kind']=='thought' else 'ellipse',rect=Rect(x=.025,y=.025,w=.72,h=.27),font_id=font['id'],font_sha256=font['sha256'],source_anchor={'panel_revision':p['revision'],'index':i,'text_sha256':hashlib.sha256(d['text'].encode()).hexdigest()}))
        if not frames:raise HTTPException(409,'此页没有有效画格')
        doc=arrange_frames(Composition(page_id=page['id'],source_page_revision=page['revision'],title=title,reading_direction=page['data'].get('reading_direction','ltr'),frames=frames,balloons=balloons))
        if template=='webtoon':
            try:doc=mobile_layout(doc,self.load_image)
            except ValueError as exc:raise HTTPException(422,str(exc))
        doc=arrange_balloons(doc,self.load_image)
        return self.store.write('page_composition',page['project_id'],doc.model_dump())

    def routes(self):
        r=self.router
        register_fonts(self)
        @r.post('/compositions/{ident}/cutout-assets')
        async def cutout(ident:str,file:UploadFile=File()):
            item=self.document(ident)
            if item['locked']:raise HTTPException(409,'排版已锁定')
            raw=await file.read(12*1024*1024+1)
            if len(raw)>12*1024*1024:raise HTTPException(413,'素材超过12MB')
            try:
                with Image.open(io.BytesIO(raw)) as source:
                    if source.width*source.height>20_000_000:raise ValueError('素材超过2000万像素')
                    pic=source.convert('RGBA');low,high=pic.getchannel('A').getextrema()
                    if low==255 or high==0:raise ValueError('请上传已抠图的透明PNG，需保留可见人物和透明背景')
                    out=io.BytesIO();pic.save(out,format='PNG');raw=out.getvalue();w,h=pic.size
            except (ValueError,OSError,UnidentifiedImageError,Image.DecompressionBombError) as exc:raise HTTPException(422,str(exc))
            aid=str(uuid.uuid4());filename=aid+'.png';directory=self.store.root/'assets';directory.mkdir(exist_ok=True)
            (directory/filename).write_bytes(raw)
            with self.store.db() as db:db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?)',(aid,ident,'breakout',filename,hashlib.sha256(raw).hexdigest(),w,h,now(),item['revision']))
            return self.production.consistency.asset(aid)

        @r.get('/projects/{project}/cutout-assets')
        def cutouts(project:str):
            self.production.item(project,'project')
            with self.store.db() as db:return [dict(v) for v in db.execute("SELECT a.* FROM assets a JOIN entities e ON e.id=a.entity_id WHERE e.project_id=? AND a.purpose='breakout'",(project,))]

        @r.get('/fonts')
        def fonts():return {'fonts':inventory(),'renderer':VERSION,'vertical_text':False}

        @r.get('/projects/{project}/pages')
        def pages(project:str):
            self.production.item(project,'project')
            with self.store.db() as db:setting=db.execute('SELECT value FROM settings WHERE key=?',('dialogue_font:'+project,)).fetchone()
            return {'pages':self.store.list('page',project),'compositions':self.store.list('page_composition',project),'default_dialogue_font':json.loads(setting[0])['id'] if setting else ''}

        @r.post('/pages/{ident}/compositions')
        def create(ident:str,body:CreateComposition):return self.create(self.production.item(ident,'page'),body.title,body.template)

        @r.get('/compositions/{ident}')
        def get(ident:str):return self.document(ident)

        @r.put('/compositions/{ident}')
        def save(ident:str,body:LayoutWrite):
            old=self.document(ident)
            if body.data.page_id!=old['data']['page_id']:raise HTTPException(422,'不能把排版文档移到其他页')
            self.validate(body.data,old['project_id'])
            try:return self.store.write('page_composition',old['project_id'],body.data.model_dump(),ident,body.expected_revision)
            except ValueError as exc:raise HTTPException(409,str(exc))

        @r.get('/compositions/{ident}/history')
        def history(ident:str):
            self.document(ident)
            with self.store.db() as db:return [dict(v,data=json.loads(v['data'])) for v in db.execute('SELECT * FROM revisions WHERE entity_id=? ORDER BY revision DESC',(ident,))]

        @r.post('/compositions/{ident}/duplicate')
        def duplicate(ident:str,expected_revision:int):
            item=self.document(ident)
            if item['revision']!=expected_revision:raise HTTPException(409,'排版已更新')
            data=Composition.model_validate(item['data']);data.title=(data.title[:110]+' · 副本')
            return self.store.write('page_composition',item['project_id'],data.model_dump())

        @r.post('/compositions/{ident}/arrange')
        def arrange(ident:str,body:ArrangeRequest):
            item=self.document(ident);self.validate(body.data,item['project_id'])
            if body.data.page_id!=item['data']['page_id']:raise HTTPException(422,'页面不符')
            try:
                data=(mobile_layout(body.data,self.load_image) if body.data.template=='webtoon' else arrange_frames(body.data)) if body.target=='frames' else arrange_balloons(body.data,self.load_image)
            except ValueError as exc:raise HTTPException(422,str(exc))
            return {'data':data.model_dump(),'checks':self.check(data,item['project_id']),'notes':['手机竖屏按格数自动计算高度，保留多边形与出框层；气泡字号首次放大，所有遮挡需重新核对。' if body.data.template=='webtoon' else '全部 large / 冲突标签不会强制放大所有格；按所选模板返回草稿，锁定格保留。']}

        @r.post('/compositions/{ident}/preview')
        def preview(ident:str,body:PreviewRequest):
            item=self.document(ident)
            if body.data.page_id!=item['data']['page_id']:raise HTTPException(422,'页面不符')
            checks=self.check(body.data,item['project_id']);png=None
            try:png=render(body.data,self.load_image,110)
            except (ValueError,OSError) as exc:
                if not checks['errors']:checks['errors'].append({'id':'page','message':str(exc)})
            return {'checks':checks,'image':'data:image/png;base64,'+base64.b64encode(png).decode() if png else None,'renderer':VERSION}

        @r.get('/compositions/{ident}/thumbnail')
        def thumbnail(ident:str):
            item=self.document(ident);doc=Composition.model_validate(item['data'])
            try:return Response(render(doc,self.load_image,35),media_type='image/png',headers={'Cache-Control':'no-cache'})
            except (ValueError,OSError) as exc:raise HTTPException(422,str(exc))

        @r.post('/projects/{project}/exports')
        def export(project:str,body:ExportRequest):
            from .exporter import renderer_digest,sha_file
            self.production.item(project,'project');snapshots=[];total_pixels=0
            for selection in body.selections:
                item=self.production.item(selection.id,'page_composition',project)
                if item['revision']!=selection.revision:raise HTTPException(409,'排版修订已变化，请重新读取后导出')
                doc=Composition.model_validate(item['data']);check=self.check(doc,project,final=True)
                if check['errors']:raise HTTPException(422,check)
                width=round(doc.paper_width*body.dpi/25.4);height=round(doc.paper_height*body.dpi/25.4)
                if width*height>20_000_000:raise HTTPException(422,'单页超过 2000 万像素')
                total_pixels+=width*height
                sources=[]
                for frame in doc.frames:
                    output,asset=self.output(frame)
                    sources.append({'output_id':output['id'],'asset_id':asset['id'],'sha256':frame.asset_sha256,'panel_revision':output['panel_revision'],'generation':output['metadata']})
                for layer in doc.breakouts:
                    asset=self.production.consistency.asset(layer.asset_id)
                    sources.append({'asset_id':asset['id'],'sha256':layer.asset_sha256,'purpose':'breakout','rect':layer.rect.model_dump(),'z_index':layer.z_index,'provenance':self.cutouts.provenance(asset['id'])})
                snapshots.append({'id':item['id'],'revision':item['revision'],'data':doc.model_dump(),'checks':check,'image_sources':sources})
            if body.format=='pdf' and total_pixels>100_000_000:raise HTTPException(422,'PDF 总像素超过一亿，请减少页数或 DPI')
            payload={'snapshots':snapshots,'format':body.format,'dpi':body.dpi,'renderer':VERSION,'renderer_digest':renderer_digest(),'project_style':self.production.styles.current(project)}
            with self.store.db() as db:
                previous=db.execute("SELECT id FROM jobs WHERE project_id=? AND kind='export' AND status='succeeded' AND input=? ORDER BY created_at DESC LIMIT 1",(project,encoded(payload))).fetchone()
                artifacts=db.execute('SELECT * FROM export_artifacts WHERE job_id=?',(previous[0],)).fetchall() if previous else []
            if artifacts and all((self.store.root/'exports'/v['job_id']/v['filename']).is_file() and sha_file(self.store.root/'exports'/v['job_id']/v['filename'])==v['sha256'] for v in artifacts):return {'id':previous[0],'reused':True}
            return self.production.enqueue(project,'export',payload)

        @r.get('/projects/{project}/exports')
        def exports(project:str):
            self.production.item(project,'project')
            with self.store.db() as db:return [dict(v) for v in db.execute("SELECT id,status,error,result,progress,input FROM jobs WHERE project_id=? AND kind='export' ORDER BY created_at DESC LIMIT 50",(project,))]

        @r.get('/exports/{job}/artifacts')
        def artifacts(job:str):
            with self.store.db() as db:
                row=db.execute('SELECT status,kind FROM jobs WHERE id=?',(job,)).fetchone()
                if not row or row['kind']!='export':raise HTTPException(404)
                if row['status']!='succeeded':return []
                return [dict(v) for v in db.execute('SELECT * FROM export_artifacts WHERE job_id=? ORDER BY filename',(job,))]

        @r.get('/artifacts/{ident}')
        def artifact(ident:str):
            from .exporter import sha_file
            with self.store.db() as db:row=db.execute("SELECT a.* FROM export_artifacts a JOIN jobs j ON j.id=a.job_id WHERE a.id=? AND j.status='succeeded'",(ident,)).fetchone()
            if not row:raise HTTPException(404)
            root=(self.store.root/'exports'/row['job_id']).resolve();path=(root/row['filename']).resolve()
            if path.parent!=root or not path.is_file():raise HTTPException(404,'产物不存在')
            if sha_file(path)!=row['sha256']:raise HTTPException(409,'产物损坏，拒绝下载')
            return FileResponse(path,media_type=row['media_type'],filename=row['filename'])

        self.actions={'export':export}
