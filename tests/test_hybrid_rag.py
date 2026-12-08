import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from web_agent.bootstrap import create_application
from web_agent.config import Settings
from web_agent.domain import Completion,ToolCall
from web_agent.web.markdown import render_markdown

class Model:
    name='deepseek-flash';supports_tools=True
    def __init__(self,supplement=False):self.supplement=supplement
    def stream(self,messages,options,on_delta,on_reasoning=lambda _:None,*,tools=(),tool_choice=None):
        if tools and tool_choice!='none':
            if self.supplement and not any(m['role']=='tool' for m in messages):
                return Completion('',self.name,tool_calls=(ToolCall('f1','file_search','{"query":"approval signature"}'),))
            return Completion('READY',self.name)
        text='section notes' if not tools else 'Answer [S1]'+(' [S2]' if self.supplement else '')
        on_delta(text);return Completion(text,self.name)

class HybridTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.app=create_application(Settings(Path(self.temp.name)),model=Model())
        self.sid=self.app.sessions.store.create().id;self.app.sessions.select_skill(self.sid,'')
        self.app.sessions.attach(self.sid,'mission.md',b'## Budget\nThe launch budget is 42 million.\n\n## Approval\nApproval requires director signature.')
    def test_specific_question_retrieves_without_full_read_or_summary(self):
        events=[]
        with patch.object(self.app.chat.documents,'read',side_effect=AssertionError('must not read full text')):
            turn=self.app.chat.send(self.sid,'What is the launch budget?',{'search_mode':'off','evidence_limit':1},emit=lambda kind,**data:events.append((kind,data)))['turn']
        self.assertEqual(turn['materials']['coverage'],'partial')
        self.assertEqual(turn['materials']['strategy'],'retrieval')
        self.assertEqual(len(turn['evidence']),1)
        self.assertIn('42 million',turn['evidence'][0]['text'])
        self.assertTrue(any(kind=='evidence' for kind,_ in events))
        self.assertNotIn('material_notes',[c['purpose'] for c in self.app.runs.get(turn['run_id'])['calls']])
    def test_full_summary_keeps_original_full_read_path(self):
        with patch.object(self.app.chat.documents,'search',side_effect=AssertionError('must not retrieve')):
            turn=self.app.chat.send(self.sid,'Summarize the entire document',{'search_mode':'off'})['turn']
        self.assertEqual(turn['materials']['coverage'],'full')
        self.assertEqual(turn['materials']['documents'][0]['mode'],'full_text')
        self.assertIn('Approval requires director signature',turn['evidence'][0]['text'])
    def test_oversized_summary_still_generates_notes(self):
        self.app.sessions.attach(self.sid,'large.txt',('Fact about project. '*2200).encode())
        turn=self.app.chat.send(self.sid,'Summarize the entire document',{'search_mode':'off'})['turn']
        self.assertEqual(turn['materials']['coverage'],'full')
        self.assertTrue(any(e['kind']=='summary' for e in turn['evidence']))
        self.assertIn('material_notes',[c['purpose'] for c in self.app.runs.get(turn['run_id'])['calls']])
    def test_supplement_adds_only_new_evidence_and_reload_is_stable(self):
        self.app.chat.model.supplement=True
        turn=self.app.chat.send(self.sid,'What is the launch budget?',{'search_mode':'off','evidence_limit':1})['turn']
        self.assertEqual([e['label'] for e in turn['evidence']],['S1','S2'])
        self.assertEqual(len({(e['document_id'],e['line_start'],e['line_end'],e['text']) for e in turn['evidence']}),2)
        self.assertIn('signature',turn['evidence'][1]['text'])
        self.assertEqual(self.app.sessions.get(self.sid)['turns'][-1]['evidence'],turn['evidence'])
    def test_no_hits_stays_partial_and_cannot_claim_full_read(self):
        with patch.object(self.app.chat.documents,'search',return_value=[]):
            turn=self.app.chat.send(self.sid,'What is the unknown fact?',{'search_mode':'off'})['turn']
        self.assertTrue(turn['materials']['no_hits']);self.assertEqual(turn['evidence'],[])
        messages=self.app.runs.get(turn['run_id'])['messages']
        self.assertIn('PARTIAL',messages[0]['content'])
    def test_document_citations_only_link_to_supplied_source_ids(self):
        sources=[{'id':'S1','url':'#turn-2-source-S1'}]
        html=render_markdown('Valid [S1], fabricated [S99], code `[S99]`',sources)
        self.assertIn('href="#turn-2-source-S1"',html)
        self.assertNotIn('href="#turn-2-source-S99"',html)
        self.assertIn('<code>[S99]</code>',html)
        from web_agent.domain import UserError
        with self.assertRaises(UserError):render_markdown('[S1]',[{'id':'S1','url':'https://evil.example'}])
