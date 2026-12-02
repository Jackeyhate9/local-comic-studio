from typing import Literal
from pydantic import Field,model_validator
from .schemas import Strict

Role=Literal['identity_face','identity_body','outfit','style','composition','prop']
Status=Literal['pass','warn','fail','unknown','spec_conflict']


class ReferenceProfile(Strict):
    expected_revision:int=Field(default=0,ge=0)
    role:Role
    view:Literal['front','side','back','detail','sheet','other']='other'
    confirmed:bool=False
    notes:str=Field(default='',max_length=1000)


class CropRequest(Strict):
    bbox:list[float]=Field(min_length=4,max_length=4)
    target_entity_id:str|None=None
    @model_validator(mode='after')
    def coordinates(self):
        x1,y1,x2,y2=self.bbox
        if not (0<=x1<x2<=1 and 0<=y1<y2<=1):raise ValueError('裁剪区域必须为有效的 0—1 坐标')
        return self


class ReferenceBinding(Strict):
    asset_id:str
    role:Role
    character_id:str|None=None
    outfit_id:str|None=None
    style_id:str|None=None
    source_revision:int=Field(ge=1)


class VisibleSubject(Strict):
    character_id:str
    outfit_id:str|None=None
    visibility:Literal['full','face','back','hands','depiction','offscreen']
    position:str=Field(default='',max_length=200)


class ReviewPolicy(Strict):
    expected_revision:int=Field(default=0,ge=0)
    model:str=Field(default='',max_length=200)
    auto_redraw:bool=False


class ReviewRequest(Strict):
    regions:dict[str,list[float]]=Field(default_factory=dict)
    categories:list[Literal['prop','outfit','visibility','composition','style_context','identity','style_adherence','anatomy','continuity']]=Field(default_factory=lambda:['prop','outfit','visibility','composition','style_context'])
    @model_validator(mode='after')
    def validate_regions(self):
        if len(self.regions)>1:raise ValueError('当前校准协议每次仅支持一个目标区域，请分次审核')
        if not self.categories or len(set(self.categories))!=len(self.categories):raise ValueError('审核维度必须非空且不重复')
        for key,box in self.regions.items():
            if not key.strip() or len(key)>100:raise ValueError('区域标签必须为 1—100 字')
            CropRequest(bbox=box)
        return self


class ReviewIssue(Strict):
    category:Literal['prop','outfit','visibility','composition','style_context','identity','style_adherence','anatomy','continuity','spec_conflict','integrity','dependencies']
    status:Status
    severity:Literal['blocking','review','suggestion']
    expected:str=Field(max_length=1000)
    observed:str=Field(min_length=1,max_length=1200)
    evidence_ids:list[str]=Field(min_length=1,max_length=8)
    suggestion:str=Field(max_length=1200)


class VisualReport(Strict):
    schema_version:Literal['3']
    issues:list[ReviewIssue]=Field(min_length=1,max_length=12)


class ReviewDecision(Strict):
    decision:Literal['accept','reject','manual_review']
    note:str=Field(default='',max_length=2000)
