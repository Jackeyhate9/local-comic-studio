import asyncio
import hashlib
import io
import json
import time
import uuid
from .runtime_mode import information_only
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException
from PIL import Image,ImageOps

from .production_schemas import (AnalyzeRequest, ApplyCandidates, Bible, EditDocument,
    GenerateRequest, PagePlan, Panel, StoryboardRequest, WorkflowImport, ImageTextDecision)
from .generation_contract import OutputAcceptance,contract,contract_prompt
from .image_text import lettering, POLICY_VERSION
from .project_styles import ProjectStyles,output_style_hash,palette_check,rendering_contract,monochrome_description,fingerprint
from .providers import ComfyProvider, check_workflow, structured
from .schemas import Character
from .store import now
from .style_designs import structural,canvas as design_canvas,shift_references


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def chunks_for(text, size=3500):
    """Contiguous exact ranges, not lossy paragraph splitting."""
    chunks, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            boundary = text.rfind('\n', start + size // 2, end)
            if boundary >= 0:
                end = boundary + 1
        chunks.append({'id': f'chunk_{len(chunks)+1}', 'start': start, 'end': end, 'text': text[start:end]})
        start = end
    return chunks


def validate_evidence(document, chunks):
    lookup = {c['id']: c['text'] for c in chunks}
    entries = document.characters + document.scenes if isinstance(document, Bible) else document.panels
    for entry in entries:
        evidence = entry.evidence if hasattr(entry, 'evidence') else entry.source_evidence
        for e in evidence:
            if e.chunk_id not in lookup or e.quote not in lookup[e.chunk_id]:
                raise ValueError('原文引用不存在：' + e.chunk_id + ' / ' + e.quote[:80])


def merge_bibles(parts):
    result = {'schema_version': '2', 'background': '', 'summary': '', 'characters': [], 'chapters': [], 'scenes': [], 'relationships': [], 'timeline': [], 'unknowns': []}
    by_name = {}
    for index, part in enumerate(parts):
        people = {}
        for person in part['characters']:
            original_key = person['key']
            name = person['name']
            if name not in by_name:
                person = dict(person, key='character_' + str(len(by_name)+1))
                by_name[name] = person
                result['characters'].append(person)
            else:
                existing = by_name[name]
                existing['evidence'] = (existing['evidence'] + person['evidence'])[:10]
                existing['aliases'] = list(dict.fromkeys(existing['aliases'] + person['aliases']))[:12]
            people[original_key] = by_name[name]['key']
        scenes = {}
        for scene in part['scenes']:
            key = f'chunk{index+1}_{scene["key"]}'
            scenes[scene['key']] = key
            result['scenes'].append(dict(scene, key=key, character_keys=[people[k] for k in scene['character_keys']]))
        for chapter in part['chapters']:
            result['chapters'].append(dict(chapter, scene_keys=[scenes[k] for k in chapter['scene_keys']]))
        for field in ['relationships', 'timeline', 'unknowns']:
            result[field].extend(part[field])
        for field in ['background', 'summary']:
            result[field] = (result[field] + '\n' + part[field]).strip()[:3000]
    # Exact-name merging is a conservative proposal; aliases are still reviewed by the user.
    return Bible.model_validate(result).model_dump()


class Production:
    def __init__(self, store, settings):
        self.store, self.settings = store, settings
        self.router = APIRouter(prefix='/api/production')
        self.styles=ProjectStyles(self)
        self.acceptance=OutputAcceptance(self)
        self.routes()

    def item(self, ident, kind=None, project=None):
        item = self.store.get(ident)
        if not item or (kind and item['kind'] != kind) or (project and item['project_id'] != project):
            raise HTTPException(404, '生产档案不存在或不属于当前项目')
        return item

    def same_revision(self, item, expected):
        if item['revision'] != expected:
            raise HTTPException(409, '输入修订已变化，请重新载入')

    def approved(self, item, bypass):
        with self.store.db() as db:
            row = db.execute('SELECT revision FROM approvals WHERE entity_id=?', (item['id'],)).fetchone()
        if not bypass and (not row or row[0] != item['revision']):
            raise HTTPException(409, '当前修订尚未确认；请先确认或明确勾选跳过')

    def dependency_check(self, item, bypass):
        with self.store.db() as db:
            link = db.execute('SELECT l.source_revision,s.revision FROM production_links l JOIN entities s ON s.id=l.source_id WHERE l.entity_id=?',(item['id'],)).fetchone()
        if link and link[0]!=link[1] and not bypass:
            raise HTTPException(409,'上游内容已更新，请复核当前结果或明确跳过')

    def enqueue(self, project, kind, data):
        if information_only(self.store.root):raise HTTPException(423,'当前仅核对信息界面，生产任务已停用')
        from .scheduler import DISPATCH
        dispatch=DISPATCH.get()
        ident, stamp = str(uuid.uuid4()), now()
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if dispatch:
                old=db.execute('SELECT job_id FROM job_controls WHERE dispatch_key=?',(dispatch['key'],)).fetchone()
                if old:return {'id':old[0]}
            if db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running','waiting_resource','waiting_dependencies','paused') AND CASE WHEN ?='export' THEN kind='export' ELSE kind<>'export' END",(kind,)).fetchone()[0] >= (10 if kind=='export' else 128):
                raise HTTPException(429, '任务队列已满')
            db.execute('INSERT INTO jobs(id,project_id,status,input,created_at,updated_at,kind) VALUES(?,?,?,?,?,?,?)', (ident, project, 'queued', encoded(data), stamp, stamp, kind))
            db.execute('INSERT INTO events(job_id,status,created_at) VALUES(?,?,?)', (ident, 'queued', stamp))
            if hasattr(self,'scheduler'):self.scheduler.register(db,ident,kind,run=dispatch['run'] if dispatch else None,key=dispatch['key'] if dispatch else None)
        return {'id': ident}

    def update_job(self, ident, **fields):
        allowed = {'status', 'checkpoint', 'external_id', 'progress', 'result', 'error'}
        assert set(fields) <= allowed
        with self.store.db() as db:
            current = db.execute('SELECT status FROM jobs WHERE id=?', (ident,)).fetchone()
            if not current or current[0] == 'cancelled':
                raise asyncio.CancelledError()
            fields['updated_at'] = now()
            db.execute('UPDATE jobs SET ' + ','.join(k+'=?' for k in fields) + ' WHERE id=?', (*fields.values(), ident))
            if 'status' in fields:
                db.execute('INSERT INTO events(job_id,status,created_at) VALUES(?,?,?)', (ident, fields['status'], now()))

    def link(self, ident, parent, source, revision, ordinal=0):
        with self.store.db() as db:
            db.execute('INSERT OR REPLACE INTO production_links VALUES(?,?,?,?,?)', (ident, parent, source, revision, ordinal))

    def snapshot(self, item):
        return {k: item[k] for k in ['id', 'kind', 'revision', 'data']}

    def workflow(self, ident):
        builtins={'qwen-local':('qwen-one-reference.json','本地 Qwen 单格参考图'), 'minimax-local':('minimax-one-reference.json','本地 MiniMax 图像参考')}
        if ident in builtins:
            filename,name=builtins[ident]
            graph = json.loads((Path(__file__).resolve().parents[2] / 'workflows'/filename).read_text(encoding='utf8'))
            result = {'graph': graph, 'mapping': {'encoder': '7', 'reference': '4', 'noise': '5', 'save': '10'}, 'name': name}
        else:
            result = self.item(ident, 'workflow')['data']
        check_workflow(result['graph'], result['mapping'])
        return result | {'sha256': digest(result)}

    def prepare_image(self, ident, body):
        panel = self.item(ident, 'panel')
        self.same_revision(panel, body.expected_revision)
        self.approved(panel, body.bypass)
        self.dependency_check(panel, body.bypass)
        self.dependency_check(self.analysis_for_panel(panel), body.bypass)
        style,binding=self.styles.resolve(panel['project_id'],body.style_id)
        self.approved(style, body.bypass)
        workflow = self.workflow(body.workflow_id)
        if body.workflow_id not in ('qwen-local','minimax-local'):
            self.item(body.workflow_id, 'workflow', panel['project_id'])
        engine=self.style_engine.freeze(panel['project_id'],body.workflow_id)
        if engine:workflow=self.style_engine.compile({'data':engine['snapshot']})
        references = []
        condition_prompt=None
        if body.reference_bindings:
            references,condition_prompt=self.consistency.resolve(panel['project_id'],panel['data'],style,body.reference_bindings)
        with self.store.db() as db:
            for aid in body.asset_ids:
                row = db.execute('SELECT a.*,e.project_id,e.kind,e.data FROM assets a JOIN entities e ON e.id=a.entity_id WHERE a.id=?', (aid,)).fetchone()
                if not row or row['project_id'] != panel['project_id'] or row['kind'] not in ('character', 'outfit', 'style'):
                    raise HTTPException(422, '参考图无效或不属于当前项目')
                owner = json.loads(row['data'])
                if row['kind'] == 'character' and row['entity_id'] not in panel['data']['characters']:
                    raise HTTPException(422, '参考人物不在当前画格中')
                if row['kind'] == 'outfit' and owner['character_id'] not in panel['data']['characters']:
                    raise HTTPException(422, '参考服装不属于画格人物')
                if row['kind'] == 'style' and row['entity_id'] != style['id']:
                    raise HTTPException(422, '画风参考与所选画风不一致')
                references.append({k: row[k] for k in ['id','entity_id','kind','filename','sha256','entity_revision']})
        requested_references=[a['id'] for a in references]
        if structural(binding) and not body.edit_output_id:
            if workflow['graph'][workflow['mapping']['encoder']]['class_type']!='TextEncodeQwenImage21':raise HTTPException(422,'此造型画风尚未验证所选工作流的结构参考接口，请使用已验证的本地参考图工作流')
            native=self.designs.references(panel['project_id'],panel['data'],binding)
            references=native+[a for a in references if a['kind'] not in ('character','outfit')]
            if len(references)>4:raise HTTPException(422,'本画风人物设定与其他参考合计最多 4 张')
            condition_prompt='\n'.join(f'<image_{i+1}> is '+('the CONFIRMED target-style character design; preserve its facial abstraction, head/body ratio and contour language; change pose and expression. Clothing follows current panel outfit records, not a different outfit in this reference.' if a.get('design_output_id') else f'a {a.get("role",a["kind"])} reference; do not introduce its people.') for i,a in enumerate(references))
        if body.edit_output_id:
            source=self.review.output(body.edit_output_id)
            if not self.styles.matches(panel['project_id'],source['metadata'].get('inputs',{}).get('style',{}).get('data',{})):raise HTTPException(409,'修改参考来自其他画风；请取消当前画面文字修改，先用固定画风生成新图')
            if source['panel_id']!=panel['id']:raise HTTPException(422,'修改参考必须属于当前画格')
            if not panel['data'].get('image_text'):raise HTTPException(422,'请先填写画内指定文字')
            if len(references)>=4:raise HTTPException(422,'当前画面加人物/画风参考最多 4 张')
            asset=self.consistency.asset(source['asset_id'])
            if self.styles.check_asset(source['asset_id'],binding)['status']=='fail':raise HTTPException(409,'修改参考存在黑白颜色泄漏，请取消已有版本文字修改，先按当前画风完整生成本格')
            if condition_prompt:
                import re
                condition_prompt=re.sub(r'<image_(\d+)>',lambda m:f'<image_{int(m[1])+1}>',condition_prompt)
            else:condition_prompt='\n'.join(f'<image_{i+2}> is a {a["kind"]} reference for entity {a["entity_id"]}.' for i,a in enumerate(references))
            condition_prompt='Edit <image_1>, the existing panel image. Correct only the specified physical lettering. Preserve the scene, face, pose, hands, central cover illustration, paper texture and framing; do not replace the cover with a blank cover. '+condition_prompt
            references.insert(0,{k:asset[k] for k in ['id','entity_id','filename','sha256','entity_revision']}|{'kind':'scene_edit','source_output_id':source['id']})
        visual_contract=contract(panel['data'])
        # Feedback is consumed only by an explicit generation request; never auto-redraw.
        with self.store.db() as db:
            previous=db.execute('SELECT * FROM panel_outputs WHERE panel_id=? ORDER BY created_at DESC LIMIT 1',(ident,)).fetchone()
            if previous and previous['panel_revision']==panel['revision']:
                last=dict(previous,metadata=json.loads(previous['metadata']));review=self.acceptance.record(last,db)
                if review and review['decision']=='reject' and review.get('note') and output_style_hash(last['metadata'])==fingerprint(style['data']):
                    visual_contract['repair_feedback']={'source_output_id':previous['id'],'source_sha256':last['metadata']['output_sha256'],'note':review['note']}
        if engine:
            if not condition_prompt:condition_prompt='\n'.join(f'<image_{i+1}> is a {a["kind"]} reference.' for i,a in enumerate(references))
            for a in engine['reference_assets']:
                if a['id'] not in [x['id'] for x in references]:
                    references.append(a);condition_prompt+=f'\n<image_{len(references)}> is a style rendering reference only; do not borrow its people.'
            if len(references)>4:raise HTTPException(422,'人物、画风与编辑参考合计最多 4 张')
        return panel['project_id'], {'style_engine':engine,'panel': self.snapshot(panel), 'style': self.snapshot(style),
            'characters': [self.snapshot(self.item(c, 'character', panel['project_id'])) for c in panel['data']['characters']],
            'outfits': [self.snapshot(self.item(c, 'outfit', panel['project_id'])) for c in panel['data']['outfit_ids']],
            'references': references, 'requested_reference_ids':requested_references, 'condition_prompt':condition_prompt,'workflow': workflow, 'seed': body.seed, 'config': self.settings().model_dump(), 'bypass': body.bypass,'edit_output_id':body.edit_output_id,'style_binding':binding,'generation_contract':visual_contract}

    def routes(self):
        router = self.router

        @router.get('/projects/{project}/state')
        def state(project: str):
            self.item(project, 'project')
            style_status=self.styles.status(project)
            items = {kind: self.store.list(kind, project) for kind in ['analysis', 'chapter', 'scene', 'page', 'panel', 'archived_panel', 'workflow', 'style_proposal']}
            with self.store.db() as db:
                items['candidate_links'] = [dict(r) for r in db.execute('SELECT c.* FROM candidate_links c JOIN entities e ON e.id=c.analysis_id WHERE e.project_id=?', (project,))]
                items['outputs'] = [dict(r) | {'metadata': json.loads(r['metadata'])} for r in db.execute("SELECT o.* FROM panel_outputs o JOIN entities e ON e.id=o.panel_id WHERE e.project_id=? AND e.kind IN ('panel','archived_panel') ORDER BY o.created_at DESC", (project,))]
                reviews={r['output_id']:json.loads(r['data']) for r in db.execute('SELECT t.* FROM image_text_reviews t JOIN panel_outputs o ON o.id=t.output_id JOIN entities e ON e.id=o.panel_id WHERE e.project_id=?',(project,))}
                for output in items['outputs']:output['image_text_review']=reviews.get(output['id'])
                items['dependencies'] = [dict(r) for r in db.execute('SELECT l.*,s.revision AS current_source_revision FROM production_links l JOIN entities e ON e.id=l.entity_id LEFT JOIN entities s ON s.id=l.source_id WHERE e.project_id=?', (project,))]
            for output in items['outputs']:output['visual_acceptance']=self.acceptance.record(output)
            return items|{'style_binding':style_status}

        @router.post('/projects/{project}/analyze')
        def analyze(project: str, body: AnalyzeRequest):
            story = self.item(body.story_id, 'story', project)
            self.same_revision(story, body.expected_revision)
            self.approved(story, body.bypass)
            if not story['data']['text'].strip() or len(story['data']['text']) > 70000:
                raise HTTPException(422, '单次解析支持 1—70000 字，超出请按章选择；不会静默截断')
            config = self.settings()
            if not config.model:
                raise HTTPException(422, '请先选择并保存 Ollama 模型')
            return self.enqueue(project, 'analysis', {'source': self.snapshot(story), 'config': config.model_dump(), 'bypass': body.bypass, 'prompt_version': 'story-bible-2'})

        @router.put('/documents/{ident}')
        def edit_document(ident: str, body: EditDocument):
            old = self.item(ident)
            if old['kind'] not in ('analysis', 'panel'):
                raise HTTPException(422, '仅支持故事结构与画格编辑')
            self.same_revision(old, body.expected_revision)
            try:
                if old['kind'] == 'analysis':
                    data = dict(old['data'])
                    bible = Bible.model_validate(body.data)
                    validate_evidence(bible, data['chunks'])
                    data['bible'] = bible.model_dump()
                else:
                    panel = Panel.model_validate(body.data)
                    if any(getattr(panel, key) != old['data'][key] for key in ['panel_id', 'page_id', 'scene_id']):
                        raise ValueError('画格、页和场景 ID 不能通过正文编辑改变')
                    self.validate_panel(panel, old['project_id'], self.analysis_for_panel(old)['data']['chunks'])
                    data = panel.model_dump()
                return self.store.write(old['kind'], old['project_id'], data, ident, body.expected_revision)
            except ValueError as e:
                raise HTTPException(422, str(e))

        @router.post('/documents/{ident}/approve')
        def approve_document(ident: str, expected_revision: int, skipped: bool = False):
            old = self.item(ident)
            if old['kind'] not in ('analysis', 'panel', 'page'):
                raise HTTPException(422)
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE')
                revision = db.execute('SELECT revision FROM entities WHERE id=?',(ident,)).fetchone()[0]
                if revision != expected_revision:
                    raise HTTPException(409, '当前修订已变化')
                db.execute('INSERT OR REPLACE INTO approvals VALUES(?,?,?,?,?,?)',(old['project_id'],ident,ident,revision,'skipped' if skipped else 'confirmed',now()))
            return {'revision':revision}

        @router.post('/analyses/{ident}/characters')
        def apply_candidates(ident: str, body: ApplyCandidates):
            analysis = self.item(ident, 'analysis')
            self.same_revision(analysis, body.expected_revision)
            candidates = {c['key']: c for c in analysis['data']['bible']['characters']}
            if len({d.key for d in body.decisions}) != len(body.decisions) or any(d.key not in candidates for d in body.decisions):
                raise HTTPException(422, '候选 key 重复或不存在')
            result = []
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE')
                if db.execute('SELECT revision FROM entities WHERE id=?', (ident,)).fetchone()[0] != body.expected_revision:
                    raise HTTPException(409, '故事结构已更新')
                for decision in body.decisions:
                    previous = db.execute('SELECT * FROM candidate_links WHERE analysis_id=? AND candidate_key=?', (ident, decision.key)).fetchone()
                    if previous:
                        result.append(dict(previous));continue
                    character_id = None
                    if decision.action == 'link':
                        row = db.execute("SELECT id FROM entities WHERE id=? AND project_id=? AND kind='character'", (decision.character_id, analysis['project_id'])).fetchone()
                        if not row:
                            raise HTTPException(422, '关联人物不属于本项目')
                        character_id = row[0]
                    elif decision.action == 'create':
                        candidate = candidates[decision.key]
                        data = Character(name=candidate['name'], description=candidate['description'], personality=candidate['personality'], voice_style=candidate['voice_style'],**{k:candidate.get(k,'') for k in ['face_features','hairstyle','body_shape','age_appearance']}).model_dump()
                        character_id, stamp = str(uuid.uuid4()), now()
                        db.execute('INSERT INTO entities VALUES(?,?,?,?,?,0,?,?)', (character_id, analysis['project_id'], 'character', encoded(data), 1, stamp, stamp))
                        db.execute('INSERT INTO revisions VALUES(?,?,?,?)', (character_id, 1, encoded(data), stamp))
                        if candidate.get('clothing') or candidate.get('accessories'):
                            outfit_id=str(uuid.uuid4())
                            outfit={'character_id':character_id,'name':'原文服装','clothing':candidate.get('clothing',''),'accessories':candidate.get('accessories','')}
                            db.execute('INSERT INTO entities VALUES(?,?,?,?,?,0,?,?)',(outfit_id,analysis['project_id'],'outfit',encoded(outfit),1,stamp,stamp))
                            db.execute('INSERT INTO revisions VALUES(?,?,?,?)',(outfit_id,1,encoded(outfit),stamp))
                    db.execute('INSERT INTO candidate_links VALUES(?,?,?,?)', (ident, decision.key, character_id, decision.action))
                    result.append({'candidate_key': decision.key, 'character_id': character_id, 'decision': decision.action})
            return result

        @router.post('/projects/{project}/storyboard')
        def storyboard(project: str, body: StoryboardRequest):
            analysis = self.item(body.analysis_id, 'analysis', project)
            self.same_revision(analysis, body.expected_revision)
            self.approved(analysis, body.bypass)
            self.dependency_check(analysis, body.bypass)
            style,binding=self.styles.resolve(project,body.style_id)
            self.approved(style, body.bypass)
            with self.store.db() as db:
                decisions = [dict(r) for r in db.execute('SELECT * FROM candidate_links WHERE analysis_id=?', (analysis['id'],))]
            if {d['candidate_key'] for d in decisions} != {c['key'] for c in analysis['data']['bible']['characters']}:
                raise HTTPException(409, '请处理全部人物候选后再规划分镜')
            people = [self.snapshot(self.item(d['character_id'], 'character', project)) for d in decisions if d['character_id']]
            if not people:
                raise HTTPException(409, '至少确认一名人物')
            config = self.settings()
            if not config.model:
                raise HTTPException(422, '请先选择 Ollama 模型')
            scenes=analysis['data']['bible']['scenes']
            if body.scene_keys:
                if set(body.scene_keys)-{s['key'] for s in scenes}:raise HTTPException(422,'选定场景不存在')
                scenes=[s for s in scenes if s['key'] in body.scene_keys]
            chunk_ids={e['chunk_id'] for s in scenes for e in s['evidence']}
            if sum(len(c['text']) for c in analysis['data']['chunks'] if c['id'] in chunk_ids)>10000:
                raise HTTPException(422,'当前页引用原文超过 10000 字，请选择更少场景分开规划')
            return self.enqueue(project, 'storyboard', {'analysis': self.snapshot(analysis), 'style': self.snapshot(style), 'characters': people,
                'outfits': [self.snapshot(o) for o in self.store.list('outfit', project)], 'panels': body.panels, 'config': config.model_dump(), 'bypass': body.bypass,
                'scene_keys':[s['key'] for s in scenes],'reading_direction': self.item(project)['data']['reading_direction'], 'prompt_version': 'page-director-4','style_binding':binding})

        @router.get('/workflows')
        def workflows():
            qwen={'id':'qwen-local','sha256':self.workflow('qwen-local')['sha256'],'capabilities':['character_reference','multiple_reference_slots','single_panel','physical_lettering']}
            minimax={'id':'minimax-local','sha256':self.workflow('minimax-local')['sha256'],'capabilities':['multiple_reference_slots','single_panel','physical_lettering']}
            return {'builtin':qwen,'builtins':[qwen,minimax]}

        @router.post('/projects/{project}/workflows')
        async def import_workflow(project: str, body: WorkflowImport):
            self.item(project, 'project')
            try:
                check_workflow(body.graph, body.mapping)
                await ComfyProvider(self.settings().comfy_url).preflight(body.graph, body.mapping)
            except (ValueError, httpx.HTTPError) as e:
                raise HTTPException(422, str(e)[:1000])
            return self.store.write('workflow', project, body.model_dump())

        @router.post('/panels/{ident}/generate')
        def generate(ident: str, body: GenerateRequest):
            project,data=self.prepare_image(ident,body)
            return self.enqueue(project,'image',data)

        @router.post('/outputs/{ident}/adopt')
        def adopt(ident: str):
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE')
                row = db.execute('SELECT * FROM panel_outputs WHERE id=?', (ident,)).fetchone()
                if not row:
                    raise HTTPException(404)
                if db.execute('SELECT kind FROM entities WHERE id=?',(row['panel_id'],)).fetchone()[0]=='character_design':raise HTTPException(422,'人物设定需在画风区确认，不能作为故事画格采用')
                if not self.acceptance.accepted(dict(row,metadata=json.loads(row['metadata'])),db):raise HTTPException(409,'本版本尚未通过通用画面验收；请逐项核对后再采用')
                owner=db.execute('SELECT project_id FROM entities WHERE id=?',(row['panel_id'],)).fetchone()[0]
                if not self.style_engine.matches(owner,json.loads(row['metadata']),db):raise HTTPException(409,'此版本不符合项目固定画风包')
                if not self.styles.matches(owner,json.loads(row['metadata']).get('inputs',{}).get('style',{}).get('data',{}),db):raise HTTPException(409,'此版本不符合项目固定画风，请切换画风或重新生成本格')
                if self.styles.check_asset(row['asset_id'],self.styles.current(owner,db),db)['status']=='fail':raise HTTPException(409,'黑白画风颜色泄漏检查未通过，请保留为候选并人工修改后再验收')
                spec=json.loads(row['metadata']).get('inputs',{}).get('panel',{}).get('data',{}).get('image_text',[])
                if spec:
                    review=db.execute('SELECT * FROM image_text_reviews WHERE output_id=?',(ident,)).fetchone()
                    metadata=json.loads(row['metadata'])
                    if not review or review['output_sha256']!=metadata['output_sha256'] or json.loads(review['data'])['decision']!='accept':
                        raise HTTPException(409,'此版本包含画内文字，请先逐字核对并通过文字验收')
                db.execute('UPDATE panel_outputs SET adopted=0 WHERE panel_id=?', (row['panel_id'],))
                db.execute('UPDATE panel_outputs SET adopted=1 WHERE id=?', (ident,))
            return {'adopted': ident}

        @router.post('/outputs/{ident}/image-text-review')
        def image_text_review(ident:str,body:ImageTextDecision):
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE')
                output=db.execute('SELECT * FROM panel_outputs WHERE id=?',(ident,)).fetchone()
                if not output:raise HTTPException(404,'画格版本不存在')
                meta=json.loads(output['metadata']);spec=meta.get('inputs',{}).get('panel',{}).get('data',{}).get('image_text',[])
                if not spec:raise HTTPException(422,'此版本没有指定画内文字')
                if body.decision=='accept' and (body.observed!=[s['text'] for s in spec] or not body.preservation_confirmed):
                    raise HTTPException(422,'请按顺序录入实际读到的文字，逐字一致并确认人物和道具保留后才能通过')
                stamp=now();data=body.model_dump()|{'spec':spec,'reviewed_at':stamp,'kind':'human'}
                db.execute('INSERT OR REPLACE INTO image_text_reviews VALUES(?,?,?,?)',(ident,meta['output_sha256'],encoded(data),stamp))
                if body.decision=='reject':db.execute('UPDATE panel_outputs SET adopted=0 WHERE id=?',(ident,))
            return data

        @router.post('/panels/{ident}/move')
        def move_panel(ident: str, direction: int):
            panel=self.item(ident,'panel')
            if direction not in (-1,1):raise HTTPException(422)
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE')
                link=db.execute('SELECT parent_id FROM production_links WHERE entity_id=?',(ident,)).fetchone()
                rows=db.execute("SELECT l.entity_id FROM production_links l JOIN entities e ON e.id=l.entity_id WHERE l.parent_id=? AND e.kind='panel' ORDER BY ordinal,entity_id",(link[0],)).fetchall()
                order=[r[0] for r in rows];index=order.index(ident);target=index+direction
                if 0<=target<len(order):
                    order[index],order[target]=order[target],order[index]
                    for ordinal,pid in enumerate(order):db.execute('UPDATE production_links SET ordinal=? WHERE entity_id=?',(ordinal,pid))
                    page=db.execute('SELECT * FROM entities WHERE id=?',(link[0],)).fetchone()
                    db.execute('UPDATE entities SET revision=revision+1,updated_at=? WHERE id=?',(now(),link[0]))
                    db.execute('INSERT INTO revisions VALUES(?,?,?,?)',(link[0],page['revision']+1,page['data'],now()))
            return {'order':order}

        @router.post('/panels/{ident}/duplicate')
        def duplicate_panel(ident: str, expected_revision: int):
            old=self.item(ident,'panel')
            self.same_revision(old,expected_revision)
            new_id=str(uuid.uuid4());stamp=now();data=dict(old['data'],panel_id=new_id)
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE')
                current=db.execute('SELECT revision FROM entities WHERE id=?',(ident,)).fetchone()[0]
                if current!=expected_revision:raise HTTPException(409,'画格修订已变化')
                link=db.execute('SELECT * FROM production_links WHERE entity_id=?',(ident,)).fetchone()
                if db.execute("SELECT COUNT(*) FROM production_links l JOIN entities e ON e.id=l.entity_id WHERE parent_id=? AND e.kind='panel'",(link['parent_id'],)).fetchone()[0]>=16:
                    raise HTTPException(422,'单页最多 16 格')
                db.execute('INSERT INTO entities VALUES(?,?,?,?,?,0,?,?)',(new_id,old['project_id'],'panel',encoded(data),1,stamp,stamp))
                db.execute('INSERT INTO revisions VALUES(?,?,?,?)',(new_id,1,encoded(data),stamp))
                db.execute('UPDATE production_links SET ordinal=ordinal+1 WHERE parent_id=? AND ordinal>?',(link['parent_id'],link['ordinal']))
                db.execute('INSERT INTO production_links VALUES(?,?,?,?,?)',(new_id,link['parent_id'],link['source_id'],link['source_revision'],link['ordinal']+1))
                self.touch_page(db,link['parent_id'])
            return self.store.get(new_id)

        @router.post('/panels/{ident}/visibility')
        def panel_visibility(ident: str, archived: bool, expected_revision: int):
            old=self.item(ident)
            if old['kind'] not in ('panel','archived_panel'):raise HTTPException(422)
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE')
                current=db.execute('SELECT revision FROM entities WHERE id=?',(ident,)).fetchone()[0]
                if current!=expected_revision:raise HTTPException(409,'画格修订已变化')
                if not archived:
                    parent_id=db.execute('SELECT parent_id FROM production_links WHERE entity_id=?',(ident,)).fetchone()[0]
                    if old['kind']=='archived_panel' and db.execute("SELECT COUNT(*) FROM production_links l JOIN entities e ON e.id=l.entity_id WHERE parent_id=? AND e.kind='panel'",(parent_id,)).fetchone()[0]>=16:
                        raise HTTPException(422,'单页已满 16 格，请先移除其他画格')
                db.execute('UPDATE entities SET kind=?,revision=revision+1,updated_at=? WHERE id=?',('archived_panel' if archived else 'panel',now(),ident))
                db.execute('INSERT INTO revisions VALUES(?,?,?,?)',(ident,current+1,encoded(old['data']),now()))
                parent=db.execute('SELECT parent_id FROM production_links WHERE entity_id=?',(ident,)).fetchone()[0]
                self.touch_page(db,parent)
            return self.store.get(ident)

        self.actions={'analyze':analyze,'storyboard':storyboard}

    @staticmethod
    def touch_page(db,ident):
        row=db.execute('SELECT * FROM entities WHERE id=?',(ident,)).fetchone()
        db.execute('UPDATE entities SET revision=revision+1,updated_at=? WHERE id=?',(now(),ident))
        db.execute('INSERT INTO revisions VALUES(?,?,?,?)',(ident,row['revision']+1,row['data'],now()))

    def analysis_for_panel(self, panel):
        with self.store.db() as db:
            link = db.execute('SELECT source_id FROM production_links WHERE entity_id=?', (panel['id'],)).fetchone()
        return self.item(link[0], 'analysis', panel['project_id'])

    async def reconcile(self, ident):
        with self.store.db() as db:
            row=db.execute('SELECT * FROM jobs WHERE id=?',(ident,)).fetchone()
        if not row or row['kind']!='image' or row['status']!='reconcile_required':
            raise HTTPException(409,'只有提交回执不确定的图像任务可以核对')
        url=json.loads(row['input'])['config']['comfy_url']
        matches=[]
        async with httpx.AsyncClient(timeout=20,trust_env=False) as client:
            history=(await client.get(url+'/history',params={'max_items':100})).json()
            for prompt_id,entry in history.items():
                prompt=entry.get('prompt',[])
                if len(prompt)>3 and prompt[3].get('extra_pnginfo',{}).get('comic_job_id')==ident:matches.append(prompt_id)
            queue=(await client.get(url+'/queue')).json()
            for entry in queue.get('queue_running',[])+queue.get('queue_pending',[]):
                if len(entry)>3 and entry[3].get('extra_pnginfo',{}).get('comic_job_id')==ident:matches.append(entry[1])
        matches=list(set(matches))
        if len(matches)!=1:raise HTTPException(409,'未找到唯一原任务，保持待核对；不会重新提交')
        checkpoint=json.loads(row['checkpoint']);checkpoint['stage']='submitted'
        self.update_job(ident,external_id=matches[0],checkpoint=encoded(checkpoint),status='queued')
        return {'status':'queued','prompt_id':matches[0]}

    def validate_panel(self, panel, project, chunks):
        validate_evidence(PagePlan(schema_version='2', title='', panels=[panel]), chunks)
        for ident in panel.characters:
            self.item(ident, 'character', project)
        for ident in panel.outfit_ids:
            outfit = self.item(ident, 'outfit', project)
            if outfit['data']['character_id'] not in panel.characters:
                raise ValueError('服装所属人物不在画格中')
        if any(d.speaker_id not in panel.characters for d in panel.dialogue if d.kind != 'narration'):
            raise ValueError('对白说话人不在画格中')
        if len({s.character_id for s in panel.visible_subjects})!=len(panel.visible_subjects):raise ValueError('可见人物重复')
        for subject in panel.visible_subjects:
            self.item(subject.character_id,'character',project)
            if subject.visibility!='offscreen' and subject.character_id not in panel.characters:raise ValueError('可见人物必须在画格人物名单中')
            if subject.outfit_id and (subject.outfit_id not in panel.outfit_ids or self.item(subject.outfit_id,'outfit',project)['data']['character_id']!=subject.character_id):raise ValueError('可见人物的服装归属冲突')

    async def run(self, row):
        self.update_job(row['id'], status='running', error=None)
        data = json.loads(row['input'])
        checkpoint = json.loads(row['checkpoint'])
        try:
            if row['kind'] in ('analysis','storyboard','visual_review','style_extract'):
                async with httpx.AsyncClient(timeout=10,trust_env=False) as client:
                    try:
                        response=await client.get(data['config']['comfy_url']+'/queue')
                        response.raise_for_status()
                    except httpx.HTTPError:
                        response=None  # Text analysis remains usable when ComfyUI is offline.
                    if response is not None and (response.json().get('queue_running') or response.json().get('queue_pending')):
                        raise ValueError('ComfyUI 正在执行其他任务，请等待 GPU 空闲后重试文本任务')
            handlers = {'analysis': self.analyze, 'storyboard': self.storyboard, 'image': self.image}
            if row['kind']=='visual_review':handlers['visual_review']=self.review.review_job
            if row['kind']=='style_extract':handlers['style_extract']=self.review.style_job
            if row['kind']=='export':
                from .exporter import export_job
                handlers['export']=lambda row,data,checkpoint:export_job(self.layout,row,data,checkpoint)
            result = await handlers[row['kind']](row, data, checkpoint)
            self.update_job(row['id'], status='succeeded', error=None, result=encoded(result), progress=encoded({'stage':'completed'}))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if hasattr(self,'scheduler'):
                self.scheduler.failed(row,exc,checkpoint)
                return
            status = 'reconcile_required' if row['kind'] == 'image' and checkpoint.get('stage') == 'submitting' else 'failed'
            self.update_job(row['id'], status=status, error=f'{type(exc).__name__}: {str(exc)[:1200]}')

        finally:
            if hasattr(self,'scheduler'):self.scheduler.finished(row['id'])

    async def analyze(self, row, data, checkpoint):
        text = data['source']['data']['text']
        chunks = chunks_for(text)
        parts = checkpoint.get('parts', [])
        timings = checkpoint.get('timings', [])
        for chunk in chunks[len(parts):]:
            prompt = '解析当前原文块，输出 Story Bible。description 只写身份和背景，服装写 clothing，配饰写 accessories，年龄写 age_appearance，脸部和发型分别写入对应字段。未说明的外观字段必须为空并列入 unknowns，不从常识编造。人格判断属于推测，请用“推测”标记。人物 key 与场景 key 在本块唯一。外观没写就 appearance 留空并加入 unknowns；勿编造服装。每名人物、每个场景至少提供一个逐字引用，chunk_id 必须为 '+chunk['id']+'。尽量保留事件因果与对白语气。\n原文块：\n'+chunk['text']
            part, timing = await structured(data['config']['ollama_url'], data['config']['model'], prompt, Bible, lambda p: validate_evidence(p, [chunk]))
            parts.append(part);timings.append(timing)
            checkpoint.update(parts=parts, timings=timings)
            self.update_job(row['id'], checkpoint=encoded(checkpoint), progress=encoded({'stage':'story_chunks','completed':len(parts),'total':len(chunks)}))
        bible = merge_bibles(parts)
        ident = str(uuid.uuid5(uuid.NAMESPACE_URL, row['id'] + '/analysis'))
        if not self.store.get(ident):
            # Store.write normally allocates IDs. Deterministic result insertion makes retries idempotent.
            self.insert_result(ident, row['project_id'], 'analysis', {'bible':bible,'chunks':chunks,'source':data['source'],'coverage':{'characters':len(text),'covered':sum(c['end']-c['start'] for c in chunks),'complete':True},'timings':timings})
        self.link(ident, data['source']['id'], data['source']['id'], data['source']['revision'])
        return {'analysis_id':ident, 'chunks':len(chunks)}

    def insert_result(self, ident, project, kind, data):
        with self.store.db() as db:
            stamp=now()
            db.execute('INSERT OR IGNORE INTO entities VALUES(?,?,?,?,?,0,?,?)', (ident,project,kind,encoded(data),1,stamp,stamp))
            db.execute('INSERT OR IGNORE INTO revisions VALUES(?,?,?,?)', (ident,1,encoded(data),stamp))

    async def storyboard(self, row, data, checkpoint):
        if not self.styles.matches(row['project_id'],data['style']['data']):raise ValueError('项目画风已切换，请按当前固定画风重新规划分镜')
        analysis = data['analysis']['data']
        page_id=str(uuid.uuid5(uuid.NAMESPACE_URL,row['id']+'/page'))
        scene_map={s['key']:str(uuid.uuid5(uuid.NAMESPACE_URL,data['analysis']['id']+'/'+str(data['analysis']['revision'])+'/'+s['key'])) for s in analysis['bible']['scenes']}
        if not checkpoint.get('plan'):
            chosen=[s for s in analysis['bible']['scenes'] if not data.get('scene_keys') or s['key'] in data['scene_keys']]
            chunk_ids={e['chunk_id'] for s in chosen for e in s['evidence']}
            source_chunks=[c for c in analysis['chunks'] if c['id'] in chunk_ids]
            payload={'bible':dict(analysis['bible'],scenes=chosen),'characters':data['characters'],'outfits':data['outfits'],'style':data['style'],'scene_ids':{k:v for k,v in scene_map.items() if k in {s['key'] for s in chosen}},'source_chunks':source_chunks}
            prompt='你是漫画分镜导演。生成一页 '+str(data['panels'])+' 格。page_id 必须为 '+page_id+'。panel_id 使用 p1/p2 等临时编号。scene_id 从 scene_ids 取值。characters/outfit_ids 必须使用提供的正式 UUID，不使用姓名或候选 key。未选服装则空数组。reference_assets 先用空数组。每格有叙事目的和原文引用；source_evidence.quote 必须逐字摘自 source_chunks 的 text，不能引用人物性格概括或分镜描述；chunk_id 使用对应原文块 id。避免连续三格同景别。continuity 写人物左右站位、视线、运动轴线与道具状态。对白每条<=40字并遵循人物语气。visual_requirements 用英文列出原文明示的关键道具数量、开合/折叠状态、禁止文字、人物可见性与回忆场景要求；不编造原文未给的事实。image_aspect 使用 portrait/square/landscape，独立于镜头景别。图像提示词使用清晰英文；对白只放 dialogue，禁止模型生成气泡。仅当故事明确需要书名、招牌等物理表面短文字时，写入 image_text（text 精确内容，placement 位置及方向，typography 字形与相对大小），否则空数组，不编造书名或招牌。原文已明确给出书名或招牌且当前格能读到该表面时，image_text 必须列出，不能遗漏或仅放进 image_prompt。阅读方向 '+data['reading_direction']+'。\n资料：'+encoded(payload)
            def validate(plan):
                if len(plan.panels)!=data['panels']:
                    raise ValueError('画格数量不符')
                if len({p.panel_id for p in plan.panels}) != len(plan.panels):
                    raise ValueError('画格临时编号重复')
                for panel in plan.panels:
                    if panel.page_id!=page_id or panel.scene_id not in scene_map.values():
                        raise ValueError('页面或场景 ID 无效')
                    self.validate_panel(panel,row['project_id'],analysis['chunks'])
            plan,timing=await structured(data['config']['ollama_url'],data['config']['model'],prompt,PagePlan,validate,output_tokens=max(6000,data['panels']*1000))
            checkpoint.update(plan=plan,timing=timing)
            self.update_job(row['id'],checkpoint=encoded(checkpoint))
        plan=checkpoint['plan']
        if not self.styles.matches(row['project_id'],data['style']['data']):raise ValueError('分镜完成期间画风已切换，旧方案保留在任务记录中，请重新规划')
        for index,chapter in enumerate(analysis['bible']['chapters']):
            ident=str(uuid.uuid5(uuid.NAMESPACE_URL,data['analysis']['id']+'/'+str(data['analysis']['revision'])+'/chapter/'+str(index)))
            self.insert_result(ident,row['project_id'],'chapter',chapter)
            self.link(ident,data['analysis']['id'],data['analysis']['id'],data['analysis']['revision'],index)
            for key in chapter['scene_keys']:
                scene=next(s for s in analysis['bible']['scenes'] if s['key']==key)
                self.insert_result(scene_map[key],row['project_id'],'scene',scene)
                self.link(scene_map[key],ident,data['analysis']['id'],data['analysis']['revision'])
        self.insert_result(page_id,row['project_id'],'page',{'title':plan['title'],'analysis_id':data['analysis']['id'],'style':data['style'],'reading_direction':data['reading_direction'],'timing':checkpoint['timing']})
        self.link(page_id,data['analysis']['id'],data['analysis']['id'],data['analysis']['revision'])
        ids=[]
        for index, panel in enumerate(plan['panels']):
            ident=str(uuid.uuid5(uuid.NAMESPACE_URL,row['id']+'/panel/'+str(index)))
            panel=dict(panel,panel_id=ident)
            self.insert_result(ident,row['project_id'],'panel',panel)
            self.link(ident,page_id,data['analysis']['id'],data['analysis']['revision'],index)
            ids.append(ident)
        return {'page_id':page_id,'panel_ids':ids,'warnings':self.rhythm_warnings(plan['panels'])}

    @staticmethod
    def rhythm_warnings(panels):
        return ['连续三格同景别，请人工检查视觉节奏'] if any(len({p['camera_shot'] for p in panels[i:i+3]})==1 for i in range(len(panels)-2)) else []

    async def image(self, row, data, checkpoint):
        provider=ComfyProvider(data['config']['comfy_url'])
        workflow=data['workflow']
        if not row['external_id'] and checkpoint.get('stage')=='submitting':
            raise ValueError('提交回执不确定，必须先核对 ComfyUI 队列与历史，禁止盲目重试')
        prompt_id=row['external_id']
        if not prompt_id and data.get('style_engine'):
            frozen=data['style_engine'];current=self.style_engine.binding(row['project_id'])
            if current['package_id']!=frozen['package_id'] or current['revision']!=frozen['binding_revision']:raise ValueError('画风包已切换，请显式重新提交')
            self.style_engine.freeze(row['project_id'],frozen['snapshot']['manifest']['workflow_id'])
        if not prompt_id and not self.styles.matches(row['project_id'],data['style']['data']):raise ValueError('项目画风已切换，旧任务不会提交，请按当前画风重新生成')
        current_binding=self.styles.current(row['project_id'])
        if not prompt_id and data.get('performance_id'):
            current_refs=self.designs.references(row['project_id'],data['panel']['data'],data['style_binding'])
            if [a['id'] for a in current_refs]!=[a['id'] for a in data['references']]:raise ValueError('人物设定已更新，请重新提交人物练习')
        if not prompt_id and current_binding and (data.get('style_binding') or {}).get('reference_policy',{})!=current_binding.get('reference_policy',{}):raise ValueError('画风参考处理规则已切换，请按当前规范重新生成')
        if not prompt_id and structural(data.get('style_binding')) and not data.get('design_request') and not data.get('edit_output_id'):
            current_refs=self.designs.references(row['project_id'],data['panel']['data'],data['style_binding'])
            if [a['id'] for a in current_refs]!=[a['id'] for a in data['references'] if a.get('design_output_id')]:raise ValueError('人物画风设定已更新，请重新提交当前画格；旧任务不会自动替换参考')
        client_id=checkpoint.get('client_id',str(uuid.uuid4()))
        if not prompt_id:
            await provider.preflight(workflow['graph'],workflow['mapping'])
            uploaded=[];processing=[]
            redesign=(structural(data.get('style_binding')) or bool(data.get('style_engine'))) and not data.get('edit_output_id')
            if redesign:
                raw,size=design_canvas(data.get('generation_contract',{}).get('image_aspect','portrait'));sha=hashlib.sha256(raw).hexdigest()
                directory=self.store.root/'reference-cache';directory.mkdir(exist_ok=True);blank=directory/(sha+'-design-canvas.png');blank.write_bytes(raw)
                uploaded.append(await provider.upload(blank));processing.append({'purpose':'output_canvas','uploaded_sha256':sha,'size':size,'transform':'blank_semantic_canvas'})
            for asset in data['references']:
                path=self.store.root/'assets'/asset['filename']
                if hashlib.sha256(path.read_bytes()).hexdigest()!=asset['sha256']:
                    raise ValueError('参考资产内容哈希变化')
                transform='none'
                if (data.get('style_binding') or {}).get('reference_policy',{}).get('identity_grayscale') and asset['kind'] in ('character','outfit'):
                    directory=self.store.root/'reference-cache';directory.mkdir(exist_ok=True)
                    derived=directory/(asset['sha256']+'-identity-gray.png')
                    with Image.open(path) as source:ImageOps.grayscale(source).convert('RGB').save(derived,format='PNG')
                    path=derived;transform='identity_grayscale'
                encoder_class=workflow['graph'][workflow['mapping']['encoder']]['class_type']
                if data.get('generation_contract') and not uploaded and encoder_class=='TextEncodeQwenImage21':
                    dimensions={'portrait':(672,896),'square':(768,768),'landscape':(896,672)}
                    target=dimensions[data.get('generation_contract',{}).get('image_aspect','portrait')]
                    with Image.open(path) as source:
                        if abs(source.width/source.height-target[0]/target[1])>.01:
                            canvas=Image.new('RGB',target,'white');pic=ImageOps.contain(source.convert('RGB'),target)
                            canvas.paste(pic,((target[0]-pic.width)//2,(target[1]-pic.height)//2))
                            directory=self.store.root/'reference-cache';directory.mkdir(exist_ok=True)
                            padded=directory/(asset['sha256']+'-'+transform+'-'+str(target[0])+'x'+str(target[1])+'.png');canvas.save(padded,format='PNG');path=padded;transform+=' + canvas_pad'
                processing.append({'source_asset_id':asset['id'],'source_sha256':asset['sha256'],'uploaded_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'transform':transform})
                uploaded.append(await provider.upload(path))
            binding=data.get('condition_prompt') or '\n'.join(f'<image_{i+1}> is a {a["kind"]} reference for entity {a["entity_id"]}.' for i,a in enumerate(data['references']))
            if redesign:binding=shift_references(binding)
            directions={k:data['panel']['data'][k] for k in ['camera_shot','camera_angle','composition','character_pose','facial_expression','action','background','lighting','continuity','location','time']}
            base,negative,render_style,text_rules=lettering(data['panel']['data'],data['style']['data'])
            identity=encoded(data['characters']+data['outfits'])
            if (data.get('style_binding') or {}).get('constraints',{}).get('monochrome'):
                base=monochrome_description(base);directions={k:monochrome_description(v) if isinstance(v,str) else v for k,v in directions.items()};identity=monochrome_description(identity)
                render_style=dict(render_style,color_palette='Strictly achromatic black ink, white paper and neutral gray tones only. No selective color, sepia, colored light or tinted clothing.')
            prompt=rendering_contract(render_style)+'\n'+text_rules+'\nUse the reference identity consistently. '+binding+'\nIdentity reference images supply identity only. Do not copy their rendering style or put the identity portrait inside props.\nBase visual description: '+base+'\nCurrent panel directions (these take precedence over the base description): '+encoded(directions)+'\nIdentity and clothing: '+identity+'\nStyle: '+encoded(render_style)+'\nOne comic panel. Dialogue and speech bubbles are added separately.'
            prompt+='\nRendering priority: the selected Style color palette and rendering medium apply to the ENTIRE image, including every character and outfit, and override inherited colors/media in reference images and the base description. Clothing color names describe the original design: translate them to tonal values when the selected style requires monochrome. Preserve face, hairstyle, body shape, clothing shape and ownership; style changes must not introduce a different person.'
            if redesign:
                prompt=rendering_contract(render_style)+'\nGESTURE AND COMPOSITION: '+render_style.get('composition','')+'\nDraw FROM SCRATCH on blank output canvas <image_1>. '+binding+'\n'+text_rules+'\nIdentity and clothing Bible: '+identity+'\nCurrent task: '+base+'\nCurrent directions: '+encoded(directions)
                if data.get('design_request'):
                    prompt+=('\nONE character performance study only. Follow the requested emotion, pose or camera view; preserve the reference identity and drawing grammar. No repeated figures, labels or text.' if data.get('performance_id') else '\nReconstruct facial abstraction, head/body proportions and gesture using the selected style. Preserve semantic age, identity anchors and clothing from the Bible; no generic reference anatomy. This is a THREE-study character design board, not a story event. No labels or text.')
                    prompt+='\nFINAL SHAPE AUTHORITY (Bible physical descriptions are identity anchors, not a demand for realistic anatomy): '+render_style.get('character_rendering','')+'\nFINAL INK GRAMMAR: '+render_style.get('linework','')+'\nFINAL GESTURE GRAMMAR: '+render_style.get('composition','')
                    if data.get('design_note'):prompt+='\nManual correction, while preserving identity and chosen style: '+encoded(data['design_note'])
                    if data.get('performance_id'):
                        prompt+='\nFINAL PERFORMANCE OVERRIDE: '+data['performance_source']['preset']['prompt']+' This requested expression, action and camera framing OVERRIDE the reference pose and the style default gesture. The reference is identity only. Do not copy its neutral face, standing pose, hand in pocket or camera angle. Make the requested change unmistakably visible. Render ONLY the requested framing; for a portrait do not show a full body.'
                else:
                    prompt+='\nUse the supplied identity references. Preserve identity while drawing the NEW action, expression and camera shot requested in Current directions. Clothing follows the current panel outfit records. Exactly ONE story panel, no extra studies, no labels or speech bubbles. Current scene and shot size OVERRIDE all reference poses, framing and backgrounds. A close-up must exclude the legs and full body. Never keep a hand in the reference pocket when the requested action uses it. Drawing grammar follows the fixed style and model package.'
            if data.get('edit_output_id'):
                # A text correction must not re-direct an already accepted scene.
                # Full story/style snapshots remain in metadata, not conflicting edit instructions.
                prompt='Edit <image_1>. '+text_rules+'\n'+binding+'\nThe existing panel is the visual authority. Keep its medium, colors, identity, pose, composition and objects. Replace only the specified printed lettering. No new scene, no dialogue, no bubbles.'
            if (data.get('style_binding') or {}).get('constraints',{}).get('monochrome'):
                prompt+='\nFINAL OUTPUT: strictly BLACK AND WHITE manga. Every pixel achromatic. Translate all clothing, accessories and light to neutral gray tonal values. No colored accents anywhere.'
                negative+=', selective color, colored coat, red strap, colored lighting, sepia, tinted gray'
            if data.get('generation_contract') and not data.get('design_request'):prompt+='\n'+contract_prompt(data['generation_contract'])
            if data.get('style_engine'):
                manifest=data['style_engine']['snapshot']['manifest']
                prompt+='\nFIXED STYLE PACKAGE: '+manifest['positive']+'\nStyle LoRA triggers: '+', '.join(x['trigger'] for x in manifest['loras'])
                negative+=', '+manifest['negative']
            graph=provider.compile(workflow['graph'],workflow['mapping'],uploaded,prompt,negative,data['seed'],'local_comic_studio/'+row['id'],aspect=(data.get('generation_contract') or {}).get('image_aspect'))
            checkpoint.update(stage='submitting',client_id=client_id,graph=graph,compiled_prompt=prompt,lettering_policy=POLICY_VERSION,compiled_negative=negative,submitted_at=now(),reference_processing=processing)
            self.update_job(row['id'],checkpoint=encoded(checkpoint))
            async with httpx.AsyncClient(timeout=45,trust_env=False) as client:
                response=await client.post(provider.url+'/prompt',json={'prompt':graph,'client_id':client_id,'extra_data':{'extra_pnginfo':{'comic_job_id':row['id']}}})
                if response.status_code==400:
                    checkpoint['stage']='rejected'
                    self.update_job(row['id'],checkpoint=encoded(checkpoint))
                response.raise_for_status()
                prompt_id=response.json()['prompt_id']
            checkpoint['stage']='submitted'
            self.update_job(row['id'],external_id=prompt_id,checkpoint=encoded(checkpoint))
        watcher=asyncio.create_task(provider.watch(client_id,prompt_id,lambda event:self.update_job(row['id'],progress=encoded(event))))
        try:
            start=time.monotonic()
            while time.monotonic()-start<1200:
                history=await provider.history(prompt_id)
                if history:
                    status=history.get('status',{})
                    if status.get('status_str')=='error':
                        raise ValueError('ComfyUI 执行失败：'+encoded(status.get('messages',[]))[-1200:])
                    if status.get('completed'):
                        break
                await asyncio.sleep(2)
            else:
                raise TimeoutError('等待 ComfyUI 超时；保留 prompt_id，重试只对账，不重新提交')
        finally:
            watcher.cancel()
            try:await watcher
            except asyncio.CancelledError:pass
        output=history.get('outputs',{}).get(workflow['mapping']['save'],{}).get('images',[])
        if not output:
            raise ValueError('任务完成但指定 SaveImage 节点没有图像')
        raw=await provider.download(output[0])
        with Image.open(io.BytesIO(raw)) as im:
            if im.width*im.height>40_000_000:raise ValueError('图片尺寸过大')
            im.verify()
        asset_id=str(uuid.uuid5(uuid.NAMESPACE_URL,row['id']+'/image'))
        filename=asset_id+'.png'
        directory=self.store.root/'assets';directory.mkdir(exist_ok=True)
        tmp=directory/(filename+'.tmp');tmp.write_bytes(raw);tmp.replace(directory/filename)
        with Image.open(io.BytesIO(raw)) as im:width,height=im.size
        palette=palette_check(raw,self.styles.current(row['project_id']))
        metadata={'inputs':data,'compiled':checkpoint,'prompt_id':prompt_id,'output':output[0],'output_sha256':hashlib.sha256(raw).hexdigest(),'palette_check':palette,'timing':history.get('status',{}),'model_file_hashes':'unknown; model filenames and exact workflow graph recorded'}
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            current=db.execute('SELECT status FROM jobs WHERE id=?',(row['id'],)).fetchone()
            if current[0]=='cancelled':raise asyncio.CancelledError()
            db.execute('INSERT OR IGNORE INTO assets VALUES(?,?,?,?,?,?,?,?,?)',(asset_id,data['panel']['id'],'generated',filename,hashlib.sha256(raw).hexdigest(),width,height,now(),data['panel']['revision']))
            current_panel=db.execute('SELECT revision,kind FROM entities WHERE id=?',(data['panel']['id'],)).fetchone()
            style_matches=self.styles.matches(row['project_id'],data['style']['data'],db)
            adopted=0 if data.get('generation_contract',{}).get('manual_acceptance_required') or palette['status']=='fail' or not style_matches or data['panel']['data'].get('image_text') or data.get('manual_adoption') or db.execute('SELECT 1 FROM panel_outputs WHERE panel_id=? AND adopted=1',(data['panel']['id'],)).fetchone() or current_panel['revision']!=data['panel']['revision'] or current_panel['kind']!='panel' else 1
            db.execute('INSERT OR IGNORE INTO panel_outputs VALUES(?,?,?,?,?,?,?,?)',(asset_id,data['panel']['id'],data['panel']['revision'],row['id'],asset_id,adopted,encoded(metadata),now()))
        result={'output_id':asset_id,'asset_id':asset_id,'panel_id':data['panel']['id'],'prompt_id':prompt_id}
        if data.get('repair_of'):
            from .review_schemas import ReviewRequest
            try:result['followup_review_job_id']=self.review.enqueue_review(asset_id,ReviewRequest(),followup=True)['id']
            except HTTPException as exc:result['followup_review_stopped']=str(exc.detail)
        return result
