"""Frozen, checkpointed CPU exports. No provider imports or model requests."""
import asyncio
import hashlib
import json
import os
import subprocess
import uuid
import zipfile
import threading
from pathlib import Path
from .layout_schemas import Composition
from .layout_engine import render
from .production import encoded,digest
from .store import now

ROOT=Path(__file__).resolve().parents[2]


def renderer_digest():
    return digest({name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in ['services/api/geometry.py','services/api/layout_schemas.py','services/api/layout_engine.py','services/api/text_layout.py','services/api/font_library.py','scripts/render_pdf.mjs']})


def sha_file(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):value.update(chunk)
    return value.hexdigest()


def build_zip(directory,names,stop):
    with zipfile.ZipFile(directory/'pages.zip.tmp','w',compression=zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            with (directory/name).open('rb') as source,archive.open(name,'w',force_zip64=True) as target:
                for chunk in iter(lambda:source.read(1024*1024),b''):
                    if stop.is_set():raise InterruptedError('ZIP cancelled')
                    target.write(chunk)


async def pdf(directory):
    flags={'creationflags':subprocess.CREATE_NO_WINDOW} if os.name=='nt' else {'start_new_session':True}
    proc=await asyncio.create_subprocess_exec('node',str(ROOT/'scripts/render_pdf.mjs'),str(directory/'print.json'),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,**flags)
    try:
        stdout,stderr=await asyncio.wait_for(proc.communicate(),90)
        if proc.returncode:raise ValueError('本机 PDF helper 失败：'+stderr.decode(errors='replace')[-900:])
        if not (directory/'comic.pdf.tmp').is_file():raise ValueError('PDF helper 没有产生文件')
        (directory/'comic.pdf.tmp').replace(directory/'comic.pdf')
    except BaseException:
        if proc.returncode is None:
            if os.name=='nt':
                killer=await asyncio.create_subprocess_exec('taskkill','/PID',str(proc.pid),'/T','/F',stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
                await killer.wait()
            else:
                import signal
                try:os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:pass
            await proc.wait()
        raise


async def export_job(layout,row,data,checkpoint):
    prod=layout.production
    if data['renderer_digest']!=renderer_digest():raise ValueError('渲染器已更新，旧任务不能混用新实现；请从当前排版重新提交')
    directory=layout.store.root/'exports'/row['id'];directory.mkdir(parents=True,exist_ok=True)
    pages=[];cache=checkpoint.setdefault('pages',{})
    for i,snapshot in enumerate(data['snapshots']):
        with layout.store.db() as db:
            if db.execute('SELECT status FROM jobs WHERE id=?',(row['id'],)).fetchone()[0]=='cancelled':raise asyncio.CancelledError()
        spec=digest({'snapshot':snapshot,'dpi':data['dpi'],'renderer':data['renderer_digest']});name=f'page-{i+1}.png';path=directory/name;cached=cache.get(str(i),{})
        if not (cached.get('spec')==spec and path.is_file() and sha_file(path)==cached.get('sha256')):
            doc=Composition.model_validate(snapshot['data'])
            render_task=asyncio.create_task(asyncio.to_thread(render,doc,layout.load_image,data['dpi']))
            try:raw=await asyncio.shield(render_task)
            except asyncio.CancelledError:
                # Keep the CPU lane owned until Pillow actually releases its buffers.
                await render_task
                raise
            tmp=directory/(name+'.tmp');tmp.write_bytes(raw);tmp.replace(path)
            cache[str(i)]={'spec':spec,'sha256':sha_file(path)}
        pages.append({'filename':name,'sha256':cache[str(i)]['sha256'],'width_mm':snapshot['data']['paper_width'],'height_mm':snapshot['data']['paper_height']})
        prod.update_job(row['id'],checkpoint=encoded(checkpoint),progress=encoded({'stage':'page_render','completed':i+1,'total':len(data['snapshots'])}))
        await asyncio.sleep(0)
    (directory/'print.json').write_text(encoded({'pages':pages}),encoding='utf8')
    if data['format']=='pdf':
        prod.update_job(row['id'],progress=encoded({'stage':'pdf_assembly','pages':len(pages)}))
        await pdf(directory)
    manifest={'schema_version':'4','project_id':row['project_id'],'job_id':row['id'],'renderer':data['renderer'],'renderer_digest':data['renderer_digest'],'dpi':data['dpi'],'format':data['format'],'snapshots':data['snapshots'],'pages':pages,'model_calls':0,'pdf_text':'rasterized; editable source is composition JSON'}
    if data['format']=='pdf':manifest['pdf_sha256']=sha_file(directory/'comic.pdf')
    (directory/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf8')
    names=[p['filename'] for p in pages]+['manifest.json']+(['comic.pdf'] if data['format']=='pdf' else [])
    stop=threading.Event()
    zip_task=asyncio.create_task(asyncio.to_thread(build_zip,directory,names,stop))
    try:await asyncio.shield(zip_task)
    except asyncio.CancelledError:
        stop.set()
        try:await zip_task
        except InterruptedError:pass
        raise
    (directory/'pages.zip.tmp').replace(directory/'pages.zip');names.append('pages.zip')
    with layout.store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        status=db.execute('SELECT status FROM jobs WHERE id=?',(row['id'],)).fetchone()[0]
        if status=='cancelled':raise asyncio.CancelledError()
        for name in names:
            path=directory/name;ident=str(uuid.uuid5(uuid.NAMESPACE_URL,row['id']+'/'+name))
            mime='image/png' if name.endswith('.png') else 'application/pdf' if name.endswith('.pdf') else 'application/zip' if name.endswith('.zip') else 'application/json'
            db.execute('INSERT OR REPLACE INTO export_artifacts VALUES(?,?,?,?,?,?,?)',(ident,row['id'],name,mime,sha_file(path),path.stat().st_size,now()))
    return {'pages':len(pages),'artifacts':len(names),'manifest_sha256':sha_file(directory/'manifest.json'),'model_calls':0}
