"""Trusted backend tools: restricted JSON schemas and bounded execution."""

from copy import deepcopy
import json
import math
import re
import threading
import time
from typing import Callable

from ..domain import ToolCall, ToolDefinition, ToolResult, ToolError
from .cancellation import CancellationToken, TaskCancelled, current_token


_KEYS = {'type', 'description', 'properties', 'required', 'additionalProperties',
         'items', 'enum', 'minimum', 'maximum', 'minLength', 'maxLength', 'minItems', 'maxItems'}
_TYPES = {'object', 'array', 'string', 'integer', 'number', 'boolean', 'null'}


def reject_constant(value):
    raise ValueError('non-finite JSON constant')


def check_schema(schema, depth=0):
    """Reject unsupported schema keywords rather than silently ignoring them."""
    if (depth > 12 or not isinstance(schema, dict) or set(schema) - _KEYS
            or schema.get('type') not in _TYPES):
        raise ValueError('unsupported tool schema')
    kind = schema['type']
    allowed = {'type', 'description', 'enum'} | {
        'object': {'properties', 'required', 'additionalProperties'},
        'array': {'items', 'minItems', 'maxItems'}, 'string': {'minLength', 'maxLength'},
        'integer': {'minimum', 'maximum'}, 'number': {'minimum', 'maximum'},
    }.get(kind, set())
    if set(schema) - allowed:
        raise ValueError('schema keyword incompatible with type')
    if 'description' in schema and not isinstance(schema['description'], str):
        raise ValueError('invalid description')
    if 'enum' in schema and (not isinstance(schema['enum'], list) or not schema['enum']):
        raise ValueError('invalid enum')
    for lower, upper in [('minimum', 'maximum'), ('minLength', 'maxLength'), ('minItems', 'maxItems')]:
        for key in (lower, upper):
            if key in schema:
                value = schema[key]
                if (type(value) not in (int, float) or not math.isfinite(value)
                        or key not in ('minimum', 'maximum') and (type(value) is not int or value < 0)):
                    raise ValueError('invalid schema bound')
        if lower in schema and upper in schema and schema[lower] > schema[upper]:
            raise ValueError('inverted schema bounds')
    if kind == 'object':
        props, required = schema.get('properties', {}), schema.get('required', [])
        if (not isinstance(props, dict) or not all(isinstance(k, str) for k in props)
                or not isinstance(required, list) or not all(isinstance(k, str) for k in required)
                or len(set(required)) != len(required) or set(required) - set(props)
                or type(schema.get('additionalProperties', False)) is not bool):
            raise ValueError('invalid object schema')
        for value in props.values():
            check_schema(value, depth + 1)
    if kind == 'array':
        check_schema(schema.get('items'), depth + 1)


def validate_arguments(value, schema):
    kind = schema['type']
    valid = {'object': isinstance(value, dict), 'array': isinstance(value, list),
             'string': isinstance(value, str), 'integer': type(value) is int,
             'number': type(value) in (int, float) and math.isfinite(value),
             'boolean': type(value) is bool, 'null': value is None}[kind]
    if not valid:
        raise ValueError('argument type mismatch')
    if 'enum' in schema and not any(type(value) is type(item) and value == item for item in schema['enum']):
        raise ValueError('argument outside enum')
    if kind == 'object':
        props = schema.get('properties', {})
        if set(schema.get('required', [])) - set(value):
            raise ValueError('missing required argument')
        if not schema.get('additionalProperties', False) and set(value) - set(props):
            raise ValueError('unknown argument')
        for key in set(value) & set(props):
            validate_arguments(value[key], props[key])
    if kind == 'array':
        for item in value:
            validate_arguments(item, schema['items'])
    for lower, upper, measured in [('minimum', 'maximum', value if kind in ('integer', 'number') else None),
                                    ('minLength', 'maxLength', len(value) if kind == 'string' else None),
                                    ('minItems', 'maxItems', len(value) if kind == 'array' else None)]:
        if measured is not None and (lower in schema and measured < schema[lower]
                                     or upper in schema and measured > schema[upper]):
            raise ValueError('argument outside bounds')


