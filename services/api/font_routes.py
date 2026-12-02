"""Font library and atomic project-wide dialogue font updates."""
import asyncio
import hashlib
import json
import httpx
from fastapi import HTTPException
from pydantic import Field
from .schemas import Strict
from .layout_schemas import Composition
from .layout_engine import preflight
from .text_layout import font_info,inventory
from .font_library import catalog,download
from .store import now


class FontDownload(Strict):
    catalog_id:str=Field(min_length=1,max_length=60)


class FontSync(Strict):
    font_id:str=Field(min_length=1,max_length=160)
    expected_revisions:dict[str,int]=Field(max_length=1000)


def register(layout):
    router=layout.router
    download_lock=asyncio.Lock()

    @router.get('/fonts/catalog')
    def list_catalog():return {'fonts':catalog()}

    @router.post('/fonts/download')
    async def download_font(body:FontDownload):
        if download_lock.locked():raise HTTPException(409,'另一个字体正在下载，请稍后重试')
        async with download_lock:
            try:
                ident=await download(body.catalog_id)
                fonts=inventory();selected=next((f for f in fonts if f['id']==ident),None)
                if not selected:raise ValueError('下载后的字体不可读，请重试')
                return {'font':selected,'fonts':fonts}
            except (ValueError,OSError,httpx.HTTPError,TimeoutError) as exc:
                reason='下载源连接超时，请检查网络后重试' if isinstance(exc,(httpx.TimeoutException,TimeoutError)) else str(exc).strip() or type(exc).__name__
                raise HTTPException(422,'字体下载未完成，现有字体保持可用：'+reason[:300])

    @router.post('/projects/{project}/dialogue-font')
    def sync_font(project:str,body:FontSync):
        layout.production.item(project,'project')
        try:font=font_info(body.font_id)
        except (ValueError,OSError) as exc:raise HTTPException(422,str(exc))
        documents=layout.store.list('page_composition',project)
        if {d['id']:d['revision'] for d in documents}!=body.expected_revisions:raise HTTPException(409,'页面列表或修订已变化，请刷新后再同步')
        prepared=[]
        for item in documents:
            if item['locked']:raise HTTPException(409,'存在锁定排版，请先解锁后同步字体')
            doc=Composition.model_validate(item['data'])
            if not doc.balloons:continue
            for bubble in doc.balloons:
                bubble.font_id=body.font_id;bubble.font_sha256=font['sha256']
            for frame in doc.frames:frame.face_checked=False
            doc.warnings_acknowledged=False
            errors=preflight(doc,layout.load_image)['errors']
            if errors:raise HTTPException(422,'字体同步未保存：'+item['data']['title']+'：'+errors[0]['message']+'。请先调整气泡或字号。')
            prepared.append((item,doc.model_dump()))
        with layout.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            rows=db.execute("SELECT id,revision,locked FROM entities WHERE project_id=? AND kind='page_composition'",(project,)).fetchall()
            if {r['id']:r['revision'] for r in rows}!=body.expected_revisions or any(r['locked'] for r in rows):raise HTTPException(409,'同步期间页面已变化或锁定，请刷新后重试')
            if hashlib.sha256(font['path'].read_bytes()).hexdigest()!=font['sha256']:raise HTTPException(409,'字体文件已变化')
            stamp=now()
            for item,data in prepared:
                raw=json.dumps(data,ensure_ascii=False)
                db.execute('UPDATE entities SET data=?,revision=revision+1,updated_at=? WHERE id=?',(raw,stamp,item['id']))
                db.execute('INSERT INTO revisions VALUES(?,?,?,?)',(item['id'],item['revision']+1,raw,stamp))
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('dialogue_font:'+project,json.dumps({'id':body.font_id,'sha256':font['sha256']})))
        return {'updated':len(prepared),'font_id':body.font_id,'sizes_preserved':True}
