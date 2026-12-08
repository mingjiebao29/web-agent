"""Provider protocol tests using in-memory SSE responses, never live APIs."""

import io
import json
from pathlib import Path
import unittest

from web_agent.application.agent_loop import AgentLoop
from web_agent.application.generation import GenerationRunner
from web_agent.application.models import ModelCatalog
from web_agent.application.tools import ToolExecutor, ToolRegistry
from web_agent.config import Settings
from web_agent.domain import GenerationOptions, ModelError, ToolDefinition
from web_agent.infrastructure.models import DeepSeekModel


TOOL = ToolDefinition('increment', 'Increment.', {'type': 'object', 'properties': {'x': {'type': 'integer'}},
                                               'required': ['x'], 'additionalProperties': False})


def response(deltas, finish='tool_calls', done=True):
    chunks = [{'choices': [{'index': 0, 'delta': delta}]} for delta in deltas]
    chunks.append({'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish}], 'usage': {'total_tokens': 3}})
    raw = b': keepalive\n' + b''.join(('data: ' + json.dumps(chunk, ensure_ascii=False) + '\n\n').encode() for chunk in chunks)
    return io.BytesIO(raw + (b'data: [DONE]\n' if done else b''))


class AdapterTests(unittest.TestCase):
    def test_final_answer_keeps_tools_and_explicitly_disables_calls(self):
        requests=[]
        def opener(request,timeout):
            requests.append(json.loads(request.data))
            return response([{'reasoning_content':'Evidence is sufficient.'},{'content':'A sourced answer [W1].'}],finish='stop')
        model=DeepSeekModel(Settings(Path('unused')),opener=opener)
        messages=[{'role':'assistant','content':'','reasoning':'plan',
                   'tool_calls':[{'id':'c1','name':'increment','arguments':'{"x":1}'}]},
                  {'role':'tool','tool_call_id':'c1','content':'{"value":2}'}]
        result=model.stream(messages,GenerationOptions(),lambda text:None,tools=(TOOL,),tool_choice='none')
        self.assertEqual(requests[0]['tool_choice'],'none')
        self.assertEqual(len(requests[0]['tools']),1)
        self.assertEqual(requests[0]['messages'][0]['reasoning_content'],'plan')
        self.assertEqual(result.tool_calls,());self.assertEqual(result.finish_reason,'stop')

    def test_adapter_rejects_structured_calls_when_explicitly_disabled(self):
        stream=response([{'tool_calls':[{'index':0,'id':'x','function':{'name':'increment','arguments':'{}'}}]}])
        model=DeepSeekModel(Settings(Path('unused')),opener=lambda *a,**k:stream)
        with self.assertRaises(ModelError):
            model.stream([],GenerationOptions(),lambda text:None,tools=(TOOL,),tool_choice='none')

    def test_fragmented_tool_arguments_and_reasoning_complete_a_full_loop(self):
        replies = iter([
            response([{'reasoning_content': '完整推理'},
                      {'tool_calls': [{'index': 0, 'id': 'c1', 'type': 'function',
                                       'function': {'name': 'increment', 'arguments': '{"x":'}}]},
                      {'tool_calls': [{'index': 0, 'function': {'arguments': '1}'}}]}]),
            response([{'reasoning_content': '完成'}, {'content': '结果为二'}], finish='stop')])
        requests = []

        def opener(request, timeout):
            requests.append(json.loads(request.data))
            return next(replies)

        model = DeepSeekModel(Settings(Path('unused'), api_key='mock'), opener=opener)
        registry = ToolRegistry()
        registry.register(TOOL, lambda args, token: args['x'] + 1)
        record = {'calls': []}
        runner = GenerationRunner(ModelCatalog({model.name: model}, model.name), record, lambda *a, **k: None, lambda: None)
        result = AgentLoop(ToolExecutor(registry)).generate([{'role': 'user', 'content': 'hi'}], GenerationOptions(), runner, 32000)
        self.assertEqual(result.text, '结果为二')
        self.assertEqual(requests[0]['tools'][0]['function']['parameters']['required'], ['x'])
        assistant = requests[1]['messages'][-2]
        self.assertEqual(assistant['reasoning_content'], '完整推理')
        self.assertNotIn('reasoning', assistant)
        self.assertEqual(assistant['tool_calls'][0], {'id': 'c1', 'type': 'function',
                                                     'function': {'name': 'increment', 'arguments': '{"x":1}'}})
        self.assertEqual(requests[1]['messages'][-1]['tool_call_id'], 'c1')
        self.assertEqual(record['calls'][0]['tool_calls'][0]['name'], 'increment')

    def test_parallel_call_fragments_are_reassembled_by_index(self):
        stream = response([{'tool_calls': [
            {'index': 1, 'id': 'b', 'function': {'name': 'increment', 'arguments': '{"x":2}'}},
            {'index': 0, 'id': 'a', 'function': {'name': 'increment', 'arguments': '{"x":1}'}}]}])
        model = DeepSeekModel(Settings(Path('unused')), opener=lambda *a, **k: stream)
        result = model.stream([], GenerationOptions(), lambda text: None, tools=(TOOL,))
        self.assertEqual([call.id for call in result.tool_calls], ['a', 'b'])
        self.assertEqual(result.text, '')

    def test_malformed_argument_json_is_retained_for_structured_executor_error(self):
        stream = response([{'tool_calls': [{'index': 0, 'id': 'a', 'function': {'name': 'increment', 'arguments': '{'}}]}])
        model = DeepSeekModel(Settings(Path('unused')), opener=lambda *a, **k: stream)
        result = model.stream([], GenerationOptions(), lambda text: None, tools=(TOOL,))
        registry = ToolRegistry()
        registry.register(TOOL, lambda args, token: self.fail('invalid arguments executed'))
        self.assertEqual(ToolExecutor(registry).execute(result.tool_calls[0]).error['code'], 'invalid_arguments')

    def test_incomplete_and_invalid_tool_streams_are_rejected(self):
        valid = {'tool_calls': [{'index': 0, 'id': 'a', 'function': {'name': 'increment', 'arguments': '{}'}}]}
        for deltas, finish, done in [([valid], 'tool_calls', False),
                                    ([], 'tool_calls', True), ([valid], 'length', True),
                                    ([{'tool_calls': [{'index': -1}]}], 'tool_calls', True),
                                    ([{'tool_calls': [{'index': 0, 'function': {'name': 'increment'}}]}], 'tool_calls', True)]:
            with self.subTest(deltas=deltas, finish=finish, done=done):
                stream = response(deltas, finish, done)
                model = DeepSeekModel(Settings(Path('unused')), opener=lambda *a, **k: stream)
                with self.assertRaises(ModelError):
                    model.stream([], GenerationOptions(), lambda text: None, tools=(TOOL,))

    def test_tools_are_omitted_on_ordinary_chat_requests(self):
        requests = []

        def opener(request, timeout):
            requests.append(json.loads(request.data))
            return response([{'content': 'ordinary'}], finish='stop')

        model = DeepSeekModel(Settings(Path('unused')), opener=opener)
        result = model.stream([{'role': 'user', 'content': 'hi'}], GenerationOptions(), lambda text: None)
        self.assertEqual(result.text, 'ordinary')
        self.assertEqual(result.tool_calls, ())
        self.assertNotIn('tools', requests[0])