class ToolRegistry:
    """Code-only registration; no scripts, user packages, or dynamic imports."""
    def __init__(self):
        self._tools = {}
        self._request_scoped = set()

    def register(self, definition: ToolDefinition, handler: Callable | None, *, request_scoped=False):
        if (not isinstance(definition.name, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]{0,63}', definition.name)
                or definition.name in self._tools or not isinstance(definition.description, str)
                or not (callable(handler) or request_scoped and handler is None)):
            raise ValueError('invalid or duplicate tool')
        check_schema(definition.parameters)
        if definition.parameters['type'] != 'object':
            raise ValueError('tool arguments must be an object')
        # Freeze the registered schema against mutations by the registering caller.
        definition = deepcopy(definition)
        json.dumps(definition.parameters, allow_nan=False)
        def close_objects(schema):
            if schema['type'] == 'object':
                schema.setdefault('additionalProperties', False)
                for prop in schema.get('properties', {}).values():
                    close_objects(prop)
            elif schema['type'] == 'array':
                close_objects(schema['items'])
        close_objects(definition.parameters)
        self._tools[definition.name] = (definition, handler)
        if request_scoped:
            self._request_scoped.add(definition.name)

    def definitions(self, *, handlers=None) -> tuple[ToolDefinition, ...]:
        return tuple(deepcopy(item[0]) for name,item in self._tools.items()
                     if name not in self._request_scoped or callable((handlers or {}).get(name)))

    def get(self, name, *, handlers=None):
        item = self._tools.get(name)
        if name in self._request_scoped:
            handler=(handlers or {}).get(name)
            return (deepcopy(item[0]),handler) if item and callable(handler) else None
        return (deepcopy(item[0]), item[1]) if item else None


class ToolExecutor:
    def __init__(self, registry: ToolRegistry, *, timeout=10.0, max_workers=4, max_result_chars=16000):
        if (type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0
                or type(max_workers) is not int or max_workers < 1
                or type(max_result_chars) is not int or max_result_chars < 256):
            raise ValueError('invalid tool execution limits')
        self.registry, self.timeout, self.max_result_chars = registry, timeout, max_result_chars
        self._slots = threading.BoundedSemaphore(max_workers)

    @staticmethod
    def error(call, code, message):
        return ToolResult(call.id, call.name, error={'code': code, 'message': message})

    def execute(self, call: ToolCall, *, handlers=None) -> ToolResult:
        parent = current_token.get()
        if parent:
            parent.check()
        tool = self.registry.get(call.name, handlers=handlers)
        if tool is None:
            return self.error(call, 'unknown_tool', 'Tool is not registered.')
        definition, handler = tool
        try:
            if not isinstance(call.arguments, str) or len(call.arguments) > 16000:
                raise ValueError('arguments too large')
            arguments = json.loads(call.arguments, parse_constant=reject_constant)
            validate_arguments(arguments, definition.parameters)
        except (ValueError, TypeError, RecursionError, OverflowError):
            return self.error(call, 'invalid_arguments', 'Arguments do not match the tool schema.')
        if not self._slots.acquire(blocking=False):
            return self.error(call, 'tool_busy', 'Tool execution capacity is exhausted.')
        child, done, output = CancellationToken(), threading.Event(), []
        remove = parent.register(child.cancel) if parent else lambda: None

        def work():
            context = current_token.set(child)
            try:
                child.check()
                value = handler(arguments, child)
                encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
                if len(encoded) > self.max_result_chars:
                    result = self.error(call, 'result_too_large', 'Tool result exceeds its size limit.')
                else:
                    result = ToolResult(call.id, call.name, value=json.loads(encoded))
                output.append(result)
            except TaskCancelled:
                output.append(self.error(call, 'tool_cancelled', 'Tool execution was cancelled.'))
            except ToolError as error:
                output.append(self.error(call, error.code, error.message))
            except Exception:
                output.append(self.error(call, 'execution_failed', 'Tool execution failed.'))
            finally:
                current_token.reset(context)
                self._slots.release()
                done.set()

        try:
            try:
                threading.Thread(target=work, daemon=True, name='tool-' + call.name).start()
            except RuntimeError:
                self._slots.release()
                return self.error(call, 'execution_failed', 'Tool worker could not start.')
            deadline = time.monotonic() + self.timeout
            while True:
                if parent:
                    parent.check()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    child.cancel()
                    return self.error(call, 'timeout', 'Tool execution exceeded its timeout.')
                if done.wait(min(.02, remaining)):
                    if parent:
                        parent.check()
                    return output[0]
        finally:
            child.cancel()
            remove()


def result_message(result: ToolResult) -> dict:
    payload = {'ok': result.error is None, 'value': result.value, 'error': result.error}
    return {'role': 'tool', 'tool_call_id': result.call_id,
            'content': json.dumps(payload, ensure_ascii=False, allow_nan=False)}


def publish_tool_event(runner, kind, **payload):
    runner.record.setdefault('tool_events', []).append({'type': kind, **payload})
    runner.persist()
    runner.emit(kind, **payload)
