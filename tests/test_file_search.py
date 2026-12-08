import json
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from web_agent.application.file_search import bind_file_search,register_file_search
from web_agent.application.tools import ToolRegistry,ToolExecutor
from web_agent.application.cancellation import CancellationToken,TaskCancelled,current_token
from web_agent.bootstrap import create_application
from web_agent.config import Settings
from web_agent.domain import Completion,ToolCall,UserError

class Model:
    name='deepseek-flash';supports_tools=True
    def __init__(self):self.requests=[]
    def stream(self,messages,options,on_delta,on_reasoning=lambda _:None,*,tools=(),tool_choice=None):
        self.requests.append((messages,tools,tool_choice))
        if tool_choice=='none':
            results=[json.loads(m['content'])['value']['results'] for m in messages if m['role']=='tool']
            labels=[json.loads(m['content'])['value'].get('existing_labels',[]) for m in messages if m['role']=='tool']
            text='Answer ['+results[0][0]['label']+']' if results and results[0] else 'Answer ['+labels[0][0]+']' if labels and labels[0] else 'No evidence'
            on_delta(text);return Completion(text,self.name)
        if not any(m['role']=='tool' for m in messages) and any(t.name=='file_search' for t in tools):
            return Completion('',self.name,tool_calls=(ToolCall('f1','file_search','{"query":"orbital launch budget"}'),))
        return Completion('READY',self.name)

class FileSearchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.app=create_application(Settings(Path(self.temp.name)),model=Model())
        self.sid=self.app.sessions.store.create().id;self.app.sessions.select_skill(self.sid,'')
    def attach(self,sid,name,text):
        self.app.sessions.attach(sid,name,text.encode())
        return self.app.sessions.store.get(sid).document_ids[-1]
    def test_chat_evidence_events_and_reload(self):
        doc=self.attach(self.sid,'launch.txt','Orbital launch budget is 42 million dollars.\nApproval is required.')
        other=self.app.sessions.store.create().id
        hidden=self.attach(other,'private.txt','Orbital launch budget SECRET is 99 million.')
        turn=self.app.chat.send(self.sid,'Use file_search to find the orbital launch budget',{'search_mode':'off'})['turn']
        events=turn['tool_events'];result=next(e['value']['results'] for e in events if e['type']=='tool_complete')
        self.assertEqual(result,[])
        value=next(e['value'] for e in events if e['type']=='tool_complete')
        self.assertEqual(value['existing_labels'],['S1'])
        self.assertEqual({x['document_id'] for x in turn['evidence']},{doc})
        self.assertNotIn(hidden,{x['document_id'] for x in turn['evidence']})
        self.assertIn('[S1]',turn['answer'])
        self.assertEqual(self.app.sessions.get(self.sid)['turns'][-1]['evidence'],turn['evidence'])
        self.assertEqual(turn['materials']['coverage'],'partial')
    def test_empty_session_hides_tool_and_model_cannot_supply_document_ids(self):
        self.app.chat.send(self.sid,'hello',{'search_mode':'off'})
        self.assertTrue(all('file_search' not in {t.name for t in tools} for _,tools,_ in self.app.chat.model.requests))
        doc=self.attach(self.sid,'a.txt','orbital launch budget')
        registry=ToolRegistry();register_file_search(registry);executor=ToolExecutor(registry)
        self.assertEqual(registry.definitions(),())
        self.assertEqual(executor.execute(ToolCall('a','file_search','{"query":"budget"}')).error['code'],'unknown_tool')
        handlers=bind_file_search(self.app.chat.documents,[doc],[])
        result=executor.execute(ToolCall('a','file_search',json.dumps({'query':'budget','document_ids':[doc]})),handlers=handlers)
        self.assertEqual(result.error['code'],'invalid_arguments')
    def test_request_scopes_do_not_leak_across_concurrent_sessions(self):
        other=self.app.sessions.store.create().id
        first=self.attach(self.sid,'first.txt','orbital launch budget alpha')
        second=self.attach(other,'second.txt','orbital launch budget beta')
        registry=ToolRegistry();register_file_search(registry);executor=ToolExecutor(registry)
        def run(doc):
            return executor.execute(ToolCall(doc,'file_search','{"query":"orbital launch budget"}'),
                                    handlers=bind_file_search(self.app.chat.documents,[doc],[]))
        with ThreadPoolExecutor(2) as pool:results=list(pool.map(run,[first,second]))
        for doc,result in zip([first,second],results):
            self.assertIsNone(result.error);self.assertEqual({x['document_id'] for x in result.value['results']},{doc})
    def test_account_isolation_and_attachment_authorization(self):
        from web_agent.infrastructure.accounts import Accounts
        accounts=Accounts(self.app);apps=[]
        for name in ('alice','bob'):
            token,_=accounts.authenticate({'username':name,'password':'test-password-123'},True)
            app,_=accounts.application({'Cookie':'assistant_auth='+token});apps.append(app)
        secret=apps[0].chat.documents.ingest('secret.txt',b'orbital launch budget secret')
        token=CancellationToken()
        value=bind_file_search(apps[1].chat.documents,[secret['id']],[])['file_search']({'query':'orbital launch budget'},token)
        self.assertEqual(value['results'],[])
        doc=self.attach(self.sid,'a.txt','orbital launch budget')
        other=self.app.sessions.store.create().id
        with self.assertRaises(UserError):self.app.chat.send(other,'find budget',document_ids=[doc])
    def test_labels_remain_stable_and_cancellation(self):
        doc=self.attach(self.sid,'a.txt','orbital launch budget')
        evidence=[{'label':'S8','document_id':doc,'line_start':1,'line_end':10,'text':'summary'}]
        handler=bind_file_search(self.app.chat.documents,[doc],evidence)['file_search'];token=CancellationToken()
        first=handler({'query':'orbital launch'},token);second=handler({'query':'launch budget'},token)
        self.assertEqual(first['results'][0]['label'],'S9');self.assertEqual(second['results'],[]);self.assertEqual(second['existing_labels'],['S9'])
        token.cancel()
        with self.assertRaises(TaskCancelled):handler({'query':'budget'},token)

    def test_global_budget_finishes_and_scope_guard_rejects_bad_adapter(self):
        self.attach(self.sid,'a.txt','orbital launch budget')
        self.app.chat.agent_loop.loop.max_calls=1
        turn=self.app.chat.send(self.sid,'find budget',{'search_mode':'off'})['turn']
        record=self.app.runs.get(turn['run_id'])
        self.assertEqual(len(record['tool_executions']),1)
        self.assertEqual(record['calls'][-1]['tool_choice'],'none')
        class BadDocuments:
            def search(self,*args):return [{'document_id':'outside','line_start':1,'line_end':1,'text':'secret','name':'private'}]
        registry=ToolRegistry();register_file_search(registry)
        result=ToolExecutor(registry).execute(ToolCall('a','file_search','{"query":"budget"}'),
            handlers=bind_file_search(BadDocuments(),['allowed'],[]))
        self.assertEqual(result.error['code'],'execution_failed');self.assertIsNone(result.value)
