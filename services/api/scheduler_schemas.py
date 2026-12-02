from typing import Literal
from pydantic import Field,model_validator
from .schemas import Strict
from .production_schemas import GenerateRequest


class ResourcePolicy(Strict):
    gpu_index:int=Field(default=0,ge=0,le=15)
    min_free_mib:int=Field(default=1536,ge=128,le=131072)
    wait_timeout_seconds:int=Field(default=300,ge=10,le=3600)
    max_retries:int=Field(default=2,ge=0,le=2)


class BatchItem(Strict):
    panel_id:str
    request:GenerateRequest
    depends_on:list[str]=Field(default_factory=list,max_length=31)


class BatchRequest(Strict):
    name:str=Field(default='批量单格生成',min_length=1,max_length=120)
    request_key:str=Field(min_length=8,max_length=100)
    priority:int=Field(default=0,ge=-10,le=10)
    items:list[BatchItem]=Field(min_length=1,max_length=32)
    @model_validator(mode='after')
    def dag(self):
        ids={v.panel_id for v in self.items}
        if len(ids)!=len(self.items):raise ValueError('批次中不可重复同一个画格')
        edges={v.panel_id:set(v.depends_on) for v in self.items}
        if any(v.panel_id in v.depends_on or not set(v.depends_on)<=ids for v in self.items):raise ValueError('依赖必须是本批其他画格')
        resolved=set()
        while True:
            ready={i for i,e in edges.items() if e<=resolved}
            if ready<=resolved:break
            resolved|=ready
        if resolved!=ids:raise ValueError('批次依赖不能成环')
        return self


class JobPriority(Strict):
    priority:int=Field(ge=-10,le=10)


class RunRequest(Strict):
    title:str=Field(default='漫画生产运行',min_length=1,max_length=120)
    style_id:str
    story_id:str|None=None
    analysis_id:str|None=None
    page_id:str|None=None
    @model_validator(mode='after')
    def source(self):
        if sum(bool(v) for v in (self.story_id,self.analysis_id,self.page_id))!=1:raise ValueError('请选择一个故事、分析或页面作为起点')
        return self


class AdvanceRun(Strict):
    expected_revision:int=Field(ge=1)
    panels:int=Field(default=4,ge=1,le=16)
    batch:BatchRequest|None=None
    accept_outputs:bool=False
    skip_visual_review:bool=False
    accept_quality:bool=False
    composition_id:str|None=None
    format:Literal['png','pdf']='png'
    dpi:int=Field(default=300,ge=72,le=400)
