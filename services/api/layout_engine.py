"""Deterministic CPU composition. This module never invokes a model provider."""
import hashlib
import io
import math
from types import SimpleNamespace
from PIL import Image, ImageDraw
from . import geometry
from .layout_schemas import Point
from .layout_schemas import Composition, Rect
from .text_layout import load_font, text_lines

VERSION='page-renderer-6.0'


def mobile_layout(doc,image_loader):
    """Reading-order reflow with dedicated editable dialogue bands below images."""
    if any(f.locked for f in doc.frames) or any(b.locked for b in doc.balloons):
        raise ValueError('请先解锁格位和文字层再适配手机竖屏；建议复制排版保留原版')
    old=doc.model_copy(deep=True);doc=doc.model_copy(deep=True)
    first=doc.layout_profile!='mobile';doc.layout_profile='mobile';doc.template='webtoon';doc.paper_width=120
    if first:
        for b in doc.balloons:b.font_size=min(80,round(b.font_size*2.8,1))
    m=doc.margin;gap=max(.04,doc.gutter*3);fw=1-2*m;units=[];bands=[]
    for frame in doc.frames:
        with Image.open(io.BytesIO(image_loader(frame))) as im:
            units.append(fw*max(.5,min(2.0,im.height*frame.crop.h/(im.width*frame.crop.w))))
        heights=[]
        for b in [v for v in doc.balloons if v.panel_id==frame.panel_id]:
            # Conservative Chinese-width estimate; the real text renderer still validates fit.
            lines=max(1,math.ceil(len(b.text)*b.font_size/((fw-.06)*1000-48)))
            heights.append(max(.085,(lines*b.font_size*b.line_height+48)/1000))
        bands.append(heights)
    ratio=2*m+sum(units)+sum(sum(v) for v in bands)+(len(doc.frames)-1)*gap
    doc.paper_height=max(100,round(doc.paper_width*ratio,3))
    if doc.paper_height>4000:raise ValueError('手机长条超过 4000 mm，请减少每页格数、对白或字号后分多页导出')
    ratio=doc.paper_height/doc.paper_width;cursor=m
    def source_rect(frame,page,size):
        H=1000*page.paper_height/page.paper_width;crop,scale,dx,dy=image_transform(frame,size,frame.rect.w*1000,frame.rect.h*H)
        return SimpleNamespace(x=frame.rect.x+dx/1000,y=frame.rect.y+dy/H,w=crop[2]*scale/1000,h=crop[3]*scale/H)
    for i,f in enumerate(doc.frames):
        previous=old.frames[i];f.rect=Rect(x=m,y=cursor/ratio,w=fw,h=units[i]/ratio);f.face_checked=False
        cursor+=units[i]
        for b,height in zip([v for v in doc.balloons if v.panel_id==f.panel_id],bands[i]):
            b.placement='page';b.rect=Rect(x=m+.03,y=(cursor+.005)/ratio,w=fw-.06,h=(height-.01)/ratio)
            b.tail=None;b.placed=True;cursor+=height
        for v in [*doc.sfx,*doc.breakouts]:
            if v.panel_id!=f.panel_id or (hasattr(v,'placement') and v.placement!='page'):continue
            before=previous.rect;after=f.rect
            if hasattr(v,'asset_id'):
                with Image.open(io.BytesIO(image_loader(previous))) as im:
                    before=source_rect(previous,old,im.size);after=source_rect(f,doc,im.size)
                v.face_checked=False
            r=v.rect;w=min(1,r.w/before.w*after.w);h=min(1,r.h/before.h*after.h)
            v.rect=Rect(x=max(0,min(1-w,after.x+(r.x-before.x)/before.w*after.w)),y=max(0,min(1-h,after.y+(r.y-before.y)/before.h*after.h)),w=w,h=h)
        cursor+=gap
    doc.warnings_acknowledged=False
    return doc


def overlap(a,b):
    return a[0]<b[0]+b[2]-1e-6 and b[0]<a[0]+a[2]-1e-6 and a[1]<b[1]+b[3]-1e-6 and b[1]<a[1]+a[3]-1e-6


def box(rect,width,height):return (rect.x*width,rect.y*height,rect.w*width,rect.h*height)
def xyxy(b):return (round(b[0]),round(b[1]),round(b[0]+b[2]),round(b[1]+b[3]))


