import io
from PIL import Image
from test_production import studio
from services.api.project_styles import palette_check

def test_six_styles_offer_color_and_monochrome_without_changing_drawing_grammar(studio):
 c,p,_=studio
 color=c.get('/api/styles/catalog?family=structural&color_mode=color').json()['entries']
 mono=c.get('/api/styles/catalog?family=structural&color_mode=monochrome').json()['entries']
 for a,b in zip(color,mono):
  assert a['profile']['character_rendering']==b['profile']['character_rendering']
  assert a['profile']['composition']==b['profile']['composition']
  assert a['constraints']=={'require_color':True} and b['constraints']=={'monochrome':True}
  assert 'No chromatic color' not in a['profile']['color_palette']
  first=c.put(f'/api/styles/projects/{p}/binding',json={'catalog_id':a['id'],'expected_revision':c.get(f'/api/styles/projects/{p}/binding').json()['binding']['revision'] if c.get(f'/api/styles/projects/{p}/binding').json()['binding'] else 0}).json()['binding']
  assert first['color_mode']=='color'
  second=c.put(f'/api/styles/projects/{p}/binding',json={'catalog_id':a['id'],'color_mode':'monochrome','expected_revision':first['revision']}).json()['binding']
  assert second['profile_sha256']!=first['profile_sha256']
  assert not c.app.state.store.get(first['style_id'])['data']==c.app.state.store.get(second['style_id'])['data']

def test_color_presence_check_rejects_black_white_output():
 def raw(color):
  b=io.BytesIO();Image.new('RGB',(64,64),color).save(b,format='PNG');return b.getvalue()
 assert palette_check(raw('gray'),{'constraints':{'require_color':True}})['status']=='fail'
 assert palette_check(raw('blue'),{'constraints':{'require_color':True}})['status']=='pass'
 assert palette_check(raw('blue'),{'constraints':{'monochrome':True}})['status']=='fail'
