"""Opt-in font downloads to the app data directory; never installs system fonts."""
import asyncio
import hashlib
import io
import re
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

import httpx
from fontTools.ttLib import TTFont,TTLibError
from PIL import ImageFont

LIBRARY = ContextVar('comic_font_library', default=Path(__file__).resolve().parents[2]/'data/fonts')
CATALOG = {
    'zcool-xiaowei': ('站酷小薇', 'zcoolxiaowei', 'ZCOOLXiaoWei-Regular.ttf'),
    'zcool-kuaile': ('站酷快乐体', 'zcoolkuaile', 'ZCOOLKuaiLe-Regular.ttf'),
    'zcool-huangyou': ('站酷庆科黄油体', 'zcoolqingkehuangyou', 'ZCOOLQingKeHuangYou-Regular.ttf'),
}
BASE = 'https://raw.githubusercontent.com/google/fonts/main/ofl/'
LIMIT = 24*1024*1024


@contextmanager
def font_context(root):
    token=LIBRARY.set(Path(root))
    try:yield
    finally:LIBRARY.reset(token)


def downloaded_path(ident):
    for key in CATALOG:
        prefix='dl-'+key+'-'
        if ident.startswith(prefix) and re.fullmatch('[0-9a-f]{64}',ident[len(prefix):]):
            root=LIBRARY.get().resolve();path=root/(ident+'.ttf')
            if path.resolve().parent!=root:raise ValueError('字体路径无效')
            return path,key,ident[len(prefix):]
    raise ValueError('字体 ID 无效')


def downloaded_fonts():
    root=LIBRARY.get()
    if not root.is_dir():return []
    return [p.stem for p in sorted(root.glob('dl-*.ttf')) if not p.is_symlink()][:128]


def catalog():
    installed=downloaded_fonts()
    return [{'id':key,'display_name':v[0],'license':'SIL OFL 1.1',
             'source':'https://github.com/google/fonts/tree/main/ofl/'+v[1],
             'installed_ids':[x for x in installed if x.startswith('dl-'+key+'-')]} for key,v in CATALOG.items()]


async def fetch_font_bytes(client,url,limit):
    chunks=[];total=0
    # URLs come exclusively from CATALOG; redirects and environment proxies disabled.
    async with client.stream('GET',url,headers={'Accept':'application/vnd.github.raw+json'}) as response:
        response.raise_for_status()
        async for chunk in response.aiter_bytes():
            total+=len(chunk)
            if total>limit:raise ValueError('字体下载超过大小限制')
            chunks.append(chunk)
    return b''.join(chunks)


async def fetch_registered_file(client,folder,filename,limit):
    try:
        return await asyncio.wait_for(fetch_font_bytes(client,BASE+folder+'/'+filename,limit),25)
    except (httpx.TransportError,TimeoutError):
        # A second official GitHub hostname, never a user URL or third-party mirror.
        url='https://api.github.com/repos/google/fonts/contents/ofl/'+folder+'/'+filename+'?ref=main'
        return await asyncio.wait_for(fetch_font_bytes(client,url,limit),35)


async def download(key):
    if key not in CATALOG:raise ValueError('请选择字体库中的字体')
    if len(downloaded_fonts())>=128:raise ValueError('本地字体版本已达 128 个上限')
    name,folder,filename=CATALOG[key]
    async def fetch():
        async with httpx.AsyncClient(timeout=45,trust_env=False,follow_redirects=False) as client:
            font=await fetch_registered_file(client,folder,filename,LIMIT)
            license=await fetch_registered_file(client,folder,'OFL.txt',64*1024)
        return font,license
    raw,license=await asyncio.wait_for(fetch(),120)
    if b'SIL OPEN FONT LICENSE' not in license:raise ValueError('字体授权文件校验失败')
    try:
        with TTFont(io.BytesIO(raw),lazy=False) as font:
            cmap=font.getBestCmap() or {}
            if not all(ord(c) in cmap for c in '中文对白'):raise ValueError('字体缺少基本中文字形')
        ImageFont.truetype(io.BytesIO(raw),18)
    except (TTLibError,OSError) as exc:raise ValueError('下载内容不是可用字体') from exc
    digest=hashlib.sha256(raw).hexdigest();ident='dl-'+key+'-'+digest
    root=LIBRARY.get();root.mkdir(parents=True,exist_ok=True)
    # Content-addressed files preserve old revisions when upstream fonts change.
    temporary=[]
    try:
        for suffix,content in [('.OFL.txt',license),('.ttf',raw)]:
            dest=root/(ident+suffix);tmp=root/(uuid.uuid4().hex+'.tmp');temporary.append(tmp)
            tmp.write_bytes(content);tmp.replace(dest)
    finally:
        for tmp in temporary:tmp.unlink(missing_ok=True)
    return ident
