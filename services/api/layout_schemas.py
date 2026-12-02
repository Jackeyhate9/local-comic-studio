"""Strict, model-independent page composition contracts. Coordinates are normalized."""
import math
from typing import Literal
from pydantic import Field, model_validator, field_validator
from .schemas import Strict


class Rect(Strict):
    x: float = 0
    y: float = 0
    w: float = 1
    h: float = 1

    @model_validator(mode='after')
    def bounds(self):
        if not all(math.isfinite(v) for v in (self.x,self.y,self.w,self.h)) or min(self.x,self.y)<0 or min(self.w,self.h)<=0 or self.x+self.w>1.000001 or self.y+self.h>1.000001:
            raise ValueError('区域必须在 0—1 范围内，且宽高为正')
        return self


class Point(Strict):
    x:float=Field(ge=0,le=1,allow_inf_nan=False)
    y:float=Field(ge=0,le=1,allow_inf_nan=False)


class Region(Strict):
    id:str=Field(min_length=1,max_length=100)
    output_id:str
    rect:Rect
    kind:Literal['face','prop']='face'


class Frame(Strict):
    id:str=Field(min_length=1,max_length=100)
    panel_id:str
    source_revision:int=Field(ge=1)
    output_id:str
    asset_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    rect:Rect
    polygon:list[Point]|None=Field(default=None,min_length=3,max_length=12)

    @field_validator('polygon')
    @classmethod
    def shape_valid(cls,v):
        if v:
            from .geometry import validate
            validate([(p.x,p.y) for p in v])
        return v

    fit:Literal['contain','cover']='contain'
    crop:Rect=Field(default_factory=Rect)
    locked:bool=False
    face_checked:bool=False
    regions:list[Region]=Field(default_factory=list,max_length=12)


class Balloon(Strict):
    placement:Literal['panel','page']='panel'
    id:str=Field(min_length=1,max_length=100)
    panel_id:str
    text:str=Field(min_length=1,max_length=40)
    speaker_id:str|None=None
    shape:Literal['ellipse','circle','box','thought']='ellipse'
    kind:Literal['speech','thought','narration']='speech'
    rect:Rect
    tail:Point|None=None
    font_id:str='noto-sans'
    font_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    font_size:float=Field(default=18,ge=10,le=80,allow_inf_nan=False)
    line_height:float=Field(default=1.3,ge=1,le=2,allow_inf_nan=False)
    locked:bool=False
    placed:bool=True
    source_anchor:dict[str,str|int]=Field(default_factory=dict,max_length=6)


class SFX(Strict):
    placement:Literal['panel','page']='panel'
    id:str=Field(min_length=1,max_length=100)
    panel_id:str
    text:str=Field(min_length=1,max_length=20)
    rect:Rect
    font_id:str='noto-sans'
    font_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    font_size:float=Field(default=26,ge=10,le=100,allow_inf_nan=False)
    rotation:float=Field(default=0,ge=-180,le=180,allow_inf_nan=False)


class Breakout(Strict):
    id:str=Field(min_length=1,max_length=100)
    panel_id:str
    asset_id:str
    asset_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    rect:Rect
    z_index:int=Field(default=20,ge=1,le=60)
    face_checked:bool=False
    protected_regions:list[Rect]=Field(default_factory=list,max_length=12)


class Composition(Strict):
    schema_version:Literal['4']='4'
    page_id:str
    source_page_revision:int=Field(ge=1)
    title:str=Field(min_length=1,max_length=120)
    paper_width:float=Field(default=210,ge=100,le=500,allow_inf_nan=False)
    paper_height:float=Field(default=297,ge=100,le=4000,allow_inf_nan=False)
    reading_direction:Literal['ltr','rtl']='ltr'
    margin:float=Field(default=.035,ge=.01,le=.1,allow_inf_nan=False)
    gutter:float=Field(default=.018,ge=.005,le=.08,allow_inf_nan=False)
    border:float=Field(default=1.5,ge=0,le=8,allow_inf_nan=False)
    template:Literal['grid','strips','hero-first','hero-last','diagonal','webtoon']='grid'
    layout_profile:Literal['print','mobile']='print'
    frames:list[Frame]=Field(min_length=1,max_length=16)
    balloons:list[Balloon]=Field(default_factory=list,max_length=64)
    sfx:list[SFX]=Field(default_factory=list,max_length=64)
    breakouts:list[Breakout]=Field(default_factory=list,max_length=8)
    warnings_acknowledged:bool=False

    @model_validator(mode='after')
    def identities(self):
        ids=[v.id for v in self.breakouts]+[f.id for f in self.frames]+[b.id for b in self.balloons]+[s.id for s in self.sfx]+[r.id for f in self.frames for r in f.regions]
        if len(ids)!=len(set(ids)) or len({f.panel_id for f in self.frames})!=len(self.frames):raise ValueError('图层/画格 ID 不可重复')
        panels={f.panel_id for f in self.frames}
        if any(v.panel_id not in panels for v in [*self.balloons,*self.sfx,*self.breakouts]):raise ValueError('文字层必须属于本页格位')
        if any(sum(b.panel_id==f.panel_id for b in self.balloons)>4 or sum(s.panel_id==f.panel_id for s in self.sfx)>4 for f in self.frames):raise ValueError('每格最多四个气泡及四个拟声词')
        return self


class LayoutWrite(Strict):
    expected_revision:int=Field(ge=1)
    data:Composition


class PreviewRequest(Strict):
    data:Composition


class CreateComposition(Strict):
    template:Literal['grid','webtoon']='grid'
    title:str=Field(default='漫画排版',min_length=1,max_length=120)


class ArrangeRequest(Strict):
    data:Composition
    target:Literal['frames','balloons']='frames'


class ExportSelection(Strict):
    id:str
    revision:int=Field(ge=1)


class ExportRequest(Strict):
    selections:list[ExportSelection]=Field(min_length=1,max_length=10)
    format:Literal['png','pdf']='png'
    dpi:int=Field(default=300,ge=72,le=400)

    @field_validator('selections')
    @classmethod
    def unique(cls,value):
        if len({v.id for v in value})!=len(value):raise ValueError('同一排版文档不可重复选择；请复制为新的排版变体')
        return value
