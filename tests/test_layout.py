"""CPU layout safeguards; generated-image quality is not mocked as acceptance evidence."""
import asyncio
import copy
import json
import math
import uuid
from pathlib import Path
import pytest
from PIL import Image
from pydantic import ValidationError
from test_production import studio
from test_consistency import output_fixture
from services.api.production import encoded
from services.api.store import now,Store
from services.api.layout_schemas import Composition,Frame,Rect,Balloon,Region,SFX
from services.api.layout_engine import arrange_frames,arrange_balloons,preflight,render,overlap,box,protected_boxes
from services.api.text_layout import inventory,load_font,wrap,NO_START,NO_END


def prepared(c,p,story):
    prod,asset=output_fixture(c,p,story)
    with prod.store.db() as db:
        first=dict(db.execute("SELECT * FROM panel_outputs WHERE id='output-test'").fetchone())
        job=prod.enqueue(p,'image',{'test':'not executed'})['id']
        db.execute('INSERT INTO panel_outputs VALUES(?,?,?,?,?,?,?,?)',('output-two','panel-2',1,job,asset,1,first['metadata'],now()))
    # The second synthetic output has its own hash-bound acceptance, just like a real independent version.
    from services.api.generation_contract import CHECKS
    accepted=c.post('/api/production/outputs/output-two/acceptance',json={'expected_output_sha256':json.loads(first['metadata'])['output_sha256'],'decision':'accept','checks':list(CHECKS)})
    assert accepted.status_code==200,accepted.text
    result=c.post('/api/layout/pages/page-test/compositions',json={})
    assert result.status_code==200,result.text
    return prod,result.json()


def save(c,doc,data):
    r=c.put('/api/layout/compositions/'+doc['id'],json={'expected_revision':doc['revision'],'data':data})
    assert r.status_code==200,r.text
    return r.json()


def add_text(c,doc,pid='panel-1',text='雨夜，桥在哪儿？'):
    data=copy.deepcopy(doc['data']);font=inventory()[0]
    person=c.app.state.production.item(pid)['data']['characters'][0]
    data['balloons']=[Balloon(id='bubble-test',panel_id=pid,text=text,speaker_id=person,rect=Rect(x=.04,y=.04,w=.85,h=.4),font_id=font['id'],font_sha256=font['sha256']).model_dump()]
    for frame in data['frames']:frame['face_checked']=True
    data['warnings_acknowledged']=True
    return save(c,doc,data)


def queue_export(c,p,doc,format='png',dpi=72):
    r=c.post(f'/api/layout/projects/{p}/exports',json={'selections':[{'id':doc['id'],'revision':doc['revision']}],'format':format,'dpi':dpi})
    assert r.status_code==200,r.text
    return r.json()['id']


def row(prod,ident):
    with prod.store.db() as db:return dict(db.execute('SELECT * FROM jobs WHERE id=?',(ident,)).fetchone())


def test_page_persistence_conflicts_and_text_isolation(studio):
    c,p,story=studio;prod,doc=prepared(c,p,story)
    before=prod.item('panel-1');doc=add_text(c,doc)
    assert prod.item('panel-1')==before
    assert c.put('/api/layout/compositions/'+doc['id'],json={'expected_revision':1,'data':doc['data']}).status_code==409
    assert len(c.get('/api/layout/compositions/'+doc['id']+'/history').json())==2
    assert c.get('/api/layout/compositions/'+doc['id']).json()['data']['balloons'][0]['text']=='雨夜，桥在哪儿？'
    assert c.post('/api/layout/compositions/'+doc['id']+'/duplicate?expected_revision=2',json={}).status_code==200


def test_cross_project_output_speaker_and_hash_guards(studio):
    c,p,story=studio;prod,doc=prepared(c,p,story);data=copy.deepcopy(doc['data'])
    other=c.post('/api/projects',json={'data':{'name':'其他'}}).json()['id']
    assert c.post(f'/api/layout/projects/{other}/exports',json={'selections':[{'id':doc['id'],'revision':1}]}).status_code==404
    data['frames'][0]['output_id']='output-two'
    assert c.post('/api/layout/compositions/'+doc['id']+'/preview',json={'data':data}).status_code==422
    data=copy.deepcopy(doc['data']);data['frames'][0]['asset_sha256']='0'*64
    assert c.post('/api/layout/compositions/'+doc['id']+'/preview',json={'data':data}).status_code==409
    data=copy.deepcopy(doc['data']);data['frames'][1]['panel_id']='panel-1'
    assert c.put('/api/layout/compositions/'+doc['id'],json={'expected_revision':1,'data':data}).status_code==422


