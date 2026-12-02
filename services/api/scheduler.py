"""Persisted two-lane orchestration. Never retry an uncertain image submission."""
import asyncio,contextvars,hashlib,json,time,uuid
import httpx
from fastapi import APIRouter,HTTPException
from .resources import Resources
from .scheduler_schemas import ResourcePolicy,BatchRequest,JobPriority
from .production import encoded,digest
from .providers import ComfyProvider
from .store import now

DISPATCH=contextvars.ContextVar('studio_dispatch',default=None)
WAITING=('queued','waiting_resource','waiting_dependencies')


def classify(exc,kind,checkpoint):
    message=str(exc).lower()
    if kind=='image' and checkpoint.get('stage')=='submitting':return 'submission_uncertain',False
    if any(s in message for s in ('out of memory','outofmemory','cuda error: out of memory','显存不足')):return 'oom',False
    if 'ComfyUI 正在执行其他任务' in str(exc):return 'resource_busy',False
    if isinstance(exc,(httpx.ConnectError,httpx.ConnectTimeout,httpx.ReadTimeout,httpx.ReadError,httpx.WriteError,httpx.RemoteProtocolError)):return 'transport',True
    if isinstance(exc,httpx.HTTPStatusError) and exc.response.status_code in (429,502,503,504):return 'temporary_service',True
    return 'invalid_input_or_execution',False


