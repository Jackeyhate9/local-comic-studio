"""Local font inventory, glyph coverage and deterministic horizontal Chinese typesetting."""
import hashlib
import math
import os
from functools import lru_cache
from pathlib import Path
from PIL import ImageFont
from fontTools.ttLib import TTFont
from .font_library import downloaded_path,downloaded_fonts,CATALOG

FILES={'noto-sans':('Noto Sans SC.ttf',0),'noto-serif':('Noto Serif SC.ttf',0),'yahei':('msyh.ttc',0),'simhei':('simhei.ttf',0),'simsun':('simsun.ttc',0)}
DISPLAY_NAMES={'noto-sans':'思源黑体 SC','noto-serif':'思源宋体 SC','yahei':'微软雅黑','simhei':'黑体','simsun':'宋体'}
FONT_ROOT=Path(os.environ.get('STUDIO_FONT_ROOT','C:/Windows/Fonts'))
NO_START=set('，。！？；：、）》】」』〕〉…—％%.,!?;:)]}')
NO_END=set('（《【「『〔〈([{')


def font_info(ident):
    if ident in FILES:
        name,face=FILES[ident];path=FONT_ROOT/name
    else:
        path,key,expected=downloaded_path(ident);face=0
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:raise ValueError('下载字体不存在或内容变化，请重新下载')
        name=path.name
    if not path.is_file():raise ValueError('本机字体不存在：'+name)
    return _font_info(ident,str(path),face,path.stat().st_mtime_ns)


@lru_cache(maxsize=16)
def _font_info(ident,path_string,face,modified):
    path=Path(path_string);name=path.name
    sha=hashlib.sha256(path.read_bytes()).hexdigest()
    with TTFont(str(path),fontNumber=face,lazy=True) as font:coverage=set(font.getBestCmap() or {})
    return {'id':ident,'name':name,'face':face,'sha256':sha,'path':path,'coverage':coverage}


def inventory():
    result=[]
    for ident in list(FILES)+downloaded_fonts():
        try:
            display=DISPLAY_NAMES[ident] if ident in FILES else CATALOG[downloaded_path(ident)[1]][0]
            result.append({**{k:v for k,v in font_info(ident).items() if k not in ('path','coverage')},'display_name':display})
        except (ValueError,OSError):continue
    return result


def load_font(ident,sha,size,text):
    info=font_info(ident)
    # Re-read digest: edits to local font files must invalidate frozen typography.
    if hashlib.sha256(info['path'].read_bytes()).hexdigest()!=sha:raise ValueError('字体内容变化，请重新选择字体并排版')
    missing=sorted({c for c in text if not c.isspace() and ord(c) not in info['coverage']})
    if missing:raise ValueError('字体缺字：'+''.join(missing))
    return ImageFont.truetype(str(info['path']),max(1,round(size)),index=info['face'])


def wrap(text,font,width):
    """Keep ASCII words and paired ellipsis/dashes together; reject unsplittable overflow."""
    import re
    tokens=re.findall(r'[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*|……|——|\n|.',text)
    units=[];opening=''
    for token in tokens:
        if token=='\n':
            if opening:raise ValueError('换行前存在未闭合的行末起始标点')
            units.append(token)
        elif token in NO_END:opening+=token
        elif token[0] in NO_START and units and units[-1]!='\n':units[-1]+=token
        else:units.append(opening+token);opening=''
    if opening:raise ValueError('文字以起始标点结尾，请补全对白')
    lines=[];line=''
    for token in units:
        if token=='\n':lines.append(line);line='';continue
        if font.getlength(token)>width:raise ValueError('英文长词或标点组合超宽，请增大气泡或手动改文')
        if font.getlength(line+token)<=width:line+=token;continue
        lines.append(line);line=token
    if line:lines.append(line)
    if not lines or any(not s for s in lines):raise ValueError('请移除空行或空白对白')
    return lines


def text_lines(text,font,box,shape,line_height=1.3):
    """Fit each line into ellipse chord width at its actual vertical position."""
    x,y,w,h=box;size=font.size;step=size*line_height
    for count in range(1,min(10,int(h/step))+1):
        height=count*step;top=y+(h-height)/2
        widths=[]
        for i in range(count):
            dy=max(abs(top+i*step-y-h/2),abs(top+(i+1)*step-y-h/2))
            factor=math.sqrt(max(0,1-(dy/(h/2))**2)) if shape in ('circle','ellipse','thought') else 1
            widths.append(w*factor-size*1.1)
        if min(widths)<=size:continue
        try:lines=wrap(text,font,min(widths))
        except ValueError:continue
        if len(lines)>count:continue
        # Recompute centered actual line count, then verify per-line containment.
        top=y+(h-len(lines)*step)/2
        valid=True
        for i,line in enumerate(lines):
            dy=max(abs(top+i*step-y-h/2),abs(top+(i+1)*step-y-h/2))
            span=w*math.sqrt(max(0,1-(dy/(h/2))**2))-size*1.1 if shape in ('circle','ellipse','thought') else w-size*1.1
            if font.getlength(line)>span:valid=False
        if valid:return [(x+w/2,top+i*step,line) for i,line in enumerate(lines)]
    raise ValueError('文字溢出：请增大气泡、减少文字或调整字号；不会静默截断')
