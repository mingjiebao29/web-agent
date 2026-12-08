"""Bounded model/tool turns above the single-generation runner."""

from copy import deepcopy
from dataclasses import asdict, replace
import time
import json

from ..domain import Completion, ModelError, UserError
from .cancellation import current_token, TaskCancelled
from .context import context_size, validate_context
from .tools import ToolExecutor, result_message, publish_tool_event, reject_constant


class AgentLoop:
    def __init__(self, executor: ToolExecutor, *, max_rounds=4, max_calls_per_round=8, max_calls=8, tool_limits=None):
        if (type(max_rounds) is not int or max_rounds < 0
                or type(max_calls_per_round) is not int or max_calls_per_round < 1
                or type(max_calls) is not int or max_calls < 1
                or any(type(v) is not int or v < 0 for v in (tool_limits or {}).values())):
            raise ValueError('invalid agent limits')
        self.executor, self.max_rounds, self.max_calls_per_round = executor, max_rounds, max_calls_per_round
        self.max_calls, self.tool_limits = max_calls, dict(tool_limits or {})

    def generate(self, messages, options, runner, context_chars, *, history=(), continuation=False,
                 tool_names=None, initial_calls=(), on_tool_result=None, plan_then_stream=False, required_tool=None, tool_handlers=None):
        validate_context(messages, context_chars)
        definitions = self.executor.registry.definitions(handlers=tool_handlers)
        if tool_names is not None:
            definitions = tuple(tool for tool in definitions if tool.name in tool_names)
        if not definitions or not runner.can_use_tools(messages, options):
            # Preserve ordinary streaming and old model signatures exactly.
            return runner.generate(messages, options)
        transcript = deepcopy(messages)
        # Tool-enabled thinking requests replay retained historical reasoning too.
        # A continuation's trailing assistant fragment is not a committed history turn.
        indices = [index for index, message in enumerate(transcript) if message['role'] == 'assistant']
        if continuation:
            indices = indices[:-1]
        turns = [turn for turn in history if turn.get('kind') != 'error']
        if indices and history:
            for index, turn in zip(indices, turns[-len(indices):]):
                if transcript[index]['content'] == turn['answer']:
                    transcript[index]['reasoning'] = turn.get('reasoning', '')
        reasoning = []
        budget = {"total": 0, "tools": {}}
        start_round = 0
        if initial_calls:
            if not self.max_rounds:
                return self._final_answer(transcript, options, runner, context_chars, definitions)
            transcript = self._execute_batch(transcript, Completion('', '', tool_calls=initial_calls), definitions,
                                             runner, context_chars, 1, on_tool_result, budget=budget, tool_handlers=tool_handlers)
            start_round = 1
        for round_number in range(start_round, self.max_rounds + 1):
            token = current_token.get()
            if token:
                token.check()
            validate_context(transcript, context_chars, definitions)
            if round_number == self.max_rounds or budget["total"] >= self.max_calls:
                return self._final_answer(transcript, options, runner, context_chars, definitions)
            # Intermediate tool planning must never become the user's final answer.
            request, request_options = transcript, options
            if plan_then_stream:
                request = [*transcript, {'role': 'system', 'content': 'This is a tool-planning step only. Select available tools only when needed. Respect remaining tool budgets. Otherwise reply READY. Do not write the final answer.'}]
                request_options = replace(options, thinking=False, json_output=False, max_tokens=1536)
                validate_context(request, context_chars, definitions)
            available = tuple(tool for tool in definitions if budget['tools'].get(tool.name, 0) < self.tool_limits.get(tool.name, self.max_calls))
            if not available:
                return self._final_answer(transcript, options, runner, context_chars, definitions)
            choice = ({'type':'function','function':{'name':required_tool}}
                      if required_tool and round_number == 0 else None)
            result = runner.generate(request, request_options, tools=available, visible=False, tool_choice=choice,
                                     purpose='tool_planning' if plan_then_stream else 'answer')
            reasoning.append(result.reasoning)
            if not result.tool_calls:
                if plan_then_stream:
                    return self._final_answer(transcript, options, runner, context_chars, definitions)
                final = replace(result, reasoning=''.join(reasoning))
                if final.reasoning:
                    runner.emit('reasoning', text=final.reasoning)
                runner.emit('delta', text=final.text)
                return final
            transcript = self._execute_batch(transcript, result, definitions, runner, context_chars,
                                             round_number + 1, on_tool_result, budget=budget, tool_handlers=tool_handlers)
        raise ModelError('modelFailed', reason='toolRoundLimit')

    def _final_answer(self, transcript, options, runner, context_chars, definitions):
        request = [*transcript, {'role':'system','content':
            'Tool use is now closed for this answer. Synthesize the evidence already returned into a useful answer '
            'using the returned tool results. Do not request tools or print tool protocol or raw result blocks. '
            'State limitations honestly.'}]
        validate_context(request, context_chars, definitions)
        return runner.generate(request, options, tools=definitions, tool_choice='none')

    def _execute_batch(self, transcript, result, definitions, runner, context_chars, round_number, on_tool_result, *, budget, tool_handlers=None):
        assistant = {'role': 'assistant', 'content': result.text,
                     'tool_calls': [asdict(call) for call in result.tool_calls],
                     'reasoning': result.reasoning}
        # Validate identifiers and full pairing before any tool side effects.
        placeholders = [{'role': 'tool', 'tool_call_id': call.id, 'content': ''}
                        for call in result.tool_calls]
        validate_context([*transcript, assistant, *placeholders], context_chars, definitions)
        candidate = [*transcript, assistant]
        executed_in_batch = 0
        for call in result.tool_calls:
            if (executed_in_batch >= self.max_calls_per_round or budget['total'] >= self.max_calls
                    or budget['tools'].get(call.name, 0) >= self.tool_limits.get(call.name, self.max_calls)):
                # Keep the model's entire batch paired; skipped calls are not failed searches.
                skipped = self.executor.error(call, 'call_limit', 'Tool budget exhausted. Answer using available evidence.')
                candidate.append(result_message(skipped))
                runner.record.setdefault('tool_skips', []).append({'call':asdict(call),'reason':'call_limit'})
                runner.persist()
                if context_size(candidate, definitions) > context_chars:
                    raise UserError('contextTooLong')
                continue
            executed_in_batch += 1
            budget['total'] += 1
            budget['tools'][call.name] = budget['tools'].get(call.name, 0) + 1
            if call.name not in {tool.name for tool in definitions}:
                # Unknown calls still receive paired errors; disabled registered tools never execute.
                tool_result = self.executor.error(call, 'unknown_tool', 'Tool is not available for this request.')
            else:
                tool_result = None
            started = time.monotonic()
            try:
                arguments = json.loads(call.arguments, parse_constant=reject_constant)
            except (ValueError, RecursionError, TypeError):
                arguments = {}
            publish_tool_event(runner, 'tool_start', id=call.id, name=call.name, arguments=arguments)
            try:
                tool_result = tool_result or self.executor.execute(call, handlers=tool_handlers)
            except TaskCancelled:
                try:
                    publish_tool_event(runner, 'tool_failed', id=call.id, name=call.name,
                                       error={'code': 'tool_cancelled', 'message': 'Tool execution was cancelled.'})
                except TaskCancelled:
                    pass
                raise
            if on_tool_result is not None:
                tool_result = on_tool_result(call, tool_result)
            runner.record.setdefault('tool_executions', []).append({
                'round': round_number, 'call': asdict(call), 'result': asdict(tool_result),
                'seconds': round(time.monotonic() - started, 3)})
            runner.persist()
            publish_tool_event(runner, 'tool_failed' if tool_result.error else 'tool_complete',
                               id=call.id, name=call.name, value=tool_result.value, error=tool_result.error)
            candidate.append(result_message(tool_result))
            # Check after every result; candidate is private until the batch is complete.
            size = context_size(candidate, definitions)
            if size > context_chars:
                raise UserError('contextTooLong')
        validate_context(candidate, context_chars, definitions)
        return candidate
