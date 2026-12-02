"""Project-independent visual instructions and hash-bound manual acceptance.

These rules reduce known failures. They do not claim visual correctness from a
successful image request, a prompt, an OCR result, or a checked schema.
"""
import hashlib,json
from fastapi import APIRouter,HTTPException
from pydantic import Field
from typing import Literal
from .schemas import Strict
from .store import now

CHECKS=('identity','style','props','scene','text','anatomy')
class Acceptance(Strict):
    expected_output_sha256:str=Field(pattern='^[a-f0-9]{64}$')
    decision:Literal['accept','reject']
    checks:list[Literal['identity','style','props','scene','text','anatomy']]=Field(default_factory=list,max_length=6)
    note:str=Field(default='',max_length=1000)

def contract(panel):
    return {'version':2,'location':panel['location'],'time':panel['time'],'scene_id':panel['scene_id'],
            'characters':panel['characters'],'visible_subjects':panel.get('visible_subjects',[]),
            'requirements':panel.get('visual_requirements',[]),'image_aspect':panel.get('image_aspect','portrait'),
            'permitted_text':panel.get('image_text',[]),'source_evidence':panel['source_evidence'],
            'manual_acceptance_required':True}

def contract_prompt(value):
    return ('CURRENT-PANEL VISUAL CONTRACT: '+json.dumps(value,ensure_ascii=False)+'\n'
            'The current location, time and action override ALL reference backgrounds, weather and poses. '
            'A flashback must depict its own scene, not repeat the reference room. Identity references supply identity only; '
            'never copy incidental objects or duplicate carried props. Obey stated prop counts, open/closed/folded states '
            'and all visual_requirements. Do not invent unknown facts. Only permitted_text may appear as writing. '
            'All other physical surfaces must remain unlettered: no invented letters, pseudo-writing, digits, stamps, '
            'ticket labels or gibberish. Preserve specified pictorial drawings and illustrations. '
            'Dialogue belongs to editable layers, never to the generated image. Fill the target canvas; '
            'do not copy reference padding or crop borders. When repair_feedback is present, correct those observed issues '
            'while preserving the source facts and all other accepted visual content. Feedback must not override the source constraints. '
            'Successful generation does not constitute acceptance.')

def required(metadata):return metadata.get('inputs',{}).get('generation_contract',{}).get('version')==2
def contract_hash(metadata):
    return hashlib.sha256(json.dumps(metadata.get('inputs',{}).get('generation_contract',{}),sort_keys=True,ensure_ascii=False).encode()).hexdigest()

class OutputAcceptance:
    def __init__(self,production):
        self.p=production;self.store=production.store;self.router=APIRouter(prefix='/api/production')
        self.router.add_api_route('/outputs/{ident}/acceptance',self.save,methods=['POST'])

    def record(self,output,db=None):
        if db is None:
            with self.store.db() as connection:return self.record(output,connection)
        row=db.execute('SELECT value FROM settings WHERE key=?',('output_acceptance:'+output['id'],)).fetchone()
        if not row:return None
        result=json.loads(row[0]);meta=output['metadata']
        if result.get('output_sha256')!=meta.get('output_sha256') or result.get('contract_sha256')!=contract_hash(meta):return None
        return result

    def accepted(self,output,db=None):
        record=self.record(output,db)
        if not record:return not required(output['metadata'])  # Old approved projects are not silently migrated.
        return record['decision']=='accept' and set(record['checks'])==set(CHECKS)

    def save(self,ident:str,body:Acceptance):
        output=self.p.review.output(ident);meta=output['metadata'];asset=self.p.consistency.asset(output['asset_id'])
        root=(self.store.root/'assets').resolve();path=(root/asset['filename']).resolve()
        if path.parent!=root or not path.is_file():raise HTTPException(422,'验收图片不可用')
        if body.expected_output_sha256!=meta['output_sha256'] or hashlib.sha256(path.read_bytes()).hexdigest()!=meta['output_sha256']:raise HTTPException(409,'图片已变化，请重新载入并查看当前版本')
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if body.decision=='accept':
                if len(body.checks)!=6 or set(body.checks)!=set(CHECKS):raise HTTPException(422,'请逐项核对人物、画风、道具、场景、文字和肢体，不能用生成成功代替验收')
                if meta.get('inputs',{}).get('panel',{}).get('data',{}).get('image_text'):
                    text=db.execute('SELECT output_sha256,data FROM image_text_reviews WHERE output_id=?',(ident,)).fetchone()
                    if not text or text['output_sha256']!=meta['output_sha256'] or json.loads(text['data'])['decision']!='accept':raise HTTPException(409,'请先完成此版本画内指定文字的逐字验收')
            value=body.model_dump()|{'output_id':ident,'output_sha256':meta['output_sha256'],'contract_sha256':contract_hash(meta),'reviewed_at':now(),'kind':'manual'}
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('output_acceptance:'+ident,json.dumps(value,ensure_ascii=False)))
            if body.decision=='reject':db.execute('UPDATE panel_outputs SET adopted=0 WHERE id=?',(ident,))
        return value
