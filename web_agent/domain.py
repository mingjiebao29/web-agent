"""Data and boundaries shared by application services and adapters."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import math
import hashlib
import json
from typing import Callable, Protocol
from uuid import uuid4


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class ErrorDetails:
    """Language-neutral error details; presentation adapters choose the wording."""

    def __init__(self, code: str, **params):
        self.code, self.params = code, params
        super().__init__(code)


class UserError(ErrorDetails, ValueError):
    pass


class NotFoundError(ErrorDetails, FileNotFoundError):
    pass


class ConflictError(UserError):
    pass


class ModelError(ErrorDetails, RuntimeError):
    pass


class ToolError(Exception):
    """Safe, structured adapter failure intended for tool consumers."""
    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(message)


@dataclass(frozen=True)
class GenerationOptions:
    temperature: float = 0.3
    top_p: float = 0.9
    max_tokens: int = 8192
    evidence_limit: int = 4
    model: str = "auto"
    thinking: bool = True
    json_output: bool = False
    search_mode: str = 'auto'

    @classmethod
    def parse(cls, value=None) -> "GenerationOptions":
        if value is None:
            value = {}
        if not isinstance(value, dict) or set(value) - set(cls.__dataclass_fields__):
            raise UserError("invalidOptions")
        result = cls(**value)
        for name in ("temperature", "top_p"):
            item = getattr(result, name)
            if type(item) not in (float, int) or not math.isfinite(item):
                raise UserError("invalidOptions")
        if (not 0 <= result.temperature <= 1.5 or not 0 < result.top_p <= 1
                or type(result.max_tokens) is not int or not 100 <= result.max_tokens <= 32768
                or type(result.evidence_limit) is not int or not 1 <= result.evidence_limit <= 8
                or type(result.thinking) is not bool or type(result.json_output) is not bool
                or not isinstance(result.model, str) or result.search_mode not in ('auto', 'on', 'off')):
            raise UserError("optionsOutOfRange")
        return result


def history_digest(turns):
    data=[{key:turn.get(key) for key in ('question','answer','kind','run_id')} for turn in turns]
    return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


@dataclass
class Session:
    id: str = field(default_factory=lambda: uuid4().hex)
    title: str = "新對話"
    title_custom: bool = False
    created_at: str = field(default_factory=timestamp)
    updated_at: str = field(default_factory=timestamp)
    turns: list[dict] = field(default_factory=list)
    document_ids: list[str] = field(default_factory=list)
    pending_document_ids: list[str] = field(default_factory=list)
    skill_id: str = ""
    skill_mode: str = "auto"
    options: dict = field(default_factory=lambda: asdict(GenerationOptions()))

    compaction: dict = field(default_factory=dict)

    def invalidate_compaction(self):
        cache=self.compaction
        count=cache.get('covered') if isinstance(cache,dict) else None
        if (type(count) is not int or not 0<count<=len(self.turns)
                or cache.get('version')!=1 or not isinstance(cache.get('summary'),str)
                or not 0<len(cache.get('summary','').strip())<=2000
                or cache.get('digest')!=history_digest(self.turns[:count])):
            self.compaction={}

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    parameters: dict


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    # Retain raw JSON so malformed arguments can receive a paired error result.
    arguments: str


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    name: str
    value: object = None
    error: dict | None = None


@dataclass(frozen=True)
class Completion:
    text: str
    model: str
    usage: dict = field(default_factory=dict)
    finish_reason: str | None = None
    reasoning: str = ""
    tool_calls: tuple[ToolCall, ...] = ()


class ChatModel(Protocol):
    name: str
    supports_tools: bool

    def stream(self, messages: list[dict], options: GenerationOptions,
               on_delta: Callable[[str], None],
               on_reasoning: Callable[[str], None] = lambda text: None,
               *, tools: tuple[ToolDefinition, ...] = (), tool_choice=None) -> Completion: ...


class SessionStore(Protocol):
    def create(self, session: Session | None = None) -> Session: ...
    def get(self, session_id: str) -> Session: ...
    def save(self, session: Session) -> None: ...
    def delete(self, session_id: str) -> None: ...
    def recent(self) -> list[dict]: ...
    def lock(self, session_id: str): ...


class DocumentStore(Protocol):
    def ingest(self, name: str, data: bytes) -> dict: ...
    def get(self, source_id: str) -> dict: ...
    def search(self, query: str, source_ids: list[str], limit: int) -> list[dict]: ...
    def export(self, source_id: str) -> dict: ...
    def read(self, source_id: str) -> dict: ...
    def image_content(self, source_id: str) -> dict:
        """Read an image as a content block; adapters bound its resolution."""
        ...


class RunStore(Protocol):
    def write(self, record: dict) -> None: ...


class NotesStore(Protocol):
    def get(self, key: str) -> dict | None: ...
    def put(self, key: str, value: dict) -> None: ...


Emit = Callable[..., None]