class Scheduler:
    def __init__(self,production):
        self.production=production;self.store=production.store;self.resources=Resources(production.settings)
        self.router=APIRouter(prefix='/api/scheduler');self.routes()

    def policy(self):
        with self.store.db() as db:row=db.execute("SELECT value FROM settings WHERE key='resource_policy'").fetchone()
        return ResourcePolicy.model_validate_json(row[0]) if row else ResourcePolicy()

    def register(self,db,ident,kind,*,batch=None,run=None,priority=0,key=None):
        db.execute('INSERT OR IGNORE INTO job_controls(job_id,batch_id,run_id,lane,priority,max_retries,dispatch_key) VALUES(?,?,?,?,?,?,?)',(ident,batch,run,'cpu' if kind=='export' else 'gpu',priority,self.policy().max_retries,key))

    def set_status(self,db,ident,status,error=None):
        current=db.execute('SELECT status FROM jobs WHERE id=?',(ident,)).fetchone()
        if not current or current[0]=='cancelled':return
        db.execute('UPDATE jobs SET status=?,error=?,updated_at=? WHERE id=?',(status,error,now(),ident))
        if current[0]!=status:db.execute('INSERT INTO events(job_id,status,created_at) VALUES(?,?,?)',(ident,status,now()))

    async def claim(self,active_lanes):
        with self.store.db() as db:
            rows=[dict(r) for r in db.execute("""SELECT j.*,c.lane,c.next_at,c.priority,c.waiting_since FROM jobs j LEFT JOIN job_controls c ON c.job_id=j.id
                LEFT JOIN production_batches b ON b.id=c.batch_id LEFT JOIN production_runs r ON r.id=c.run_id
                WHERE j.status IN ('queued','waiting_resource','waiting_dependencies') AND COALESCE(b.state,'active')='active' AND COALESCE(json_extract(r.data,'$.paused'),0)=0
                ORDER BY CASE WHEN j.kind='export' THEN 0 ELSE 1 END,COALESCE(c.priority,0) DESC,j.created_at,j.id LIMIT 128""")]
        for row in rows:
            lane=row.get('lane') or ('cpu' if row['kind']=='export' else 'gpu')
            if lane in active_lanes or (row.get('next_at') or 0)>time.time():continue
            with self.store.db() as db:
                self.register(db,row['id'],row['kind'])
                deps=[r[0] for r in db.execute('SELECT j.status FROM job_dependencies d JOIN jobs j ON j.id=d.depends_on WHERE d.job_id=?',(row['id'],))]
                if any(s!='succeeded' for s in deps):self.set_status(db,row['id'],'waiting_dependencies','依赖未完成或失败，需要处理上游任务');continue
            if lane=='gpu':
                reason=Resources.reason(row,self.policy(),await self.resources.snapshot())
                if reason:
                    with self.store.db() as db:
                        ctl=db.execute('SELECT waiting_since FROM job_controls WHERE job_id=?',(row['id'],)).fetchone();start=ctl[0] or time.time()
                        self.set_status(db,row['id'],'paused' if time.time()-start>self.policy().wait_timeout_seconds else 'waiting_resource',reason)
                        db.execute('UPDATE job_controls SET waiting_since=?,last_failure=? WHERE job_id=?',(start,'resource_timeout' if time.time()-start>self.policy().wait_timeout_seconds else 'resource_wait',row['id']))
                    continue
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE');current=db.execute('SELECT * FROM jobs WHERE id=?',(row['id'],)).fetchone()
                if not current or current['status'] not in WAITING:continue
                if db.execute("SELECT 1 FROM jobs j JOIN job_controls c ON c.job_id=j.id WHERE j.status='running' AND c.lane=?",(lane,)).fetchone():continue
                ctl=db.execute('SELECT c.*,b.state AS batch_state,r.data AS run_data FROM job_controls c LEFT JOIN production_batches b ON b.id=c.batch_id LEFT JOIN production_runs r ON r.id=c.run_id WHERE c.job_id=?',(row['id'],)).fetchone()
                if ctl['batch_state']=='paused' or (ctl['run_data'] and json.loads(ctl['run_data']).get('paused')) or ctl['next_at']>time.time():continue
                if db.execute("SELECT 1 FROM job_dependencies d JOIN jobs j ON j.id=d.depends_on WHERE d.job_id=? AND j.status<>'succeeded'",(row['id'],)).fetchone():continue
                number=ctl['attempts']+1;self.set_status(db,row['id'],'running')
                db.execute('UPDATE job_controls SET attempts=?,waiting_since=NULL WHERE job_id=?',(number,row['id']))
                db.execute('INSERT INTO job_attempts(job_id,number,started_at,status,external_id,checkpoint,input_sha256) VALUES(?,?,?,?,?,?,?)',(row['id'],number,now(),'running',current['external_id'],current['checkpoint'],hashlib.sha256(current['input'].encode()).hexdigest()))
                return dict(current,lane=lane)
        return None

    def finished(self,ident):
        with self.store.db() as db:
            row=db.execute('SELECT * FROM jobs WHERE id=?',(ident,)).fetchone()
            if row:db.execute('UPDATE job_attempts SET ended_at=?,status=?,external_id=?,checkpoint=? WHERE job_id=? AND ended_at IS NULL',(now(),row['status'],row['external_id'],row['checkpoint'],ident))

    def failed(self,row,exc,checkpoint):
        category,safe=classify(exc,row['kind'],checkpoint);error=f'{type(exc).__name__}: {str(exc)[:1200]}'
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE');current=db.execute('SELECT * FROM jobs WHERE id=?',(row['id'],)).fetchone()
            if not current or current['status']=='cancelled':return
            self.register(db,row['id'],row['kind']);ctl=db.execute('SELECT * FROM job_controls WHERE job_id=?',(row['id'],)).fetchone()
            if category=='submission_uncertain' and not current['external_id']:status='reconcile_required';due=0
            elif category=='resource_busy':status='waiting_resource';due=time.time()+3
            elif safe and ctl['retries']<ctl['max_retries']:
                status='queued';due=time.time()+min(30,2**(ctl['retries']+1));db.execute('UPDATE job_controls SET retries=retries+1 WHERE job_id=?',(row['id'],))
            else:status='failed';due=0
            self.set_status(db,row['id'],status,error)
            db.execute('UPDATE job_controls SET last_failure=?,next_at=? WHERE job_id=?',(category,due,row['id']))
            db.execute('UPDATE job_attempts SET ended_at=?,status=?,error_class=?,error=?,external_id=?,checkpoint=? WHERE job_id=? AND ended_at IS NULL',(now(),status,category,error,current['external_id'],current['checkpoint'],row['id']))

    def batch(self,ident):
        with self.store.db() as db:
            batch=db.execute('SELECT * FROM production_batches WHERE id=?',(ident,)).fetchone()
            if not batch:raise HTTPException(404,'批次不存在')
            jobs=[dict(j) for j in db.execute('SELECT j.*,c.attempts,c.retries,c.last_failure,c.priority FROM jobs j JOIN job_controls c ON c.job_id=j.id WHERE c.batch_id=? ORDER BY j.created_at,j.id',(ident,))]
        data=dict(batch,data=json.loads(batch['data']),jobs=jobs)
        states=[j['status'] for j in jobs]
        data['counts']={s:states.count(s) for s in sorted(set(states))};data['completed']=states.count('succeeded');data['total']=len(states)
        data['result_state']='succeeded' if states and all(s=='succeeded' for s in states) else 'needs_attention' if any(s in ('failed','cancelled','reconcile_required','waiting_dependencies') for s in states) else batch['state']
        return data

    def create_batch(self,project,body,run_id=None):
        self.production.item(project,'project');prepared=[]
        with self.store.db() as db:existing=db.execute('SELECT id,data FROM production_batches WHERE project_id=? AND request_key=?',(project,body.request_key)).fetchone()
        if existing:
            if json.loads(existing['data'])['request']!=body.model_dump():raise HTTPException(409,'幂等标识已用于不同输入')
            return self.batch(existing['id'])
        for item in body.items:
            owner,data=self.production.prepare_image(item.panel_id,item.request)
            if owner!=project:raise HTTPException(422,'画格不属于本项目')
            data['manual_adoption']=True;prepared.append((item,data))
        stamp=now();ident=str(uuid.uuid4());mapping={item.panel_id:str(uuid.uuid4()) for item,_ in prepared};payload=body.model_dump()
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE');existing=db.execute('SELECT id,data FROM production_batches WHERE project_id=? AND request_key=?',(project,body.request_key)).fetchone()
            if existing:
                if json.loads(existing['data'])['request']!=payload:raise HTTPException(409,'幂等标识已用于不同输入')
                ident=existing['id']
            else:
                if db.execute("SELECT COUNT(*) FROM jobs WHERE kind<>'export' AND status IN ('queued','running','waiting_resource','waiting_dependencies','paused')").fetchone()[0]+len(prepared)>128:raise HTTPException(429,'待处理任务超过 128 项上限')
                db.execute('INSERT INTO production_batches VALUES(?,?,?,?,?,?)',(ident,project,body.request_key,'active',encoded({'request':payload,'panel_jobs':mapping}),stamp))
                for item,data in prepared:
                    job=mapping[item.panel_id]
                    db.execute('INSERT INTO jobs(id,project_id,status,input,created_at,updated_at,kind) VALUES(?,?,?,?,?,?,?)',(job,project,'queued',encoded(data),stamp,stamp,'image'))
                    self.register(db,job,'image',batch=ident,run=run_id,priority=body.priority)
                    db.execute('INSERT INTO events(job_id,status,created_at) VALUES(?,?,?)',(job,'queued',stamp))
                for item,_ in prepared:
                    for dep in item.depends_on:db.execute('INSERT INTO job_dependencies VALUES(?,?)',(mapping[item.panel_id],mapping[dep]))
        return self.batch(ident)

    async def retry_image(self,ident):
        with self.store.db() as db:r=db.execute('SELECT * FROM jobs WHERE id=?',(ident,)).fetchone()
        if not r or r['kind']!='image' or r['status'] not in ('failed','interrupted','cancelled'):raise HTTPException(409,'当前图像任务不可恢复')
        row=dict(r);checkpoint=json.loads(row['checkpoint']);clear=False
        if checkpoint.get('stage')=='submitting' and not row['external_id']:raise HTTPException(409,'提交不确定，必须先对账')
        if row['external_id']:
            try:history=await ComfyProvider(json.loads(row['input'])['config']['comfy_url']).history(row['external_id'])
            except httpx.HTTPError:raise HTTPException(409,'无法核对原 prompt_id；先恢复 ComfyUI 连接')
            clear=bool(history and history.get('status',{}).get('status_str')=='error')
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE');latest=db.execute('SELECT status,external_id FROM jobs WHERE id=?',(ident,)).fetchone()
            if latest['status'] not in ('failed','interrupted','cancelled') or latest['external_id']!=row['external_id']:raise HTTPException(409,'任务状态已变化')
            self.register(db,ident,'image')
            if clear:
                db.execute('UPDATE job_attempts SET external_id=COALESCE(external_id,?),checkpoint=COALESCE(checkpoint,?) WHERE job_id=?',(row['external_id'],row['checkpoint'],ident))
                # Keep an audit even for legacy jobs without a claimed attempt.
                db.execute('INSERT OR IGNORE INTO job_attempts VALUES(?,?,?,?,?,?,?,?,?,?)',(ident,0,row['created_at'],now(),'known_failed','manual_resubmit','用户明确恢复已核实失败的外部任务',row['external_id'],row['checkpoint'],hashlib.sha256(row['input'].encode()).hexdigest()))
                db.execute("UPDATE jobs SET external_id=NULL,checkpoint='{}' WHERE id=?",(ident,))
            db.execute("UPDATE jobs SET status='queued',error=NULL,updated_at=? WHERE id=?",(now(),ident));db.execute('UPDATE job_controls SET next_at=0,waiting_since=NULL WHERE job_id=?',(ident,))
            db.execute('INSERT INTO events(job_id,status,created_at) VALUES(?,?,?)',(ident,'queued',now()))
        return {'status':'queued','known_failed_resubmission':clear}

    def routes(self):
        r=self.router
        @r.get('/resources')
        async def resources(force:bool=False):return {'policy':self.policy().model_dump(),'telemetry':await self.resources.snapshot(force),'automatic_redraw':False,'gpu_slots':1,'cpu_slots':1}
        @r.put('/resources/policy')
        def policy(body:ResourcePolicy):
            with self.store.db() as db:db.execute("INSERT OR REPLACE INTO settings VALUES('resource_policy',?)",(body.model_dump_json(),))
            return body
        @r.get('/projects/{project}/jobs')
        def jobs(project:str):
            self.production.item(project,'project')
            with self.store.db() as db:return [dict(v) for v in db.execute('SELECT j.*,c.lane,c.priority,c.attempts,c.retries,c.next_at,c.waiting_since,c.last_failure,c.batch_id FROM jobs j LEFT JOIN job_controls c ON c.job_id=j.id WHERE j.project_id=? ORDER BY j.created_at DESC,j.id LIMIT 128',(project,))]
        @r.get('/jobs/{ident}/attempts')
        def attempts(ident:str):
            with self.store.db() as db:return [dict(v) for v in db.execute('SELECT * FROM job_attempts WHERE job_id=? ORDER BY number',(ident,))]
        @r.put('/jobs/{ident}/priority')
        def priority(ident:str,body:JobPriority):
            with self.store.db() as db:
                row=db.execute('SELECT kind FROM jobs WHERE id=?',(ident,)).fetchone()
                if not row:raise HTTPException(404)
                self.register(db,ident,row[0]);db.execute('UPDATE job_controls SET priority=? WHERE job_id=?',(body.priority,ident))
            return body
        @r.post('/jobs/{ident}/resume')
        def resume(ident:str):
            with self.store.db() as db:
                row=db.execute('SELECT kind,status FROM jobs WHERE id=?',(ident,)).fetchone()
                if not row or row['status'] not in ('paused','waiting_resource','waiting_dependencies'):raise HTTPException(409,'此状态不能按等待任务继续')
                self.register(db,ident,row['kind']);db.execute('UPDATE job_controls SET waiting_since=NULL,next_at=0 WHERE job_id=?',(ident,));self.set_status(db,ident,'queued')
            return {'status':'queued'}
        @r.post('/projects/{project}/batches')
        def create(project:str,body:BatchRequest):return self.create_batch(project,body)
        @r.get('/projects/{project}/batches')
        def batches(project:str):
            self.production.item(project,'project')
            with self.store.db() as db:ids=[v[0] for v in db.execute('SELECT id FROM production_batches WHERE project_id=? ORDER BY created_at DESC',(project,))]
            return [self.batch(i) for i in ids]
        @r.post('/batches/{ident}/{action}')
        def batch_action(ident:str,action:str):
            self.batch(ident)
            if action not in ('pause','resume','cancel'):raise HTTPException(422)
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE');db.execute('UPDATE production_batches SET state=? WHERE id=?',('paused' if action!='resume' else 'active',ident))
                rows=db.execute('SELECT j.id,j.status FROM jobs j JOIN job_controls c ON c.job_id=j.id WHERE c.batch_id=?',(ident,)).fetchall()
                for job in rows:
                    if action=='cancel' and job['status'] in (*WAITING,'paused'):self.set_status(db,job['id'],'cancelled','批次取消了尚未执行项')
                    if action=='resume' and job['status']=='paused':self.set_status(db,job['id'],'queued');db.execute('UPDATE job_controls SET waiting_since=NULL,next_at=0 WHERE job_id=?',(job['id'],))
            return self.batch(ident)
