import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from web_agent.application.context import compact_messages,build_messages,context_size
from web_agent.application.generation import GenerationRunner
from web_agent.application.models import ModelCatalog
from web_agent.application.sessions import SessionService
from web_agent.domain import Completion,GenerationOptions,Session
from web_agent.infrastructure.sessions import SQLiteSessions

class Model:
    name='mock'
    def __init__(self,invalid=False):self.requests=[];self.invalid=invalid
    def stream(self,messages,options,on_delta,on_reasoning=lambda _:None):
        self.requests.append(deepcopy(messages))
        return Completion('bad json' if self.invalid else json.dumps({'summary':'User plans project A; retain deadline and unfinished questions.'}),self.name)

def turn(n):return {'question':str(n)+'q'*119,'answer':'a'*120,'run_id':str(n)}

class CompactionTests(unittest.TestCase):
    def setUp(self):
        self.model=Model();self.record={'calls':[]}
        self.runner=GenerationRunner(ModelCatalog({'mock':self.model},'mock'),self.record,lambda *a,**k:None,lambda:None)
        self.session=Session(turns=[turn(n) for n in range(8)])
    def compact(self):
        return compact_messages(self.session,'System','Now',[],1600,self.runner,GenerationOptions())
    def test_trigger_keeps_recent_pairs_and_original_history(self):
        before=deepcopy(self.session.turns);messages=self.compact()
        self.assertEqual(self.session.turns,before)
        self.assertEqual(self.session.compaction['covered'],6)
        self.assertLessEqual(context_size(messages),1600)
        self.assertIn(before[-2]['question'],[m['content'] for m in messages])
        self.assertIn(before[-1]['answer'],[m['content'] for m in messages])
        self.assertTrue(any('EARLY_CONVERSATION_SUMMARY' in m['content'] for m in messages))
        self.assertEqual(self.record['calls'][0]['purpose'],'context_compaction')
    def test_incremental_only_summarizes_new_prefix_and_reuses_cache(self):
        self.compact();initial_calls=len(self.model.requests)
        self.compact();self.assertEqual(len(self.model.requests),initial_calls)
        self.session.turns.extend(turn(n) for n in range(8,11))
        self.compact();self.assertEqual(len(self.model.requests),initial_calls+1)
        payload=json.loads(self.model.requests[-1][1]['content'])
        self.assertTrue(payload['previous_summary'])
        self.assertEqual(len(payload['new_turns']),3)
        self.assertEqual(payload['new_turns'][0]['user'],turn(6)['question'])
        self.assertEqual(self.session.compaction['covered'],9)
    def test_persistence_survives_reload_without_another_summary(self):
        self.compact();initial_calls=len(self.model.requests)
        with tempfile.TemporaryDirectory() as folder:
            store=SQLiteSessions(Path(folder)/'sessions.sqlite3');store.create(self.session)
            restored=SQLiteSessions(store.path).get(self.session.id)
            self.assertEqual(restored.compaction,self.session.compaction)
            self.session=restored;self.compact();self.assertEqual(len(self.model.requests),initial_calls)
            service=SessionService(store,None,None)
            self.assertEqual(service.get(restored.id)['compaction'],restored.compaction)
    def test_edit_or_delete_covered_history_invalidates_cache(self):
        self.compact()
        with tempfile.TemporaryDirectory() as folder:
            store=SQLiteSessions(Path(folder)/'sessions.sqlite3');store.create(self.session)
            original=deepcopy(self.session)
            self.session.turns[0]['answer']='changed';store.save(self.session)
            self.assertEqual(store.get(self.session.id).compaction,{})
            original.turns.pop(0);store.save(original)
            self.assertEqual(store.get(original.id).compaction,{})
    def test_failure_uses_original_window_and_never_saves_bad_summary(self):
        self.model.invalid=True
        expected=build_messages('System',self.session.turns,'Now',[],1600)
        self.assertEqual(self.compact(),expected)
        self.assertEqual(self.session.compaction,{})
        self.assertEqual(self.record['compaction']['status'],'fallback')
