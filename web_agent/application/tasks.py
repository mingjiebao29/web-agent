"""Account-scoped background tasks, checkpoints and resumable answer generation."""
import json,os,queue,re,threading,time
from uuid import uuid4
from ..domain import ConflictError,UserError,timestamp,GenerationOptions
from .cancellation import CancellationToken,TaskCancelled,current_token
class TaskManager:
    def __init__(self,root,chat):
        self.root=root;root.mkdir(parents=True,exist_ok=True);self.chat=chat
        self.lock=threading.RLock();self.active={};self.lease=None
    def path(self,sid):return self.root/(sid+'.json')
    def persist(self,data):
        target=self.path(data['session_id']);temp=self.root/(uuid4().hex+'.tmp')
        temp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8');os.replace(temp,target)
    def get(self,sid,private=False):
        self.chat.sessions.get(sid)
        with self.lock:
            job=self.active.get(sid)
            if job:data=dict(job['data'])
            else:
                try:data=json.loads(self.path(sid).read_text(encoding='utf-8'))
                except FileNotFoundError:return None
                if data['state'] in ('running','stopping'):
                    data.update(state='failed',error='taskInterrupted',ended_at=timestamp());self.persist(data)
        if not private:data.pop('request',None)
        return data
    def stop(self,sid,identity):
        self.chat.sessions.get(sid)
        with self.lock:
            job=self.active.get(sid)
            if not job:return self.get(sid)
            if job['data']['id']!=identity:raise ConflictError('taskChanged')
            job['data']['state']='stopping';self.persist(job['data']);token=job['token']
        token.cancel()
        return self.get(sid)
    def cancel_all(self):
        with self.lock:
            jobs=list(self.active.values())
            for job in jobs:job['data']['state']='stopping';self.persist(job['data'])
        for job in jobs:job['token'].cancel()
    def run(self,sid,body,endpoint,emit):
        self.chat.sessions.get(sid)
        identity=body.get('request_id') or uuid4().hex
        if not isinstance(identity,str) or not re.fullmatch('[a-f0-9]{32}',identity):raise UserError('invalidRequest')
        previous=self.get(sid,True)
        if endpoint=='recover':
            if not previous or previous['id']!=body.get('task_id') or previous['state'] not in ('stopped','failed'):raise ConflictError('taskChanged')
            if body.get('mode') not in ('continue','retry'):raise UserError('invalidRequest')
            request=dict(previous['request']);request['continuation']=previous['partial'] if body['mode']=='continue' else ''
        else:
            request={'message':'regenerate' if endpoint=='regenerate' else body.get('message'),'options':body.get('options'),'document_ids':body.get('document_ids'),'regenerate_run':body.get('run_id') if endpoint=='regenerate' else None,'continuation':''}
            if endpoint=='edit':request['edit_turn']={'number':body.get('turn_number'),'run_id':body.get('run_id'),'question':body.get('original_question')}
        if not isinstance(request['message'],str) or not request['message'].strip() or len(request['message'])>12000:raise UserError('invalidMessage')
        GenerationOptions.parse(request['options'])
        data={'id':identity,'session_id':sid,'state':'running','phase':'sending','started_at':timestamp(),'seconds':0,'partial':request.get('continuation',''),'reasoning':'','request':request,'question':request['message']}
        turns=self.chat.sessions.get(sid).turns
        data['turn_number']=(request['edit_turn']['number'] if request.get('edit_turn') else len(turns) if request['regenerate_run'] else len(turns)+1)
        if request['regenerate_run']:
            if turns:data['question']=turns[-1]['question']
        job={'data':data,'token':CancellationToken(),'queue':queue.Queue(maxsize=4096),'done':threading.Event(),'result':None}
        with self.lock:
            if sid in self.active:raise ConflictError('taskRunning')
            self.active[sid]=job;self.persist(data)
        def work():
            context=current_token.set(job['token']);started=time.monotonic();last_save=0
            def event(kind,**payload):
                nonlocal last_save
                job['token'].check()
                with self.lock:
                    if kind=='delta':data['partial']+=payload.get('text','')
                    elif kind=='reasoning':data['reasoning']+=payload.get('text','')
                    elif kind=='reset':data['partial']=request.get('continuation','');data['reasoning']=''
                    elif kind=='status':data['phase']=payload['code'];data['phase_params']=payload.get('params',{})
                    elif kind in ('tool_start','tool_complete','tool_failed'):
                        data.setdefault('tool_events',[]).append({'type':kind,**payload})
                    data['seconds']=round(time.monotonic()-started,2)
                    if time.monotonic()-last_save>.5 or kind=='status' or kind.startswith('tool_'):self.persist(data);last_save=time.monotonic()
                try:
                    job['queue'].put_nowait((kind,payload))
                    if kind=='reset' and request.get('continuation'):job['queue'].put_nowait(('delta',{'text':request['continuation']}))
                except queue.Full:pass
            try:
                job['result']=self.chat.send(sid,request['message'],request['options'],event,document_ids=request['document_ids'],regenerate_run=request['regenerate_run'],continuation=request.get('continuation',''),edit_turn=request.get('edit_turn'))
                data['state']='completed';data['partial']='';data['reasoning']=''
            except TaskCancelled:data['state']='stopped'
            except Exception as error:data.update(state='failed',error=getattr(error,'code','internalError'),error_params=getattr(error,'params',{}))
            finally:
                current_token.reset(context)
                with self.lock:
                    data.update(seconds=round(time.monotonic()-started,2),ended_at=timestamp());self.persist(data);self.active.pop(sid,None);job['done'].set()
        threading.Thread(target=work,daemon=True,name='chat-'+identity[:8]).start()
        def public():
            with self.lock:return {k:v for k,v in data.items() if k!='request'}
        emit('task',task=public())
        if request.get('continuation'):emit('delta',text=request['continuation'])
        while not job['done'].is_set() or not job['queue'].empty():
            try:kind,payload=job['queue'].get(timeout=.3)
            except queue.Empty:
                if emit('heartbeat',task=public()) is False:return {'task':public()}
                continue
            if emit(kind,**payload) is False:return {'task':public()}
        return {**(job['result'] or {}),'task':public()}