@pytest.mark.parametrize('n',[1,4,8])
@pytest.mark.parametrize('template',['grid','strips','hero-first','hero-last'])
def test_templates_are_bounded_and_nonoverlapping(studio,n,template):
    c,p,story=studio;prod,item=prepared(c,p,story);doc=Composition.model_validate(item['data']);base=doc.frames[0]
    doc.frames=[base.model_copy(update={'id':str(i),'panel_id':'panel-'+str(i)},deep=True) for i in range(n)];doc.template=template
    result=arrange_frames(doc)
    for i,f in enumerate(result.frames):
        assert f.rect.x>=doc.margin-1e-6 and f.rect.y>=doc.margin-1e-6
        assert f.rect.x+f.rect.w<=1-doc.margin+1e-6
        assert not any(overlap(box(f.rect,1,1),box(v.rect,1,1)) for v in result.frames[:i])
    doc.reading_direction='rtl';rtl=arrange_frames(doc)
    assert rtl.frames[0].rect.x>=result.frames[0].rect.x


def test_locks_and_blocked_placement(studio):
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item);doc=Composition.model_validate(item['data']);f=doc.frames[0]
    f.locked=True;f.fit='cover';f.regions=[Region(id='face',output_id=f.output_id,rect=Rect())]
    assert arrange_frames(doc).frames[0].rect==f.rect
    arranged=arrange_balloons(doc,prod.layout.load_image)
    assert not arranged.balloons[0].placed
    assert any('待手动' in v['message'] for v in preflight(arranged,prod.layout.load_image)['errors'])
    f.regions[0].output_id='old-version'
    assert any('失效' in v['message'] for v in preflight(doc,prod.layout.load_image)['errors'])


def test_glyph_overflow_and_punctuation():
    info=inventory()[0];font=load_font(info['id'],info['sha256'],18,'中文（测试），您好！……')
    with pytest.raises(ValueError,match='缺字'):load_font(info['id'],info['sha256'],18,'\U0010ffff')
    with pytest.raises(ValueError,match='字体内容变化'):load_font(info['id'],'0'*64,18,'中文')
    lines=wrap('你好，世界！中文（测试）……',font,90)
    assert ''.join(lines)=='你好，世界！中文（测试）……'
    assert all(s[0] not in NO_START and s[-1] not in NO_END for s in lines)
    with pytest.raises(ValueError,match='长词'):wrap('VeryLongEnglishWordCannotFit',font,40)


def test_text_shapes_and_protected_tails(studio):
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item);doc=Composition.model_validate(item['data'])
    for shape in ('circle','ellipse','box','thought'):
        doc.balloons[0].shape=shape
        assert not preflight(doc,prod.layout.load_image)['errors']
        assert render(doc,prod.layout.load_image,72).startswith(b'\x89PNG')
    b=doc.balloons[0];b.text='很长的对白'*8;b.rect=Rect(x=.1,y=.1,w=.05,h=.05)
    assert preflight(doc,prod.layout.load_image)['errors']


def test_source_change_is_warning_not_image_or_text_mutation(studio):
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item);before=copy.deepcopy(item['data'])
    panel=prod.item('panel-1');panel['data']['action']='林夏停下脚步'
    prod.store.write('panel',p,panel['data'],panel['id'],panel['revision'])
    result=c.post('/api/layout/compositions/'+item['id']+'/preview',json={'data':item['data']}).json()
    assert any('分镜' in v['message'] for v in result['checks']['warnings'])
    assert c.get('/api/layout/compositions/'+item['id']).json()['data']==before


