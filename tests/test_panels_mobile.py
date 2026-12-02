"""Bounds and CPU reflow tests. Synthetic pixels here are never acceptance artwork."""
import io
import pytest
from PIL import Image
from pydantic import ValidationError
from test_production import studio,prepare_page
from test_layout import prepared
from services.api.production_schemas import StoryboardRequest
from services.api.scheduler_schemas import AdvanceRun
from services.api.layout_schemas import Composition,Frame,Rect,Balloon,Point
from services.api.layout_engine import arrange_frames,mobile_layout,preflight,render
from services.api.text_layout import inventory


@pytest.mark.parametrize('count',[8,12,16])
def test_count_contracts_and_mobile_pixels(count):
    assert StoryboardRequest(analysis_id='a',expected_revision=1,style_id='s',panels=count).panels==count
    assert AdvanceRun(expected_revision=1,panels=count).panels==count
    f=inventory()[0]
    frames=[Frame(id=str(i),panel_id='p'+str(i),source_revision=1,output_id='o'+str(i),asset_sha256='0'*64,rect=Rect()) for i in range(count)]
    raw=io.BytesIO();Image.new('RGB',(672,896),'white').save(raw,format='PNG');raw=raw.getvalue()
    import hashlib
    for frame in frames:frame.asset_sha256=hashlib.sha256(raw).hexdigest()
    doc=arrange_frames(Composition(page_id='page',source_page_revision=1,title='mobile',frames=frames))
    doc.balloons=[Balloon(id='bubble',panel_id='p0',speaker_id='char',text='雨夜归书',font_id=f['id'],font_sha256=f['sha256'],rect=Rect(x=.05,y=.7,w=.8,h=.2))]
    mobile=mobile_layout(doc,lambda _:raw)
    assert mobile.layout_profile=='mobile' and len(mobile.frames)==count
    assert mobile.paper_height>700 and mobile.paper_width==120
    assert all(mobile.frames[i].rect.y+mobile.frames[i].rect.h<mobile.frames[i+1].rect.y for i in range(count-1))
    assert mobile.balloons[0].placement=='page'
    assert mobile.balloons[0].rect.y>=mobile.frames[0].rect.y+mobile.frames[0].rect.h
    assert mobile.balloons[0].font_size==50.4
    assert mobile_layout(mobile,lambda _:raw).balloons[0].font_size==50.4
    assert doc.paper_height==297 and doc.balloons[0].font_size==18
    assert not preflight(mobile,lambda _:raw)['errors']
    assert round(mobile.paper_width*150/25.4)*round(mobile.paper_height*150/25.4)<20_000_000
    with Image.open(io.BytesIO(render(mobile,lambda _:raw,72))) as im:assert im.height>im.width*8


def test_over_limit_is_explicit_and_locked_reflow_is_not_silent(studio):
    c,p,story=studio;prod,doc=prepared(c,p,story)
    with pytest.raises(ValidationError):StoryboardRequest(analysis_id='a',expected_revision=1,style_id='s',panels=17)
    data=Composition.model_validate(doc['data']);data.frames[0].locked=True
    with pytest.raises(ValueError,match='解锁'):mobile_layout(data,prod.layout.load_image)
    current=prod.item('panel-1')
    for _ in range(14):
        res=c.post(f"/api/production/panels/{current['id']}/duplicate",params={'expected_revision':current['revision']})
        assert res.status_code==200,res.text
    assert c.post('/api/production/panels/panel-1/duplicate',params={'expected_revision':current['revision']}).status_code==422


def test_mobile_reflow_preserves_page_layers_and_shape(studio):
    c,p,story=studio;prod,doc=prepared(c,p,story)
    data=Composition.model_validate(doc['data']);data.frames[0].polygon=[Point(x=0,y=0),Point(x=1,y=0),Point(x=.8,y=1),Point(x=0,y=1)]
    # Validate polygon through the public contract before transformation.
    data=Composition.model_validate(data.model_dump())
    f=inventory()[0];data.balloons=[Balloon(id='page-bubble',panel_id='panel-1',speaker_id='char',text='可编辑',placement='page',font_id=f['id'],font_sha256=f['sha256'],font_size=22,rect=Rect(x=.04,y=.40,w=.38,h=.06))]
    result=mobile_layout(data,prod.layout.load_image)
    assert result.frames[0].polygon==data.frames[0].polygon
    assert result.balloons[0].text=='可编辑' and result.balloons[0].placement=='page'
    assert all(not f.face_checked for f in result.frames) and not result.warnings_acknowledged


def test_source_cutout_has_no_seam_inside_existing_image():
    import hashlib
    from PIL import ImageDraw,ImageChops
    from services.api.layout_schemas import Breakout,Point
    from services.api.layout_engine import image_transform
    source=Image.new('RGB',(67,89));source.putdata([(x*3%256,y*2%256,(x+y)*5%256) for y in range(89) for x in range(67)])
    raw=io.BytesIO();source.save(raw,format='PNG');raw=raw.getvalue()
    frame=Frame(id='f',panel_id='p',source_revision=1,output_id='o',asset_sha256=hashlib.sha256(raw).hexdigest(),rect=Rect(x=.035,y=.035,w=.93,h=.93),polygon=[Point(x=0,y=.28),Point(x=1,y=.28),Point(x=1,y=1),Point(x=0,y=1)])
    doc=Composition(page_id='page',source_page_revision=1,title='seam test',frames=[frame]);H=1000*doc.paper_height/doc.paper_width
    crop,s,dx,dy=image_transform(frame,source.size,frame.rect.w*1000,frame.rect.h*H)
    mask=Image.new('L',source.size,0);ImageDraw.Draw(mask).polygon([(5,0),(60,0),(50,48),(35,40),(25,48),(10,42)],fill=255)
    cutout=source.convert('RGBA');cutout.putalpha(mask);encoded=io.BytesIO();cutout.save(encoded,format='PNG');encoded=encoded.getvalue()
    doc.breakouts=[Breakout(id='b',panel_id='p',asset_id='a',asset_sha256=hashlib.sha256(encoded).hexdigest(),rect=Rect(x=frame.rect.x+dx/1000,y=frame.rect.y+dy/H,w=crop[2]*s/1000,h=crop[3]*s/H))]
    def load(item):return encoded if hasattr(item,'asset_id') else raw
    with_cutout=Image.open(io.BytesIO(render(doc,load,110))).convert('RGB');doc.breakouts=[];base=Image.open(io.BytesIO(render(doc,load,110))).convert('RGB')
    # Below the polygon edge, only identical source pixels may be composited.
    changed=ImageChops.difference(base,with_cutout);w,h=base.size
    assert changed.crop((int(w*.2),int(h*.4),int(w*.8),int(h*.70))).getbbox() is None
    assert changed.getbbox() is not None  # The head still appears above the frame edge.


def test_single_landscape_mobile_page_remains_reloadable():
    import hashlib
    data=io.BytesIO();Image.new('RGB',(896,448),'white').save(data,format='PNG');raw=data.getvalue()
    frame=Frame(id='f',panel_id='p',source_revision=1,output_id='o',asset_sha256=hashlib.sha256(raw).hexdigest(),rect=Rect())
    doc=Composition(page_id='page',source_page_revision=1,title='landscape',frames=[frame])
    mobile=mobile_layout(doc,lambda _:raw)
    assert mobile.paper_height==100
    assert Composition.model_validate(mobile.model_dump()).paper_height==100
