import json
import tempfile
import unittest
from pathlib import Path
from web_agent.application.calculator import register_calculator
from web_agent.application.tools import ToolRegistry, ToolExecutor
from web_agent.application.agent_loop import AgentLoop
from web_agent.application.context import validate_context
from web_agent.application.generation import GenerationRunner
from web_agent.application.models import ModelCatalog
from web_agent.bootstrap import create_application
from web_agent.config import Settings
from web_agent.domain import ToolCall, Completion, GenerationOptions

class Model:
    name='deepseek-flash'
    supports_tools=True
    def __init__(self,batches): self.batches=iter(batches);self.requests=[]
    def stream(self,messages,options,on_delta,on_reasoning=lambda _:None,*,tools=(),tool_choice=None):
        self.requests.append((messages,tools,tool_choice))
        if tool_choice=='none':
            validate_context(messages,32000,tools);on_delta('done');return Completion('done',self.name)
        calls=next(self.batches,())
        return Completion('' if calls else 'READY',self.name,tool_calls=tuple(calls))

def calc(identity,expression='2+3'):
    return ToolCall(identity,'calculator',json.dumps({'expression':expression}))

class CalculatorTests(unittest.TestCase):
    def setUp(self):
        registry=ToolRegistry();register_calculator(registry);self.executor=ToolExecutor(registry)
    def test_arithmetic_and_functions(self):
        for expression,expected in [('2+3*4',14),('sqrt(81)+sin(pi/2)',10),('log(8,2)',3),
                                    ('round(1/3,3)',.333),('max(2,4)+abs(-3)',7),('2**10',1024)]:
            result=self.executor.execute(calc('a',expression));self.assertIsNone(result.error);self.assertAlmostEqual(result.value['result'],expected)
    def test_unsafe_domain_and_cost_limits(self):
        for expression in ["__import__('os')",'(1).__class__','[1]*3','True','1/0','sqrt(-1)',
                           '-'*25+'1','(lambda:1)()','2**1000000','1e101','exp(1000)','round(1,100000)',
                           '+'.join(['1']*60)]:
            self.assertIsNotNone(self.executor.execute(calc('a',expression)).error,expression)
        self.assertEqual(self.executor.execute(calc('a','1'*401)).error['code'],'invalid_arguments')
    def test_global_budget_eight_and_pairing(self):
        model=Model([[calc(str(i)) for i in range(10)]])
        record={'calls':[]};runner=GenerationRunner(ModelCatalog({model.name:model},model.name),record,lambda *a,**k:None,lambda:None)
        AgentLoop(self.executor).generate([{'role':'user','content':'calculate'}],GenerationOptions(),runner,32000,plan_then_stream=True)
        self.assertEqual(len(record['tool_executions']),8);self.assertEqual(len(record['tool_skips']),2)
        self.assertEqual(model.requests[-1][2],'none')
    def test_cumulative_budget_across_rounds(self):
        model=Model([[calc(str(offset+i)) for i in range(count)] for offset,count in [(0,3),(3,3),(6,4)]])
        record={'calls':[]};runner=GenerationRunner(ModelCatalog({model.name:model},model.name),record,lambda *a,**k:None,lambda:None)
        AgentLoop(self.executor).generate([{'role':'user','content':'calculate'}],GenerationOptions(),runner,32000,plan_then_stream=True)
        self.assertEqual(len(record['tool_executions']),8)
        self.assertEqual(len(record['tool_skips']),2)
        self.assertEqual(model.requests[-1][2],'none')
    def test_four_rounds_finish_normally(self):
        model=Model([[calc(str(i))] for i in range(6)])
        record={'calls':[]};runner=GenerationRunner(ModelCatalog({model.name:model},model.name),record,lambda *a,**k:None,lambda:None)
        AgentLoop(self.executor).generate([{'role':'user','content':'calculate'}],GenerationOptions(),runner,32000,plan_then_stream=True)
        self.assertEqual(len(record['tool_executions']),4);self.assertEqual(model.requests[-1][2],'none')
    def test_search_cap_does_not_consume_calculator_quota_and_no_tavily(self):
        class Search:
            def search(self,q,n,token):return []
        for configured,mode in [(True,'auto'),(True,'off'),(False,'auto')]:
            with tempfile.TemporaryDirectory() as folder:
                searches=[ToolCall('s'+str(i),'web_search','{"query":"facts"}') for i in range(3)] if configured and mode!='off' else []
                count=6 if searches else 8
                model=Model([searches+[calc('c'+str(i)) for i in range(count)]])
                app=create_application(Settings(Path(folder)),model=model,search_adapter=Search() if configured else None)
                record={'calls':[]};runner=GenerationRunner(app.models,record,lambda *a,**k:None,lambda:None)
                app.chat.agent_loop.generate([{'role':'user','content':'calculate'}],GenerationOptions(search_mode=mode),runner,32000)
                executions=record['tool_executions']
                self.assertEqual(sum(x['call']['name']=='calculator' for x in executions),count)
                self.assertEqual(sum(x['call']['name']=='web_search' for x in executions),2 if searches else 0)
                self.assertEqual(model.requests[-1][2],'none')