def test_export_snapshot_and_artifact_integrity(studio):
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item);ident=queue_export(c,p,item)
    changed=copy.deepcopy(item['data']);changed['balloons'][0]['text']='后来编辑的文字';save(c,item,changed)
    asyncio.run(prod.run(row(prod,ident)))
    assert row(prod,ident)['status']=='succeeded'
    artifacts=c.get('/api/layout/exports/'+ident+'/artifacts').json();assert len(artifacts)==3
    manifest=next(v for v in artifacts if v['filename']=='manifest.json')
    frozen=c.get('/api/layout/artifacts/'+manifest['id']).json()
    assert frozen['snapshots'][0]['data']['balloons'][0]['text']=='雨夜，桥在哪儿？' and frozen['model_calls']==0
    png=next(v for v in artifacts if v['filename']=='page-1.png')
    assert c.get('/api/layout/artifacts/'+png['id']).status_code==200
    (prod.store.root/'exports'/ident/'page-1.png').write_bytes(b'broken')
    assert c.get('/api/layout/artifacts/'+png['id']).status_code==409


def test_export_resume_reuses_valid_pages(studio,monkeypatch):
    import services.api.exporter as module
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item);ident=queue_export(c,p,item,'pdf')
    async def broken_pdf(directory):raise ValueError('test assembly failure')
    monkeypatch.setattr(module,'pdf',broken_pdf)
    asyncio.run(prod.run(row(prod,ident)));assert row(prod,ident)['status']=='failed'
    checkpoint=json.loads(row(prod,ident)['checkpoint']);assert checkpoint['pages']['0']['sha256']
    calls=[];original=module.render
    def tracked(*args):calls.append(True);return original(*args)
    monkeypatch.setattr(module,'render',tracked)
    async def local_pdf(directory):(directory/'comic.pdf').write_bytes(b'%PDF-test-not-a-real-acceptance')
    monkeypatch.setattr(module,'pdf',local_pdf)
    c.post('/api/jobs/'+ident+'/retry',json={});asyncio.run(prod.run(row(prod,ident)))
    assert not calls and row(prod,ident)['status']=='succeeded'
    assert queue_export(c,p,item,'pdf')==ident # valid immutable snapshot reused


def test_cancel_never_publishes_partial_export(studio,monkeypatch):
    import services.api.exporter as module
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item);ident=queue_export(c,p,item)
    original=module.render
    def cancelled(*args):
        raw=original(*args)
        with prod.store.db() as db:db.execute("UPDATE jobs SET status='cancelled' WHERE id=?",(ident,))
        return raw
    monkeypatch.setattr(module,'render',cancelled)
    with pytest.raises(asyncio.CancelledError):asyncio.run(prod.run(row(prod,ident)))
    assert c.get('/api/layout/exports/'+ident+'/artifacts').json()==[]


def test_export_limits_renderer_change_and_review_required(studio,monkeypatch):
    import services.api.exporter as module
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item)
    unchecked=copy.deepcopy(item['data']);unchecked['frames'][0]['face_checked']=False;item=save(c,item,unchecked)
    assert c.post(f'/api/layout/projects/{p}/exports',json={'selections':[{'id':item['id'],'revision':item['revision']}]}).status_code==422
    item=add_text(c,item);ident=queue_export(c,p,item)
    monkeypatch.setattr(module,'renderer_digest',lambda:'changed')
    asyncio.run(prod.run(row(prod,ident)));assert row(prod,ident)['status']=='failed'
    assert '渲染器已更新' in row(prod,ident)['error']
    with pytest.raises(ValidationError):Rect(x=float('nan'))


def test_http_nonfinite_geometry_is_clean_422(studio):
    c,p,story=studio;prod,item=prepared(c,p,story)
    data=copy.deepcopy(item['data']);data['paper_width']=float('nan');payload=json.dumps({'data':data})
    response=c.post('/api/layout/compositions/'+item['id']+'/preview',content=payload,headers={'Content-Type':'application/json'})
    assert response.status_code==422,response.text


def test_corrupt_page_checkpoint_is_rendered_again(studio,monkeypatch):
    import services.api.exporter as module
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item);ident=queue_export(c,p,item,'pdf')
    async def failing(directory):raise ValueError('probe failure')
    monkeypatch.setattr(module,'pdf',failing)
    asyncio.run(prod.run(row(prod,ident)))
    (prod.store.root/'exports'/ident/'page-1.png').write_bytes(b'corrupt')
    calls=[];original=module.render
    def tracked(*args):calls.append(True);return original(*args)
    monkeypatch.setattr(module,'render',tracked)
    async def stub_pdf(directory):(directory/'comic.pdf').write_bytes(b'%PDF-unit-test-only')
    monkeypatch.setattr(module,'pdf',stub_pdf)
    c.post('/api/jobs/'+ident+'/retry',json={});asyncio.run(prod.run(row(prod,ident)))
    assert len(calls)==1 and row(prod,ident)['status']=='succeeded'


