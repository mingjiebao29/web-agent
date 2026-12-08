"""Streaming Chat Completions transport, adapted from deepseek_stream.py."""

import json
import http.client
import socket
from contextlib import contextmanager
from urllib.parse import urlsplit
from ..application.cancellation import current_token
import urllib.error
import urllib.request

from ..config import Settings
from ..domain import Completion, GenerationOptions, ModelError, ToolCall


class DeepSeekModel:
    @property
    def supports_tools(self):return self.name in {'deepseek-flash', 'deepseek-v4-pro'}
    @property
    def supports_images(self):return self.name=='deepseek-flash'
    def __init__(self, settings: Settings, opener=urllib.request.urlopen):
        self.settings = settings
        self.name = settings.model
        self._open = opener

    @contextmanager
    def cancellable_response(self, request, token):
        url=urlsplit(request.full_url)
        connection=(http.client.HTTPSConnection if url.scheme=='https' else http.client.HTTPConnection)(url.hostname,url.port,timeout=min(10,self.settings.timeout))
        transport_socket = [None]
        def abort():
            sock = connection.sock or transport_socket[0]
            if sock:
                try:sock.shutdown(socket.SHUT_RDWR)
                except OSError:pass
            connection.close()
        remove=token.register(abort)
        try:
            token.check();connection.connect();transport_socket[0]=connection.sock;token.check()
            if connection.sock:connection.sock.settimeout(self.settings.timeout)
            connection.request('POST',url.path+('?' + url.query if url.query else ''),body=request.data,headers=dict(request.header_items()))
            token.check();response=connection.getresponse();token.check()
            if response.status>=400:raise ModelError('modelHTTP',status=response.status)
            yield response
        finally:remove();connection.close()

    @staticmethod
    def wire_messages(messages):
        """Translate internal flat tool calls and reasoning into provider fields."""
        converted = []
        for message in messages:
            item = {key: value for key, value in message.items() if key not in ('tool_calls', 'reasoning')}
            if message.get('tool_calls'):
                item['tool_calls'] = [{'id': call['id'], 'type': 'function',
                                       'function': {'name': call['name'], 'arguments': call['arguments']}}
                                      for call in message['tool_calls']]
            if 'reasoning' in message:
                item['reasoning_content'] = message['reasoning']
            converted.append(item)
        return converted

    def stream(self, messages, options: GenerationOptions, on_delta, on_reasoning=lambda text: None, *, tools=(), tool_choice=None) -> Completion:
        payload = {"model": self.name, "messages": self.wire_messages(messages),
                   "temperature": options.temperature, "top_p": options.top_p,
                   "max_tokens": options.max_tokens, "stream": True,
                   "thinking": {"type": "enabled" if options.thinking else "disabled"}}
        if options.thinking:
            payload.pop("temperature")
            payload.pop("top_p")
        elif self.name == "deepseek-flash":
            payload.pop("top_p")
        if options.json_output:
            payload["response_format"] = {"type": "json_object"}
        if tools:
            payload['tools'] = [{'type': 'function', 'function': {'name': tool.name,
                                'description': tool.description, 'parameters': tool.parameters}} for tool in tools]
        if tool_choice is not None:
            payload['tool_choice'] = tool_choice
        request = urllib.request.Request(self.settings.api_url,
                  data=json.dumps(payload).encode("utf-8"),
                  headers={"Authorization": f"Bearer {self.settings.api_key}",
                           "Content-Type": "application/json"})
        pieces, thoughts, usage, finish_reason, actual_model = [], [], {}, None, self.name
        completed = False
        tool_fragments = {}
        token = current_token.get()
        try:
            with (self.cancellable_response(request,token) if token and self._open is urllib.request.urlopen else self._open(request, timeout=self.settings.timeout)) as response:
                for raw_line in response:
                    if token:token.check()
                    line = raw_line.decode("utf-8").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        completed = True
                        break
                    chunk = json.loads(data)
                    if chunk.get("error"):
                        raise ModelError("modelFailed")
                    actual_model = chunk.get("model") or actual_model
                    usage = chunk.get("usage") or usage
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        fragments = delta.get('tool_calls') or []
                        if not isinstance(fragments, list):
                            raise ValueError('invalid tool fragments')
                        for fragment in fragments:
                            if not isinstance(fragment, dict):
                                raise ValueError('invalid tool fragment')
                            index = fragment['index']
                            if type(index) is not int or not 0 <= index < 64:
                                raise ValueError('invalid tool index')
                            part = tool_fragments.setdefault(index, {'id': '', 'name': '', 'arguments': ''})
                            if fragment.get('type', 'function') != 'function':
                                raise ValueError('unsupported tool type')
                            identity = fragment.get('id')
                            if identity:
                                if part['id'] and part['id'] != identity:
                                    raise ValueError('conflicting tool id')
                                part['id'] = identity
                            function = fragment.get('function') or {}
                            if not isinstance(function, dict):
                                raise ValueError('invalid tool function')
                            part['name'] += function.get('name') or ''
                            part['arguments'] += function.get('arguments') or ''
                            if (len(part['arguments']) > 64000 or len(part['name']) > 64
                                    or len(part['id']) > 256 or sum(len(p['arguments']) for p in tool_fragments.values()) > 256000):
                                raise ValueError('tool call too large')
                        reasoning = delta.get("reasoning_content") or ""
                        if reasoning:
                            thoughts.append(reasoning)
                            on_reasoning(reasoning)
                        content = delta.get("content") or ""
                        if content:
                            pieces.append(content)
                            on_delta(content)
                        finish_reason = choice.get("finish_reason") or finish_reason
        except urllib.error.HTTPError as exc:
            raise ModelError("modelHTTP", status=exc.code) from exc
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
            if token:token.check()
            raise ModelError("modelDisconnected") from exc
        except (ValueError, KeyError, TypeError) as exc:
            if token:token.check()
            raise ModelError("invalidModelResponse") from exc
        if token:token.check()
        if not completed or (not pieces and not tool_fragments and finish_reason != "length"):
            raise ModelError("incompleteModelStream")
        if finish_reason == 'tool_calls' and not tool_fragments:
            raise ModelError('invalidModelResponse')
        if tool_fragments:
            if not tools or finish_reason != 'tool_calls' or tool_choice == 'none':
                raise ModelError('invalidModelResponse')
            calls = tuple(ToolCall(**tool_fragments[index]) for index in sorted(tool_fragments))
            if any(not call.id or not call.name for call in calls) or len({call.id for call in calls}) != len(calls):
                raise ModelError('invalidModelResponse')
        else:
            calls = ()
        return Completion("".join(pieces), actual_model, usage, finish_reason, "".join(thoughts), calls)


class LocalPreviewModel:
    """Offline transport preview for verifying UI, history, and document plumbing."""

    name = "local-preview"
    supports_tools = False

    def stream(self, messages, options, on_delta, on_reasoning=lambda text: None):
        question = messages[-1]["content"]
        answer = ("**本地連線預覽**\n\n已接收你的訊息：\n\n" + question +
                  "\n\n設定 `DEEPSEEK_API_KEY` 後即可使用面試對話。")
        for offset in range(0, len(answer), 32):
            on_delta(answer[offset:offset + 32])
        return Completion(answer, self.name, finish_reason="stop")
