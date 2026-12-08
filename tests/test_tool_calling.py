"""Offline tool lifecycle, pairing, budgets, and cancellation tests."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from web_agent.application.agent_loop import AgentLoop
from web_agent.application.cancellation import CancellationToken, TaskCancelled, current_token
from web_agent.application.context import validate_context
from web_agent.application.generation import GenerationRunner
from web_agent.application.models import ModelCatalog
from web_agent.application.tools import ToolExecutor, ToolRegistry
from web_agent.bootstrap import create_application
from web_agent.config import Settings
from web_agent.domain import Completion, GenerationOptions, ModelError, ToolCall, ToolDefinition, UserError


DEFINITION = ToolDefinition('increment', 'Increment an integer.', {
    'type': 'object', 'properties': {'x': {'type': 'integer'}}, 'required': ['x'], 'additionalProperties': False})


def call(identity='c1', name='increment', arguments='{"x":1}', text=''):
    return Completion(text, 'deepseek-flash', {'total_tokens': 2}, 'tool_calls', 'plan',
                      (ToolCall(identity, name, arguments),))


class MockModel:
    name = 'deepseek-flash'
    supports_tools = True

    def __init__(self, script):
        self.script, self.requests = iter(script), []

    def stream(self, messages, options, on_delta, on_reasoning=lambda text: None, *, tools=(), tool_choice=None):
        self.requests.append((deepcopy(messages), tools))
        result = next(self.script)
        if isinstance(result, Exception):
            raise result
        if result.reasoning:
            on_reasoning(result.reasoning)
        if result.text:
            on_delta(result.text)
        return result


class LoopTests(unittest.TestCase):
    def setUp(self):
        self.executed = []
        self.registry = ToolRegistry()

        def increment(args, token):
            token.check()
            self.assertIs(current_token.get(), token)
            self.executed.append(args['x'])
            return args['x'] + 1

        self.registry.register(DEFINITION, increment)
        self.messages = [{'role': 'system', 'content': 'System'}, {'role': 'user', 'content': 'Question'}]
        self.events, self.record = [], {'calls': []}

    def runner(self, model):
        return GenerationRunner(ModelCatalog({model.name: model}, model.name), self.record,
                                lambda kind, **payload: self.events.append((kind, payload)), lambda: None)

    def run_script(self, script, *, rounds=4, budget=32000, executor=None):
        model = MockModel(script)
        loop = AgentLoop(executor or ToolExecutor(self.registry), max_rounds=rounds)
        result = loop.generate(self.messages, GenerationOptions(), self.runner(model), budget)
        return result, model

    def test_no_tool_calls_with_registered_tools_returns_only_final_answer(self):
        result, model = self.run_script([Completion('answer', 'deepseek-flash')])
        self.assertEqual(result.text, 'answer')
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(self.executed, [])
        self.assertEqual([data['text'] for kind, data in self.events if kind == 'delta'], ['answer'])

    def test_single_call_empty_text_is_valid_and_results_are_paired(self):
        result, model = self.run_script([call(text='planning text'), Completion('two', 'deepseek-flash')])
        transcript = model.requests[-1][0]
        validate_context(transcript, 32000, model.requests[-1][1])
        self.assertEqual(transcript[-2]['tool_calls'][0]['id'], transcript[-1]['tool_call_id'])
        self.assertEqual(json.loads(transcript[-1]['content']), {'ok': True, 'value': 2, 'error': None})
        self.assertEqual(result.text, 'two')
        self.assertEqual(self.executed, [1])
        self.assertEqual([data['text'] for kind, data in self.events if kind == 'delta'], ['two'])
        self.assertEqual(len(self.record['tool_executions']), 1)
        self.assertEqual(len(self.messages), 2)

    def test_multiple_calls_and_multiple_rounds_keep_complete_batches(self):
        first = Completion('', 'deepseek-flash', tool_calls=(ToolCall('a', 'increment', '{"x":1}'),
                                                            ToolCall('b', 'increment', '{"x":2}')))
        result, model = self.run_script([first, call('c'), Completion('done', 'deepseek-flash')])
        self.assertEqual(self.executed, [1, 2, 1])
        self.assertEqual(len(model.requests), 3)
        self.assertEqual(result.reasoning, 'plan')
        validate_context(model.requests[-1][0], 32000, model.requests[-1][1])

    def test_errors_return_to_model_without_invoking_handler(self):
        for name, args, code in [('missing', '{}', 'unknown_tool'),
                                 ('increment', '{', 'invalid_arguments'),
                                 ('increment', '{"x":true}', 'invalid_arguments'),
                                 ('increment', '{"x":"1"}', 'invalid_arguments'),
                                 ('increment', '{"x":1,"extra":2}', 'invalid_arguments'),
                                 ('increment', '{}', 'invalid_arguments'),
                                 ('increment', '{"x":NaN}', 'invalid_arguments')]:
            with self.subTest(name=name, args=args):
                _, model = self.run_script([call(name=name, arguments=args), Completion('recovered', 'deepseek-flash')])
                error = json.loads(model.requests[-1][0][-1]['content'])
                self.assertFalse(error['ok'])
                self.assertEqual(error['error']['code'], code)
        self.assertEqual(self.executed, [])

    def test_tool_failure_is_structured_and_exception_text_is_not_exposed(self):
        registry = ToolRegistry()

        def fail(args, token):
            raise RuntimeError('private stack detail')

        registry.register(DEFINITION, fail)
        _, model = self.run_script([call(), Completion('handled', 'deepseek-flash')], executor=ToolExecutor(registry))
        content = model.requests[-1][0][-1]['content']
        self.assertEqual(json.loads(content)['error']['code'], 'execution_failed')
        self.assertNotIn('private stack detail', content)

    def test_retry_after_tool_result_never_reexecutes_tool(self):
        _, model = self.run_script([call(), ModelError('modelDisconnected'), Completion('done', 'deepseek-flash')])
        self.assertEqual(self.executed, [1])
        self.assertEqual(len(model.requests), 3)
        self.assertEqual(model.requests[1][0], model.requests[2][0])

    def test_round_limit_finishes_normally_with_tools_disabled(self):
        model = MockModel([call(), Completion('done','deepseek-flash')])
        result=AgentLoop(ToolExecutor(self.registry), max_rounds=1).generate(
            self.messages, GenerationOptions(), self.runner(model), 32000)
        self.assertEqual(result.text,'done')
        self.assertEqual(self.executed,[1])
        self.assertEqual(self.record['calls'][-1]['tool_choice'],'none')

    def test_batch_overflow_keeps_all_calls_paired(self):
        model=MockModel([Completion('', 'deepseek-flash', tool_calls=(
            ToolCall('a','increment','{"x":1}'),ToolCall('b','increment','{"x":2}'))),
            Completion('done','deepseek-flash')])
        AgentLoop(ToolExecutor(self.registry),max_calls_per_round=1).generate(
            self.messages,GenerationOptions(),self.runner(model),32000)
        self.assertEqual(self.executed,[1])
        transcript=model.requests[-1][0]
        validate_context(transcript,32000,model.requests[-1][1])
        self.assertEqual(json.loads(transcript[-1]['content'])['error']['code'],'call_limit')

    def test_duplicate_call_id_across_rounds_is_rejected_before_second_execution(self):
        model = MockModel([call(), call()])
        with self.assertRaises(ModelError):
            AgentLoop(ToolExecutor(self.registry)).generate(self.messages, GenerationOptions(), self.runner(model), 32000)
        self.assertEqual(self.executed, [1])

    def test_budget_includes_schema_before_first_model_request(self):
        model = MockModel([])
        with self.assertRaises(UserError) as caught:
            AgentLoop(ToolExecutor(self.registry)).generate(self.messages, GenerationOptions(), self.runner(model), 30)
        self.assertEqual(caught.exception.code, 'contextTooLong')
        self.assertEqual(model.requests, [])

    def test_oversized_result_aborts_without_sending_or_retaining_orphan_messages(self):
        registry = ToolRegistry()
        registry.register(DEFINITION, lambda args, token: 'x' * 3000)
        model = MockModel([call()])
        original = deepcopy(self.messages)
        with self.assertRaises(UserError) as caught:
            AgentLoop(ToolExecutor(registry)).generate(self.messages, GenerationOptions(), self.runner(model), 1000)
        self.assertEqual(caught.exception.code, 'contextTooLong')
        self.assertEqual(len(model.requests), 1)
        self.assertEqual(self.messages, original)
        self.assertEqual(len(self.record['tool_executions']), 1)

    def test_context_rejects_orphan_missing_duplicate_and_interrupted_pairs(self):
        assistant = {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'a', 'name': 'increment', 'arguments': '{}'}]}
        tool = {'role': 'tool', 'content': '{}', 'tool_call_id': 'a'}
        validate_context([assistant, tool], 1000)
        for messages in [[tool], [assistant], [assistant, tool, tool], [assistant, {'role': 'user', 'content': 'hi'}, tool]]:
            with self.subTest(messages=messages), self.assertRaises(ModelError):
                validate_context(messages, 1000)

    def test_unsupported_legacy_model_retains_original_stream_signature(self):
        class Legacy:
            name = 'legacy'

            def stream(model, messages, options, on_delta, on_reasoning=lambda text: None):
                on_delta('old stream')
                return Completion('old stream', model.name)

        result = AgentLoop(ToolExecutor(self.registry)).generate(self.messages, GenerationOptions(), self.runner(Legacy()), 32000)
        self.assertEqual(result.text, 'old stream')
        self.assertEqual(self.events, [('delta', {'text': 'old stream'})])

    def test_empty_registry_preserves_original_streaming_for_tool_capable_model(self):
        model = MockModel([Completion('stream', 'deepseek-flash')])
        AgentLoop(ToolExecutor(ToolRegistry())).generate(self.messages, GenerationOptions(), self.runner(model), 32000)
        self.assertEqual(model.requests[0][1], ())
        self.assertEqual(self.events, [('delta', {'text': 'stream'})])

    def test_tool_mode_replays_retained_reasoning_without_confusing_continuation(self):
        messages = [{'role': 'user', 'content': 'earlier'}, {'role': 'assistant', 'content': 'answer'},
                    {'role': 'user', 'content': 'now'}, {'role': 'assistant', 'content': 'partial'},
                    {'role': 'user', 'content': 'continue'}]
        history = [{'question': 'earlier', 'answer': 'answer', 'reasoning': 'old reasoning'}]
        model = MockModel([Completion('done', 'deepseek-flash')])
        AgentLoop(ToolExecutor(self.registry)).generate(messages, GenerationOptions(), self.runner(model), 32000,
                                                       history=history, continuation=True)
        self.assertEqual(model.requests[0][0][1]['reasoning'], 'old reasoning')
        self.assertNotIn('reasoning', model.requests[0][0][-2])
        self.assertNotIn('reasoning', messages[1])

    def test_replayed_reasoning_is_part_of_context_budget(self):
        messages = [{'role': 'user', 'content': 'earlier'}, {'role': 'assistant', 'content': 'answer'},
                    {'role': 'user', 'content': 'now'}]
        model = MockModel([])
        with self.assertRaises(UserError):
            AgentLoop(ToolExecutor(self.registry)).generate(messages, GenerationOptions(), self.runner(model), 1000,
                history=[{'question': 'earlier', 'answer': 'answer', 'reasoning': 'x' * 2000}])
        self.assertEqual(model.requests, [])

    def test_tool_session_failover_excludes_unsupported_model(self):
        primary = MockModel([ModelError('modelDisconnected'), ModelError('modelDisconnected')])
        primary.name = 'deepseek-v4-pro'
        legacy = MockModel([])
        legacy.supports_tools = False
        runner = self.runner(primary)
        runner.catalog.clients[legacy.name] = legacy
        with self.assertRaises(ModelError):
            AgentLoop(ToolExecutor(self.registry)).generate(self.messages, GenerationOptions(), runner, 32000)
        self.assertEqual(legacy.requests, [])

    def test_tool_session_can_fail_over_to_supported_model_without_reexecution(self):
        primary = MockModel([call(), ModelError('modelDisconnected'), ModelError('modelDisconnected')])
        primary.name = 'deepseek-v4-pro'
        backup = MockModel([Completion('backup answer', 'deepseek-flash')])
        runner = self.runner(primary)
        runner.catalog.clients[backup.name] = backup
        result = AgentLoop(ToolExecutor(self.registry)).generate(self.messages, GenerationOptions(), runner, 32000)
        self.assertEqual(result.text, 'backup answer')
        self.assertEqual(self.executed, [1])
        self.assertEqual(len(backup.requests), 1)
        validate_context(backup.requests[0][0], 32000, backup.requests[0][1])

    def test_chat_integration_keeps_session_and_options_shapes(self):
        with tempfile.TemporaryDirectory() as folder:
            model = MockModel([call(), Completion('READY', 'deepseek-flash'), Completion('done', 'deepseek-flash')])
            app = create_application(Settings(Path(folder)), model=model, tool_registry=self.registry)
            sid = app.sessions.store.create().id
            app.sessions.select_skill(sid, '')
            before = app.sessions.get(sid)
            events = []
            response = app.chat.send(sid, 'increment', emit=lambda kind, **data: events.append((kind, data)))
            self.assertEqual(response['turn']['answer'], 'done')
            self.assertEqual(set(response['session']), set(app.sessions.store.get(sid).to_dict()))
            self.assertEqual(response['session']['options'], before['options'])
            self.assertNotIn('tool_calls', response['turn'])
            run = app.runs.get(response['turn']['run_id'])
            self.assertEqual(len(run['calls']), 3)
            self.assertEqual(len(run['tool_executions']), 1)
            self.assertEqual(response['turn']['usage']['total_tokens'], 2)
            self.assertEqual([data['text'] for kind, data in events if kind == 'delta'], ['done'])

    def test_task_stop_during_tool_preserves_existing_stopped_state(self):
        started, exited = threading.Event(), threading.Event()

        def blocked(args, token):
            started.set()
            try:
                token.event.wait(2)
                token.check()
            finally:
                exited.set()

        registry = ToolRegistry()
        registry.register(DEFINITION, blocked)
        with tempfile.TemporaryDirectory() as folder:
            model = MockModel([call()])
            app = create_application(Settings(Path(folder)), model=model, tool_registry=registry)
            sid = app.sessions.store.create().id
            app.sessions.select_skill(sid, '')
            output = {}
            worker = threading.Thread(target=lambda: output.update(app.chat.tasks.run(
                sid, {'message': 'test', 'request_id': 'a' * 32}, 'messages', lambda *a, **k: None)))
            worker.start()
            try:
                self.assertTrue(started.wait(1))
                app.chat.tasks.stop(sid, 'a' * 32)
                worker.join(2)
                self.assertFalse(worker.is_alive())
                self.assertTrue(exited.wait(1))
                self.assertEqual(output['task']['state'], 'stopped')
                self.assertEqual(app.sessions.store.get(sid).turns, [])
                self.assertEqual(len(model.requests), 1)
            finally:
                app.chat.tasks.stop(sid, 'a' * 32)
                worker.join(3)


class ExecutorTests(unittest.TestCase):
    def registry(self, handler):
        registry = ToolRegistry()
        registry.register(DEFINITION, handler)
        return registry

    def test_schema_registration_is_strict_and_definitions_are_isolated(self):
        registry = self.registry(lambda args, token: None)
        with self.assertRaises(ValueError):
            registry.register(DEFINITION, lambda args, token: None)
        for schema in [{'type': 'object', 'oneOf': []}, {'type': 'string'}, {'type': 'array'},
                       {'type': 'object', 'required': ['missing']}, {'type': 'string', 'minimum': 1}]:
            with self.subTest(schema=schema), self.assertRaises(ValueError):
                ToolRegistry().register(ToolDefinition('bad', 'bad', schema), lambda args, token: None)
        definitions = registry.definitions()
        definitions[0].parameters['required'].clear()
        self.assertEqual(registry.definitions()[0].parameters['required'], ['x'])

    def test_nested_schema_bounds_enum_and_boolean_types(self):
        schema = {'type': 'object', 'properties': {'values': {'type': 'array', 'minItems': 1, 'maxItems': 2,
                  'items': {'type': 'number', 'minimum': 0, 'maximum': 10}},
                  'mode': {'type': 'string', 'enum': ['a', 'b'], 'maxLength': 1}}, 'required': ['values', 'mode']}
        registry = ToolRegistry()
        registry.register(ToolDefinition('nested', 'test', schema), lambda args, token: args)
        executor = ToolExecutor(registry)
        self.assertIsNone(executor.execute(ToolCall('a', 'nested', '{"values":[1,2],"mode":"a"}')).error)
        for args in [{'values': [], 'mode': 'a'}, {'values': [True], 'mode': 'a'},
                     {'values': [11], 'mode': 'a'}, {'values': [1], 'mode': 'c'},
                     {'values': [1], 'mode': 'a', 'unknown': 1}]:
            self.assertEqual(executor.execute(ToolCall('a', 'nested', json.dumps(args))).error['code'], 'invalid_arguments')

    def test_non_json_and_oversized_results_are_structured_errors(self):
        for value, expected in [(object(), 'execution_failed'), ('x' * 1000, 'result_too_large'), (float('nan'), 'execution_failed')]:
            executor = ToolExecutor(self.registry(lambda args, token: value), max_result_chars=256)
            self.assertEqual(executor.execute(ToolCall('a', 'increment', '{"x":1}')).error['code'], expected)

    def test_timeout_is_bounded_and_lingering_workers_hold_capacity(self):
        release, started, exited = threading.Event(), threading.Event(), threading.Event()

        def blocked(args, token):
            started.set()
            release.wait(2)
            exited.set()
            return 1

        executor = ToolExecutor(self.registry(blocked), timeout=.05, max_workers=1)
        try:
            start = time.monotonic()
            result = executor.execute(ToolCall('a', 'increment', '{"x":1}'))
            self.assertTrue(started.is_set())
            self.assertEqual(result.error['code'], 'timeout')
            self.assertLess(time.monotonic() - start, 1)
            self.assertEqual(executor.execute(ToolCall('b', 'increment', '{"x":1}')).error['code'], 'tool_busy')
        finally:
            release.set()
            self.assertTrue(exited.wait(1))

    def test_timeout_result_is_sent_to_model_and_loop_can_finish(self):
        def cooperative(args, token):
            token.event.wait(1)
            token.check()

        registry = self.registry(cooperative)
        model = MockModel([call(), Completion('timed out', 'deepseek-flash')])
        runner = GenerationRunner(ModelCatalog({model.name: model}, model.name), {'calls': []}, lambda *a, **k: None, lambda: None)
        result = AgentLoop(ToolExecutor(registry, timeout=.03)).generate(
            [{'role': 'user', 'content': 'hi'}], GenerationOptions(), runner, 32000)
        self.assertEqual(result.text, 'timed out')
        self.assertEqual(json.loads(model.requests[-1][0][-1]['content'])['error']['code'], 'timeout')

    def test_cancellation_before_start_runs_nothing(self):
        calls = []
        executor = ToolExecutor(self.registry(lambda args, token: calls.append(1)))
        parent = CancellationToken()
        parent.cancel()
        context = current_token.set(parent)
        try:
            with self.assertRaises(TaskCancelled):
                executor.execute(ToolCall('a', 'increment', '{"x":1}'))
            self.assertEqual(calls, [])
        finally:
            current_token.reset(context)

    def test_cancellation_during_tool_aborts_loop_without_followup_model_call(self):
        started, exited = threading.Event(), threading.Event()

        def cooperative(args, token):
            started.set()
            try:
                token.event.wait(2)
                token.check()
            finally:
                exited.set()

        parent, errors = CancellationToken(), []
        registry = self.registry(cooperative)
        model = MockModel([call()])
        runner = GenerationRunner(ModelCatalog({model.name: model}, model.name), {'calls': []}, lambda *a, **k: None, lambda: None)

        def run():
            context = current_token.set(parent)
            try:
                AgentLoop(ToolExecutor(registry)).generate([{'role': 'user', 'content': 'hi'}], GenerationOptions(), runner, 32000)
            except Exception as error:
                errors.append(error)
            finally:
                current_token.reset(context)

        worker = threading.Thread(target=run)
        worker.start()
        try:
            self.assertTrue(started.wait(1))
            parent.cancel()
            worker.join(1)
            self.assertFalse(worker.is_alive())
            self.assertTrue(exited.wait(1))
            self.assertIsInstance(errors[0], TaskCancelled)
            self.assertEqual(len(model.requests), 1)
        finally:
            parent.cancel()
            worker.join(3)
