"""Human-gated persisted production state machine. Dispatch is idempotent."""
import json,uuid
from fastapi import APIRouter,HTTPException
from .scheduler import DISPATCH
from .scheduler_schemas import RunRequest,AdvanceRun
from .production_schemas import AnalyzeRequest,StoryboardRequest
from .review_schemas import ReviewRequest
from .layout_schemas import ExportRequest,ExportSelection
from .production import encoded
from .store import now


class Runs:
    def __init__(self,production):
        self.p=production;self.store=production.store;self.router=APIRouter(prefix='/api/agents');self.routes()

    def get(self,ident):
        with self.store.db() as db:r=db.execute('SELECT * FROM production_runs WHERE id=?',(ident,)).fetchone()
        if not r:raise HTTPException(404,'运行不存在')
        return dict(r,data=json.loads(r['data']))

    def save(self,run,data):
        with self.store.db() as db:
            r=db.execute('UPDATE production_runs SET revision=revision+1,data=?,updated_at=? WHERE id=? AND revision=?',(encoded(data),now(),run['id'],run['revision']))
            if r.rowcount!=1:raise HTTPException(409,'运行状态已变化，请刷新')
        return self.get(run['id'])

    def tick(self):
        with self.store.db() as db:ids=[r[0] for r in db.execute('SELECT id FROM production_runs')]
        for ident in ids:
            run=self.get(ident);d=run['data']
            if d.get('paused') or d['stage'] not in ('analyzing','storyboarding','generating','reviewing','exporting'):continue
            if d['stage']=='generating':
                batch=self.p.scheduler.batch(d['batch_id']);statuses=[j['status'] for j in batch['jobs']]
                if not statuses or any(s!='succeeded' for s in statuses):continue
                d['stage']='outputs_review'
            else:
                with self.store.db() as db:jobs=[dict(db.execute('SELECT * FROM jobs WHERE id=?',(j,)).fetchone()) for j in d['pending_jobs']]
                if any(j['status']!='succeeded' for j in jobs):continue
                if d['stage']=='analyzing':d['analysis_id']=json.loads(jobs[0]['result'])['analysis_id'];d['stage']='cast_review'
                elif d['stage']=='storyboarding':d['page_id']=json.loads(jobs[0]['result'])['page_id'];d['stage']='panels_review'
                elif d['stage']=='reviewing':d['stage']='quality_review'
                else:d['stage']='complete'
            d.setdefault('history',[]).append({'stage':d['stage'],'at':now(),'automatic':True})
            try:self.save(run,d)
            except HTTPException as exc:
                if exc.status_code!=409:raise

    def advance(self,ident,body):
        self.tick();run=self.get(ident)
        if run['revision']!=body.expected_revision:raise HTTPException(409,'运行已更新，请刷新')
        d=run['data']
        if d.get('paused'):raise HTTPException(409,'请先恢复运行')
        if d['stage']=='dispatching':
            payload=AdvanceRun.model_validate(d['dispatch']['body']);stage=d['dispatch']['stage'];key=d['dispatch']['key']
        else:
            stage=d['stage'];key=f"{ident}:{run['revision']}:{stage}";payload=body
            if stage not in ('story_ready','cast_review','panels_review','outputs_review','quality_review','layout_review'):raise HTTPException(409,'等待任务完成或处理失败项；不会重复派发')
            d['dispatch']={'stage':stage,'key':key,'body':body.model_dump()};d['stage']='dispatching';run=self.save(run,d)
        token=DISPATCH.set({'run':ident,'key':key})
        try:
            project=run['project_id'];pending=[]
            if stage=='story_ready':
                story=self.p.item(d['story_id'],'story',project)
                pending=[self.p.actions['analyze'](project,AnalyzeRequest(story_id=story['id'],expected_revision=story['revision']))['id']];next_stage='analyzing'
            elif stage=='cast_review':
                analysis=self.p.item(d['analysis_id'],'analysis',project)
                pending=[self.p.actions['storyboard'](project,StoryboardRequest(analysis_id=analysis['id'],expected_revision=analysis['revision'],style_id=d['style_id'],panels=payload.panels))['id']];next_stage='storyboarding'
            elif stage=='panels_review':
                if payload.batch is None:raise HTTPException(422,'请提交本页画格及各自参考绑定')
                panels={v['id'] for v in self.store.list('panel',project) if v['data']['page_id']==d['page_id']}
                if {v.panel_id for v in payload.batch.items}!=panels:raise HTTPException(422,'批次必须恰好覆盖本页有效画格')
                if any(v.request.style_id!=d['style_id'] or v.request.bypass for v in payload.batch.items):raise HTTPException(422,'运行批次必须使用已确认画风和当前分镜')
                batch=payload.batch.model_copy(update={'request_key':key});d['batch_id']=self.p.scheduler.create_batch(project,batch,ident)['id'];next_stage='generating'
            elif stage=='outputs_review':
                if not payload.accept_outputs:raise HTTPException(422,'请先逐格采用所需候选并确认')
                with self.store.db() as db:
                    outputs=[dict(v) for v in db.execute("SELECT o.* FROM panel_outputs o JOIN entities e ON e.id=o.panel_id WHERE e.project_id=? AND e.kind='panel' AND json_extract(e.data,'$.page_id')=? AND o.adopted=1",(project,d['page_id']))]
                panels=[v for v in self.store.list('panel',project) if v['data']['page_id']==d['page_id']]
                if len(outputs)!=len(panels) or any(o['panel_revision']!=self.p.item(o['panel_id'])['revision'] for o in outputs):raise HTTPException(409,'本页每格需采用当前分镜修订的图片')
                if not payload.skip_visual_review:
                    for o in outputs:
                        DISPATCH.set({'run':ident,'key':key+':'+o['id']})
                        pending.append(self.p.review.enqueue_review(o['id'],ReviewRequest())['id'])
                    next_stage='reviewing'
                else:next_stage='quality_review';d['visual_review_skipped']=True
            elif stage=='quality_review':
                if not payload.accept_quality:raise HTTPException(422,'请检查质量报告并明确人工确认')
                d['quality_snapshot']=self.p.quality.page(d['page_id']);next_stage='layout_review'
            else:
                if not payload.composition_id:raise HTTPException(422,'请在页面编辑器完成排版，并选择保存的修订')
                composition=self.p.item(payload.composition_id,'page_composition',project)
                if composition['data']['page_id']!=d['page_id']:raise HTTPException(422,'排版不属于此页')
                pending=[self.p.layout.actions['export'](project,ExportRequest(selections=[ExportSelection(id=composition['id'],revision=composition['revision'])],format=payload.format,dpi=payload.dpi))['id']];next_stage='exporting'
            d['pending_jobs']=pending;d['stage']=next_stage;d.pop('dispatch',None)
            d.setdefault('history',[]).append({'stage':next_stage,'at':now(),'automatic':False,'skip_visual_review':payload.skip_visual_review})
            return self.save(run,d)
        except Exception:
            # Dispatch keys remain recoverable after a crash; ordinary validation failures return to the manual gate.
            with self.store.db() as db:
                pending=db.execute('SELECT 1 FROM job_controls WHERE dispatch_key=? OR dispatch_key LIKE ?',(key,key+':%')).fetchone()
            if not pending:
                d['stage']=stage;d.pop('dispatch',None);self.save(run,d)
            raise
        finally:DISPATCH.reset(token)

    def routes(self):
        r=self.router
        @r.get('/projects/{project}/runs')
        def runs(project:str):
            self.p.item(project,'project');self.tick()
            with self.store.db() as db:ids=[v[0] for v in db.execute('SELECT id FROM production_runs WHERE project_id=? ORDER BY updated_at DESC',(project,))]
            return [self.get(i) for i in ids]
        @r.post('/projects/{project}/runs')
        def create(project:str,body:RunRequest):
            self.p.item(project,'project');self.p.item(body.style_id,'style',project)
            field=next(v for v in ('story_id','analysis_id','page_id') if getattr(body,v));kind=field[:-3];self.p.item(getattr(body,field),kind,project)
            ident=str(uuid.uuid4());d=body.model_dump(exclude_none=True)|{'stage':{'story_id':'story_ready','analysis_id':'cast_review','page_id':'panels_review'}[field],'paused':False,'history':[],'pending_jobs':[]}
            with self.store.db() as db:db.execute('INSERT INTO production_runs VALUES(?,?,?,?,?)',(ident,project,1,encoded(d),now()))
            return self.get(ident)
        @r.post('/runs/{ident}/advance')
        def advance(ident:str,body:AdvanceRun):return self.advance(ident,body)
        @r.post('/runs/{ident}/{action}')
        def control(ident:str,action:str,expected_revision:int):
            if action not in ('pause','resume'):raise HTTPException(422)
            run=self.get(ident)
            if run['revision']!=expected_revision:raise HTTPException(409,'运行已变化')
            d=run['data'];d['paused']=action=='pause';return self.save(run,d)