def test_restart_keeps_export_checkpoint(studio):
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item);ident=queue_export(c,p,item)
    marker={'pages':{'0':{'sha256':'example','spec':'frozen'}}}
    with prod.store.db() as db:db.execute("UPDATE jobs SET status='running',checkpoint=? WHERE id=?",(encoded(marker),ident))
    reopened=Store(prod.store.root)
    try:
        assert row(prod,ident)['status']=='interrupted' and json.loads(row(prod,ident)['checkpoint'])==marker
        assert c.post('/api/jobs/'+ident+'/retry',json={}).status_code==200
    finally:reopened.engine.dispose()


def test_tail_and_sfx_cannot_cover_protected_face(studio):
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item);doc=Composition.model_validate(item['data']);f=doc.frames[0];f.fit='cover'
    f.regions=[Region(id='face',output_id=f.output_id,rect=Rect(x=.46,y=.75,w=.08,h=.15))]
    from services.api.layout_schemas import Point
    doc.balloons[0].tail=Point(x=.5,y=.82)
    assert any('尾巴' in v['message'] for v in preflight(doc,prod.layout.load_image)['errors'])
    doc.balloons=[];font=inventory()[0];doc.sfx=[SFX(id='sound',panel_id=f.panel_id,text='咚',rect=Rect(x=.4,y=.7,w=.2,h=.3),font_id=font['id'],font_sha256=font['sha256'],font_size=12)]
    assert any('拟声词遮挡' in v['message'] for v in preflight(doc,prod.layout.load_image)['errors'])


def test_chinese_font_labels_and_real_glyph_rendering(studio):
    from PIL import ImageChops
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item,text='等雨停，慢慢读。')
    fonts=c.get('/api/layout/fonts').json()['fonts']
    assert all(v.get('display_name') for v in fonts)
    original=Composition.model_validate(item['data']);alternative=next((v for v in fonts if v['id']!=original.balloons[0].font_id),None)
    if not alternative:pytest.skip('Need two installed Chinese fonts for pixel comparison')
    edited=original.model_copy(deep=True);edited.balloons[0].font_id=alternative['id'];edited.balloons[0].font_sha256=alternative['sha256']
    before=Image.open(__import__('io').BytesIO(render(original,prod.layout.load_image,72))).convert('RGB')
    after=Image.open(__import__('io').BytesIO(render(edited,prod.layout.load_image,72))).convert('RGB')
    assert ImageChops.difference(before,after).getbbox() is not None


def test_edited_dialogue_and_font_are_frozen_into_export(studio):
    c,p,story=studio;prod,item=prepared(c,p,story);item=add_text(c,item)
    with prod.store.db() as db:before=[tuple(v) for v in db.execute('SELECT id,adopted,metadata FROM panel_outputs ORDER BY id')]
    fonts=inventory();chosen=next((v for v in fonts if v['id']=='simsun'),fonts[0]);data=copy.deepcopy(item['data'])
    data['balloons'][0].update(text='这次慢慢读。',font_id=chosen['id'],font_sha256=chosen['sha256'],font_size=22)
    saved=save(c,item,data);ident=queue_export(c,p,saved)
    changed=copy.deepcopy(saved['data']);changed['balloons'][0]['text']='之后的新文字';save(c,saved,changed)
    asyncio.run(prod.run(row(prod,ident)));assert row(prod,ident)['status']=='succeeded'
    artifacts=c.get('/api/layout/exports/'+ident+'/artifacts').json();artifact=next(v for v in artifacts if v['filename']=='manifest.json');manifest=c.get('/api/layout/artifacts/'+artifact['id']).json()
    bubble=manifest['snapshots'][0]['data']['balloons'][0]
    assert bubble['text']=='这次慢慢读。' and bubble['font_id']==chosen['id'] and bubble['font_sha256']==chosen['sha256'] and bubble['font_size']==22
    assert manifest['model_calls']==0
    with prod.store.db() as db:assert before==[tuple(v) for v in db.execute('SELECT id,adopted,metadata FROM panel_outputs ORDER BY id')]
