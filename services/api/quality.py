"""Explainable readiness score; unmeasured visual dimensions remain unknown."""
import hashlib,json
from fastapi import APIRouter
from pydantic import Field
from .schemas import Strict
from .production import digest

class QualityCheck(Strict):
    name:str
    weight:int
    passed:bool
    reason:str

class PanelQuality(Strict):
    panel_id:str
    technical_score:int=Field(ge=0,le=100)
    checks:list[QualityCheck]
    visual:dict
    fingerprint:str

class PageQuality(Strict):
    schema_version:str='5'
    page_id:str
    technical_score:float
    score_kind:str='technical_readiness_only'
    panels:list[PanelQuality]
    rhythm_warnings:list[str]
    layout_checks:list[dict]=Field(default_factory=list)
    automatic_redraw:bool=False
    human_confirmation_required:bool=True

class Quality:
    def __init__(self,p):
        self.p=p;self.router=APIRouter(prefix='/api/quality')
        self.router.add_api_route('/pages/{ident}',self.page,methods=['GET'],response_model=PageQuality)

    def page(self,ident:str):
        page=self.p.item(ident,'page');panels=[v for v in self.p.store.list('panel',page['project_id']) if v['data']['page_id']==ident];result=[]
        for panel in panels:
            with self.p.store.db() as db:
                row=db.execute('SELECT * FROM panel_outputs WHERE panel_id=? AND adopted=1',(panel['id'],)).fetchone()
                approval=db.execute('SELECT revision FROM approvals WHERE entity_id=?',(panel['id'],)).fetchone()
                report=db.execute('SELECT * FROM review_reports WHERE output_id=? ORDER BY created_at DESC LIMIT 1',(row['id'],)).fetchone() if row else None
            output=dict(row) if row else None;metadata=json.loads(row['metadata']) if row else {};good_hash=False
            if row:
                asset=self.p.consistency.asset(row['asset_id']);path=self.p.store.root/'assets'/asset['filename']
                good_hash=path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==asset['sha256']==metadata.get('output_sha256')
            checks=[QualityCheck(name='当前分镜确认',weight=15,passed=bool(approval and approval[0]==panel['revision']),reason='确认必须绑定当前修订'),QualityCheck(name='已采用图片',weight=20,passed=bool(row),reason='由用户采用的画格候选'),QualityCheck(name='图片对应当前分镜',weight=20,passed=bool(row and row['panel_revision']==panel['revision']),reason='旧分镜图片仍可使用，但需要人工复核'),QualityCheck(name='资产完整',weight=25,passed=good_hash,reason='原文件 SHA256 与生成追溯一致'),QualityCheck(name='生成参数可追溯',weight=20,passed=bool(metadata.get('prompt_id') and metadata.get('inputs',{}).get('workflow',{}).get('sha256') and metadata.get('compiled',{}).get('graph')),reason='需要原 prompt_id、工作流哈希及实际编译图')]
            issues=json.loads(report['data']).get('issues',[]) if report else []
            stale=bool(report and report['fingerprint']!=self.p.review.fingerprint(self.p.review.output(row['id'])))
            dimensions={'identity','style_adherence','anatomy','continuity','composition','visibility','outfit','prop','style_context'}
            qualified={v for model in self.p.review.calibration() for v in model.get('qualified_categories',[])}
            known=[v for v in issues if not stale and v['category'] in dimensions & qualified and v['status'] in ('pass','warn','fail')];unknown=[v for v in ['identity','style_adherence','anatomy','continuity','composition','visibility','outfit','prop','style_context'] if not any(i['category']==v for i in known)]
            total=9;coverage=round(100*min(len({v['category'] for v in known}),total)/total,1) if not stale else 0
            visual={'report_id':report['id'] if report else None,'stale':stale,'measured_coverage_percent':coverage,'issues':issues,'unknown_categories':unknown if issues else ['identity','style_adherence','anatomy','continuity','composition','visibility','outfit','prop','style_context'],'aesthetic_score':None,'note':'视觉维度未经校准、未测量或已过期时不计为通过；技术分不是审美分'}
            result.append(PanelQuality(panel_id=panel['id'],technical_score=sum(c.weight for c in checks if c.passed),checks=checks,visual=visual,fingerprint=digest({'panel':panel,'output':output,'checks':[c.model_dump() for c in checks],'report':dict(report) if report else None})))
        from .layout_schemas import Composition
        from fastapi import HTTPException
        layout_checks=[]
        for item in self.p.store.list('page_composition',page['project_id']):
            if item['data']['page_id']!=ident:continue
            try:check=self.p.layout.check(Composition.model_validate(item['data']),page['project_id'],final=True)
            except (HTTPException,ValueError,OSError) as exc:check={'errors':[{'id':'page','message':str(exc)}],'warnings':[]}
            layout_checks.append({'id':item['id'],'revision':item['revision'],**check})
        return PageQuality(layout_checks=layout_checks,page_id=ident,technical_score=round(sum(v.technical_score for v in result)/len(result),1) if result else 0,panels=result,rhythm_warnings=self.p.rhythm_warnings([v['data'] for v in panels])).model_dump()
