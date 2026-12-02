"""Read-only telemetry. No global ComfyUI free/interrupt or environment changes."""
import asyncio,csv,io,subprocess,time
import httpx


class Resources:
    def __init__(self,settings):self.settings=settings;self.cache=None;self.at=0;self.lock=asyncio.Lock()

    @staticmethod
    def driver():
        args=['nvidia-smi','--query-gpu=index,uuid,memory.total,memory.used,memory.free','--format=csv,noheader,nounits']
        try:
            p=subprocess.run(args,capture_output=True,text=True,timeout=5,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if p.returncode:raise ValueError(p.stderr[:200])
            return [{'index':int(r[0]),'uuid':r[1].strip(),'total_mib':int(r[2]),'used_mib':int(r[3]),'free_mib':int(r[4])} for r in csv.reader(io.StringIO(p.stdout)) if r]
        except (ValueError,OSError,subprocess.TimeoutExpired) as exc:return {'error':str(exc)[:300]}

    async def snapshot(self,force=False):
        async with self.lock:
            if not force and self.cache and time.monotonic()-self.at<3:return self.cache
            settings=self.settings();result={'sampled_at':time.time(),'gpus':await asyncio.to_thread(self.driver),'comfy_online':False,'ollama_online':False,'queue_running':[],'queue_pending':[],'loaded_models':[]}
            async with httpx.AsyncClient(timeout=3,trust_env=False) as c:
                async def read(name,url):
                    try:
                        r=await c.get(url);r.raise_for_status();return name,r.json()
                    except (httpx.HTTPError,ValueError):return name,None
                replies=await asyncio.gather(read('comfy',settings.comfy_url+'/queue'),read('ollama',settings.ollama_url+'/api/ps'))
            for name,data in replies:
                if data is not None:
                    result[name+'_online']=True
                    if name=='comfy':result.update(queue_running=data.get('queue_running',[]),queue_pending=data.get('queue_pending',[]))
                    else:result['loaded_models']=[{'name':m.get('name'),'size_vram':m.get('size_vram'),'expires_at':m.get('expires_at')} for m in data.get('models',[])]
            self.cache=result;self.at=time.monotonic();return result

    @staticmethod
    def reason(row,policy,state):
        # Resuming a known external prompt watches/downloads it; never reload a model.
        if row['kind']=='image' and row.get('external_id'):return None
        if not isinstance(state['gpus'],list):return '无法读取 NVIDIA 显存遥测，等待确认'
        gpu=next((g for g in state['gpus'] if g['index']==policy.gpu_index),None)
        if not gpu:return '所选 GPU 不存在'
        if gpu['free_mib']<policy.min_free_mib:return f'空闲显存 {gpu["free_mib"]} MiB，低于启动门槛 {policy.min_free_mib} MiB'
        if state['queue_running'] or state['queue_pending']:return 'ComfyUI 共享队列有任务，等待空闲'
        if row['kind']=='image' and not state['comfy_online']:return '本地 ComfyUI 离线'
        if row['kind']!='image' and not state['ollama_online']:return '本地 Ollama 离线'
        return None