def arrange_frames(doc):
    doc=doc.model_copy(deep=True);n=len(doc.frames);m=doc.margin;g=doc.gutter;W=1-2*m;H=1-2*m
    def grid(count,top,height):
        cols=1 if doc.template=='strips' else 2 if doc.template=='diagonal' or (count==6 and doc.paper_height>doc.paper_width) else min(3,math.ceil(math.sqrt(count)))
        rows=math.ceil(count/cols);cw=(W-g*(cols-1))/cols;ch=(height-g*(rows-1))/rows
        return [Rect(x=m+(cols-1-i%cols if doc.reading_direction=='rtl' else i%cols)*(cw+g),y=top+i//cols*(ch+g),w=cw,h=ch) for i in range(count)]
    if doc.template in ('hero-first','hero-last') and n>1:
        hero=H*.38;small=H-hero-g
        positions=([Rect(x=m,y=m,w=W,h=hero)]+grid(n-1,m+hero+g,small)) if doc.template=='hero-first' else (grid(n-1,m,small)+[Rect(x=m,y=m+small+g,w=W,h=hero)])
    else:positions=grid(n,m,H)
    if doc.template=='diagonal' and n>1:
        overlap_width=W*.1;cw=(W+overlap_width-g)/2
        positions=[Rect(x=m+(0 if (i%2==0)==(doc.reading_direction=='ltr') else cw-overlap_width+g),y=r.y,w=cw,h=r.h) for i,r in enumerate(positions)]
    for frame,rect in zip(doc.frames,positions):
        if not frame.locked:
            frame.rect=rect;frame.face_checked=False;frame.polygon=None
            if doc.template=='diagonal':
                i=doc.frames.index(frame);left=(i%2==0)==(doc.reading_direction=='ltr')
                frame.polygon=[Point(x=x,y=y) for x,y in ([(0,0),(1,0),(.8,1),(0,1)] if left else [(.2,0),(1,0),(1,1),(0,1)])]
    doc.warnings_acknowledged=False
    return doc


def image_transform(frame,size,fw,fh):
    iw,ih=size;crop=box(frame.crop,iw,ih)
    if min(crop[2:])<1:raise ValueError('图片裁剪区域太小')
    scale=(min if frame.fit=='contain' else max)(fw/crop[2],fh/crop[3])
    dx=(fw-crop[2]*scale)/2;dy=(fh-crop[3]*scale)/2
    return crop,scale,dx,dy


def protected_boxes(frame,size,fw,fh):
    crop,scale,dx,dy=image_transform(frame,size,fw,fh);iw,ih=size;result=[]
    for region in frame.regions:
        if region.output_id!=frame.output_id:raise ValueError('换图后保护区已失效，请重新标注')
        r=box(region.rect,iw,ih);x=max(0,dx+(r[0]-crop[0])*scale);y=max(0,dy+(r[1]-crop[1])*scale)
        right=min(fw,dx+(r[0]+r[2]-crop[0])*scale);bottom=min(fh,dy+(r[1]+r[3]-crop[1])*scale)
        if right>x and bottom>y:
            # Include outline antialiasing and the small thought-tail circles.
            left=max(0,x-5);top=max(0,y-5);right=min(fw,right+5);bottom=min(fh,bottom+5)
            result.append((left,top,right-left,bottom-top))
    return result


def balloon_box(balloon,fw,fh):
    b=box(balloon.rect,fw,fh)
    if balloon.shape=='circle':
        d=min(b[2:]);b=(b[0]+(b[2]-d)/2,b[1]+(b[3]-d)/2,d,d)
    return b


def tail_polygon(b,tail,fw,fh):
    if tail is None:return []
    tx,ty=tail.x*fw,tail.y*fh;cx,cy=b[0]+b[2]/2,b[1]+b[3]/2
    angle=math.atan2(ty-cy,tx-cx);rx=b[2]*.45;ry=b[3]*.45
    return [(cx+rx*math.cos(angle-.16),cy+ry*math.sin(angle-.16)),(tx,ty),(cx+rx*math.cos(angle+.16),cy+ry*math.sin(angle+.16))]


def polygon_hits_rect(points,rect):
    if not points:return False
    x,y,w,h=rect;other=[(x,y),(x+w,y),(x+w,y+h),(x,y+h)]
    for poly in (points,other):
        for a,b in zip(poly,poly[1:]+poly[:1]):
            axis=(-(b[1]-a[1]),b[0]-a[0]);p=[v[0]*axis[0]+v[1]*axis[1] for v in points];q=[v[0]*axis[0]+v[1]*axis[1] for v in other]
            if max(p)<min(q) or max(q)<min(p):return False
    return True


def preflight(doc,image_loader,final=False):
    errors=[];warnings=[];height=1000*doc.paper_height/doc.paper_width
    for i,f in enumerate(doc.frames):
        if any(geometry.intersection_area(geometry.page_points(f),geometry.page_points(other))>1e-7 for other in doc.frames[:i]):errors.append({'id':f.id,'message':'格位互相重叠'})
        try:
            raw=image_loader(f)
            if hashlib.sha256(raw).hexdigest()!=f.asset_sha256:raise ValueError('图片哈希不符')
            with Image.open(io.BytesIO(raw)) as im:
                fw,fh=f.rect.w*1000,f.rect.h*height
                if min(fw,fh)<30:raise ValueError('格位过小')
                protected=protected_boxes(f,im.size,fw,fh)
                if f.polygon and any(not geometry.contains_rect(geometry.points(f),(r[0]/fw,r[1]/fh,r[2]/fw,r[3]/fh)) for r in protected):warnings.append({'id':f.id,'message':'多边形边缘裁到已标注保护区，请核对人物脸部和关键道具'})
                if im.width/(f.rect.w*doc.paper_width/25.4)<150:warnings.append({'id':f.id,'message':'原图有效分辨率偏低，输出 DPI 不会增加细节'})
            items=[b for b in doc.balloons if b.panel_id==f.panel_id and b.placement=='panel'];occupied=[]
            for b in items:
                try:
                    if not b.placed:raise ValueError('气泡待手动放置')
                    font=load_font(b.font_id,b.font_sha256,b.font_size,b.text);bb=balloon_box(b,fw,fh)
                    text_lines(b.text,font,bb,b.shape,b.line_height)
                    if not geometry.contains_rect(geometry.points(f),(bb[0]/fw,bb[1]/fh,bb[2]/fw,bb[3]/fh)) or (b.tail and not geometry.inside((b.tail.x,b.tail.y),geometry.points(f))):raise ValueError('格内气泡超出多边形；可改为页面出框图层')
                    tail=tail_polygon(bb,b.tail,fw,fh)
                    if any(overlap(bb,p) or polygon_hits_rect(tail,p) for p in protected):raise ValueError('气泡或尾巴遮挡已确认保护区')
                    if any(overlap(bb,p) for p in occupied):raise ValueError('气泡互相重叠')
                    occupied.append(bb)
                except (ValueError,OSError) as exc:errors.append({'id':b.id,'message':str(exc)})
            for s in [s for s in doc.sfx if s.panel_id==f.panel_id and s.placement=='panel']:
                try:
                    font=load_font(s.font_id,s.font_sha256,s.font_size,s.text);sb=box(s.rect,fw,fh)
                    if not geometry.contains_rect(geometry.points(f),(s.rect.x,s.rect.y,s.rect.w,s.rect.h)):raise ValueError('格内拟声词超出多边形；可改为页面出框图层')
                    bounds=font.getbbox(s.text);tw=font.getlength(s.text);th=bounds[3]-bounds[1]
                    angle=math.radians(s.rotation);rw=abs(tw*math.cos(angle))+abs(th*math.sin(angle));rh=abs(tw*math.sin(angle))+abs(th*math.cos(angle))
                    if rw>sb[2]-4 or rh>sb[3]-4:raise ValueError('拟声词旋转后超出文字层区域')
                    if any(overlap(sb,p) for p in protected+occupied):raise ValueError('拟声词遮挡保护区或气泡')
                except (ValueError,OSError) as exc:errors.append({'id':s.id,'message':str(exc)})
            if (items or any(s.panel_id==f.panel_id for s in doc.sfx)) and not f.face_checked:
                (errors if final else warnings).append({'id':f.id,'message':'请人工核对全部文字/尾巴与脸部、关键道具的关系'})
        except (ValueError,OSError) as exc:errors.append({'id':f.id,'message':str(exc)})
    overlay_checks(doc,image_loader,errors,warnings,final)
    if final and warnings and not doc.warnings_acknowledged:errors.append({'id':'page','message':'请核对并确认页面预检提示后导出'})
    return {'errors':errors,'warnings':warnings}


def arrange_balloons(doc,image_loader):
    doc=doc.model_copy(deep=True);height=1000*doc.paper_height/doc.paper_width
    for f in doc.frames:
        fw,fh=f.rect.w*1000,f.rect.h*height
        with Image.open(io.BytesIO(image_loader(f))) as im:protected=protected_boxes(f,im.size,fw,fh)
        used=[balloon_box(b,fw,fh) for b in doc.balloons if b.panel_id==f.panel_id and b.placement=='panel' and b.locked]
        for b in [b for b in doc.balloons if b.panel_id==f.panel_id and b.placement=='panel' and not b.locked]:
            b.placed=False;font=load_font(b.font_id,b.font_sha256,b.font_size,b.text)
            candidates=[]
            for w in (.58,.72,.92):
                for h in (.20,.27,.36):
                    xs=[.025,1-w-.025]
                    if doc.reading_direction=='rtl':xs.reverse()
                    candidates.extend(Rect(x=x,y=y,w=w,h=h) for y in (.025,1-h-.025,.38) for x in xs if y+h<=.975)
            for rect in candidates:
                b.rect=rect;bb=balloon_box(b,fw,fh)
                if not geometry.contains_rect(geometry.points(f),(bb[0]/fw,bb[1]/fh,bb[2]/fw,bb[3]/fh)):continue
                try:text_lines(b.text,font,bb,b.shape,b.line_height)
                except ValueError:continue
                if any(overlap(bb,p) for p in protected+used):continue
                if any(polygon_hits_rect(tail_polygon(bb,b.tail,fw,fh),p) for p in protected):continue
                b.placed=True;used.append(bb);break
        f.face_checked=False
    doc.warnings_acknowledged=False
    return doc


def render(doc,image_loader,dpi=120):
    width=round(doc.paper_width*dpi/25.4);height=round(doc.paper_height*dpi/25.4)
    if width*height>20_000_000:raise ValueError('单页超过 2000 万像素上限')
    scale=width/1000;logical_h=1000*doc.paper_height/doc.paper_width
    canvas=Image.new('RGB',(width,height),'white');frame_cache={};breakout_panels={v.panel_id for v in doc.breakouts}
    for f in doc.frames:
        fx,fy,fw,fh=box(f.rect,width,height);pw,ph=max(1,round(fw)),max(1,round(fh));layer=Image.new('RGB',(pw,ph),'white')
        raw=image_loader(f)
        if hashlib.sha256(raw).hexdigest()!=f.asset_sha256:raise ValueError('图片哈希不符')
        with Image.open(io.BytesIO(raw)) as source:
            crop,s,dx,dy=image_transform(f,source.size,pw,ph)
            if max(1,round(crop[2]*s))*max(1,round(crop[3]*s))>20_000_000:raise ValueError('格内缩放图片超过 2000 万像素，请缩小缩放或调整裁剪')
            rgb=source.convert('RGB');rgb_hash=hashlib.sha256(rgb.tobytes()).hexdigest() if f.panel_id in breakout_panels else None
            pic=rgb.crop(xyxy(crop));pic=pic.resize((max(1,round(crop[2]*s)),max(1,round(crop[3]*s))),Image.Resampling.LANCZOS)
            layer.paste(pic,(round(dx),round(dy)))
            lc,ls,lx,ly=image_transform(f,source.size,f.rect.w*1000,f.rect.h*logical_h)
            expected=(f.rect.x+lx/1000,f.rect.y+ly/logical_h,lc[2]*ls/1000,lc[3]*ls/logical_h)
            if f.panel_id in breakout_panels:frame_cache[f.panel_id]=(source.size,rgb_hash,pic,(round(fx)+round(dx),round(fy)+round(dy)),crop,expected)
        draw=ImageDraw.Draw(layer);lfw=f.rect.w*1000;lfh=f.rect.h*logical_h
        draw_text_layers(layer,doc,f.panel_id,'panel',lfw,lfh,scale)
        coords=[(round(x*(pw-1)),round(y*(ph-1))) for x,y in geometry.points(f)]
        mask=Image.new('L',(pw,ph),0);ImageDraw.Draw(mask).polygon(coords,fill=255)
        canvas.paste(layer,(round(fx),round(fy)),mask)
        if doc.border:ImageDraw.Draw(canvas).line([(x+round(fx),y+round(fy)) for x,y in coords]+[(coords[0][0]+round(fx),coords[0][1]+round(fy))],fill='black',width=max(1,round(doc.border*scale)),joint='curve')
    for breakout in sorted(doc.breakouts,key=lambda v:(v.z_index,v.id)):
        raw=image_loader(breakout)
        if hashlib.sha256(raw).hexdigest()!=breakout.asset_sha256:raise ValueError('出框素材哈希不符')
        with Image.open(io.BytesIO(raw)) as source:
            cached=frame_cache.get(breakout.panel_id);rect=breakout.rect
            aligned=cached and all(abs(a-b)<1e-6 for a,b in zip((rect.x,rect.y,rect.w,rect.h),cached[5]))
            same_source=aligned and source.size==cached[0] and hashlib.sha256(source.convert('RGB').tobytes()).hexdigest()==cached[1]
            if same_source:
                # A manually traced source needs only its alpha. Reusing the exact
                # rounded base transform avoids resampling seams inside the face.
                mask=source.convert('RGBA').getchannel('A').crop(xyxy(cached[4])).resize(cached[2].size,Image.Resampling.LANCZOS)
                canvas.paste(cached[2],cached[3],mask)
            else:
                x,y,w,h=box(rect,width,height);pic=source.convert('RGBA').resize((max(1,round(w)),max(1,round(h))),Image.Resampling.LANCZOS)
                canvas.paste(pic,(round(x),round(y)),pic)
    for f in doc.frames:draw_text_layers(canvas,doc,f.panel_id,'page',1000,logical_h,scale)
    buffer=io.BytesIO();canvas.save(buffer,format='PNG',dpi=(dpi,dpi))
    return buffer.getvalue()


def draw_text_layers(layer,doc,panel_id,placement,lfw,lfh,scale):
    pw,ph=layer.size;draw=ImageDraw.Draw(layer)
    for b in [v for v in doc.balloons if v.panel_id==panel_id and v.placement==placement]:
        bb=balloon_box(b,lfw,lfh);scaled=tuple(v*scale for v in bb)
        polygon=tail_polygon(scaled,b.tail,pw,ph)
        if polygon and b.shape!='box':draw.polygon(polygon,fill='white',outline='black',width=max(1,round(1.2*scale)))
        if b.shape in ('circle','ellipse','thought'):draw.ellipse(xyxy(scaled),fill='white',outline='black',width=max(1,round(1.3*scale)))
        else:draw.rounded_rectangle(xyxy(scaled),radius=3*scale,fill='white',outline='black',width=max(1,round(1.3*scale)))
        if b.shape=='thought' and b.tail:
            tip=(b.tail.x*pw,b.tail.y*ph)
            for t,r in ((.75,2.5),(.5,4)):
                cx=scaled[0]+scaled[2]/2;cy=scaled[1]+scaled[3]/2;x=cx+(tip[0]-cx)*t;y=cy+(tip[1]-cy)*t
                draw.ellipse((x-r*scale,y-r*scale,x+r*scale,y+r*scale),fill='white',outline='black')
        font=load_font(b.font_id,b.font_sha256,b.font_size,b.text)
        # Break lines in fixed logical coordinates; scale only glyph rendering.
        positions=text_lines(b.text,font,bb,b.shape,b.line_height)
        actual=load_font(b.font_id,b.font_sha256,b.font_size*scale,b.text)
        for x,y,line in positions:draw.text((x*scale,y*scale),line,font=actual,fill='black',anchor='mt')
    for s in [v for v in doc.sfx if v.panel_id==panel_id and v.placement==placement]:
        sb=box(s.rect,pw,ph);font=load_font(s.font_id,s.font_sha256,s.font_size*scale,s.text)
        bounds=font.getbbox(s.text);text=Image.new('RGBA',(max(1,math.ceil(font.getlength(s.text)+8*scale)),max(1,bounds[3]-bounds[1]+round(8*scale))), (0,0,0,0))
        ImageDraw.Draw(text).text((4*scale,4*scale-bounds[1]),s.text,font=font,fill='black')
        text=text.rotate(s.rotation,expand=True,resample=Image.Resampling.BICUBIC)
        layer.paste(text,(round(sb[0]+(sb[2]-text.width)/2),round(sb[1]+(sb[3]-text.height)/2)),text)


def overlay_checks(doc,image_loader,errors,warnings,final):
    if not doc.breakouts and not any(v.placement=='page' for v in [*doc.balloons,*doc.sfx]):return
    height=1000*doc.paper_height/doc.paper_width;protected=[];occupied=[]
    for f in doc.frames:
        try:
            with Image.open(io.BytesIO(image_loader(f))) as im:
                x,y,w,h=box(f.rect,1000,height)
                protected.extend((x+a,y+b,c,d) for a,b,c,d in protected_boxes(f,im.size,w,h))
                for bubble in [b for b in doc.balloons if b.panel_id==f.panel_id and b.placement=='panel']:
                    a,b,c,d=balloon_box(bubble,w,h);occupied.append((x+a,y+b,c,d))
                occupied.extend((x+s.rect.x*w,y+s.rect.y*h,s.rect.w*w,s.rect.h*h) for s in doc.sfx if s.panel_id==f.panel_id and s.placement=='panel')
        except (ValueError,OSError) as exc:errors.append({'id':f.id,'message':str(exc)})
    for v in sorted(doc.breakouts,key=lambda v:(v.z_index,v.id)):
        try:
            raw=image_loader(v)
            if hashlib.sha256(raw).hexdigest()!=v.asset_sha256:raise ValueError('出框素材哈希不符')
            with Image.open(io.BytesIO(raw)) as im:
                extrema=im.convert('RGBA').getchannel('A').getextrema()
                if extrema[0]==255 or extrema[1]==0:raise ValueError('人物出框素材必须包含有效透明背景')
            x,y,w,h=box(v.rect,1000,height)
            with Image.open(io.BytesIO(raw)) as im:
                alpha=im.convert('RGBA').getchannel('A')
                for r in protected+occupied:
                    left=max(x,r[0]);top=max(y,r[1]);right=min(x+w,r[0]+r[2]);bottom=min(y+h,r[1]+r[3])
                    if right>left and bottom>top:
                        crop=alpha.crop((int((left-x)/w*alpha.width),int((top-y)/h*alpha.height),max(1,math.ceil((right-x)/w*alpha.width)),max(1,math.ceil((bottom-y)/h*alpha.height))))
                        if crop.getextrema()[1]>20:raise ValueError('出框人物遮挡已标注脸部、道具或格内文字')
            protected.extend((x+r.x*w,y+r.y*h,r.w*w,r.h*h) for r in v.protected_regions)
            if not v.face_checked:(errors if final else warnings).append({'id':v.id,'message':'请核对出框人物轮廓、脸部及遮挡关系'})
        except (ValueError,OSError) as exc:errors.append({'id':v.id,'message':str(exc)})
    for v in [*doc.balloons,*doc.sfx]:
        if v.placement!='page':continue
        try:
            font=load_font(v.font_id,v.font_sha256,v.font_size,v.text);b=box(v.rect,1000,height)
            if hasattr(v,'shape'):
                b=balloon_box(v,1000,height);text_lines(v.text,font,b,v.shape,v.line_height)
                if not v.placed:raise ValueError('气泡待手动放置')
                tail=tail_polygon(b,v.tail,1000,height)
            else:
                tail=[];angle=math.radians(v.rotation);bounds=font.getbbox(v.text);tw=font.getlength(v.text);th=bounds[3]-bounds[1]
                if abs(tw*math.cos(angle))+abs(th*math.sin(angle))>b[2]-4 or abs(tw*math.sin(angle))+abs(th*math.cos(angle))>b[3]-4:raise ValueError('拟声词超出文字层区域')
            if any(overlap(b,p) or polygon_hits_rect(tail,p) for p in protected):raise ValueError('页面文字遮挡已标注人物脸部或道具')
            if any(overlap(b,p) for p in occupied):raise ValueError('页面文字层互相重叠')
            occupied.append(b)
            if any(not f.face_checked for f in doc.frames):(errors if final else warnings).append({'id':v.id,'message':'出框文字需要核对整页人物遮挡'})
        except (ValueError,OSError) as exc:errors.append({'id':v.id,'message':str(exc)})
