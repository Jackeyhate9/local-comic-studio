from services.api.layout_engine import arrange_frames
from services.api.layout_schemas import Composition,Frame,Rect

def test_six_panel_portrait_page_uses_two_columns_three_rows():
 frames=[Frame(id=str(i),panel_id=str(i),source_revision=1,output_id=str(i),asset_sha256='0'*64,rect=Rect()) for i in range(6)]
 doc=arrange_frames(Composition(page_id='page',source_page_revision=1,title='Six panels',frames=frames))
 assert len({f.rect.x for f in doc.frames})==2
 assert len({f.rect.y for f in doc.frames})==3
