"""Bounded retries, model failover, and per-attempt diagnostics."""

from dataclasses import asdict, replace
import time

from ..domain import GenerationOptions, ModelError, timestamp
from .models import ModelCatalog
from .cancellation import current_token, TaskCancelled


class GenerationRunner:
    def __init__(self, catalog: ModelCatalog, record: dict, emit, persist):
        self.catalog, self.record, self.emit, self.persist = catalog, record, emit, persist

    @staticmethod
    def retryable(error: ModelError) -> bool:
        return (error.code in {"modelDisconnected", "incompleteModelStream", "modelFailed"}
                or error.code == "modelHTTP" and error.params.get("status", 0) in {408, 429, 500, 502, 503, 504})

    def can_use_tools(self, messages, options):
        primary = self.catalog.select(options.model)
        if any(isinstance(m['content'], list) and any(p.get('type') == 'image_url' for p in m['content']) for m in messages):
            primary = next((c for c in [primary, *self.catalog.alternatives(primary)]
                            if getattr(c, 'supports_images', False)), primary)
        return bool(getattr(primary, 'supports_tools', False))

    def generate(self, messages: list[dict], options: GenerationOptions, *, purpose="answer", visible=True, tools=(), tool_choice=None):
        token = current_token.get()
        if token:token.check()
        primary = self.catalog.select(options.model)
        clients = [primary, *self.catalog.alternatives(primary)]
        images=any(isinstance(m['content'],list) and any(p.get('type')=='image_url' for p in m['content']) for m in messages)
        if images:
            from ..domain import UserError
            clients=[client for client in clients if getattr(client,'supports_images',False)]
            if not clients:raise UserError('imageModelUnsupported')
            if clients[0] is not primary:self.emit('status',code='modelFailover',params={'model':clients[0].name})
        if tools or any(m.get('tool_calls') or m['role'] == 'tool' for m in messages):
            clients = [client for client in clients if getattr(client, 'supports_tools', False)]
            if not clients:
                raise ModelError('modelFailed', reason='toolsUnsupported')
        last_error = None
        for client_index, client in enumerate(clients):
            if client_index:
                if last_error is not None and not self.retryable(last_error):
                    break
                self.emit("status", code="modelFailover", params={"model": client.name})
            current = options
            for attempt in range(1, 3):
                if attempt > 1:
                    self.emit("status", code="retryModel", params={"attempt": attempt, "model": client.name})
                if visible and (attempt > 1 or client_index):
                    self.emit("reset")
                call = {"number": len(self.record["calls"]) + 1, "purpose": purpose,
                        "requested_model": client.name, "options": asdict(current),
                        "messages": messages, "started_at": timestamp(), "status": "running"}
                self.record["calls"].append(call)
                if tools:
                    call['tools'] = [asdict(tool) for tool in tools]
                if tool_choice is not None:
                    call['tool_choice'] = tool_choice
                self.persist()
                started = time.perf_counter()
                answer_parts, reasoning_parts = [], []
                def delta(text):
                    answer_parts.append(text)
                    if visible:
                        self.emit("delta", text=text)
                def reasoning(text):
                    reasoning_parts.append(text)
                    if visible:
                        self.emit("reasoning", text=text)
                try:
                    if token:token.check()
                    stream_options = {'tools': tools}
                    if tool_choice is not None:
                        stream_options['tool_choice'] = tool_choice
                    result = (client.stream(messages, current, delta, reasoning, **stream_options) if tools
                              else client.stream(messages, current, delta, reasoning))
                    if token:token.check()
                    if result.tool_calls and not tools:
                        raise ModelError('invalidModelResponse')
                    call.update(status="completed", actual_model=result.model, response=result.text,
                                reasoning=result.reasoning, usage=result.usage, finish_reason=result.finish_reason)
                    if result.tool_calls:
                        call['tool_calls'] = [asdict(tool_call) for tool_call in result.tool_calls]
                    if purpose == "answer" and result.finish_reason == "length" and attempt == 1 and current.max_tokens < 32768 and not current.json_output:
                        current = replace(current, max_tokens=min(32768, max(current.max_tokens * 2, 8192)))
                        self.emit("status", code="extendOutput")
                        continue
                    if not result.text and not result.tool_calls:
                        raise ModelError("incompleteModelStream")
                    return result
                except TaskCancelled:
                    call.update(status='stopped',response=''.join(answer_parts),reasoning=''.join(reasoning_parts))
                    raise
                except ModelError as error:
                    call.update(status="error", error=error.code, error_params=error.params,
                                response="".join(answer_parts), reasoning="".join(reasoning_parts))
                    last_error = error
                    if not self.retryable(error):
                        raise
                finally:
                    call["seconds"] = round(time.perf_counter() - started, 3)
                    self.persist()
        raise last_error or ModelError("modelFailed")


def sum_usage(calls: list[dict]) -> dict:
    totals = {}
    for call in calls:
        for key, value in call.get("usage", {}).items():
            if isinstance(value, (int, float)):
                totals[key] = totals.get(key, 0) + value
    return totals
