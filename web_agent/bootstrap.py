"""Composition root: the only place that wires services to concrete adapters."""

from dataclasses import dataclass, replace

from .application.chat import ChatService
from .application.sessions import SessionService
from .application.materials import MaterialsService
from .application.models import ModelCatalog
from .application.input_preparation import InputPreparation
from .application.agent_loop import AgentLoop
from .application.calculator import register_calculator
from .application.file_search import register_file_search
from .application.tools import ToolExecutor, ToolRegistry
from .application.web_search import SearchWorkflow, register_web_search
from .infrastructure.web_search import TavilySearch
from .config import Settings
from .infrastructure.documents import DocumentLibrary
from .infrastructure.retrieval.embeddings import configured_embedder
from .infrastructure.models import DeepSeekModel, LocalPreviewModel
from .infrastructure.runs import FileRuns
from .infrastructure.sessions import SQLiteSessions
from .infrastructure.notes import FileNotes
from .infrastructure.custom_skills import PersonalSkills
from .config import PROJECT_ROOT


@dataclass(frozen=True)
class Application:
    settings: Settings
    chat: ChatService
    sessions: SessionService
    runs: FileRuns
    model_name: str
    models: ModelCatalog
    skills: PersonalSkills


def create_application(settings: Settings, *, model=None, embedder=None, personal_skills=False, tool_registry=None, search_adapter=None) -> Application:
    sessions = SQLiteSessions(settings.data_dir / "sessions.sqlite3")
    documents = DocumentLibrary(settings.data_dir / "documents", embedder=embedder if embedder is not None else
                                configured_embedder(settings.embedding_backend, settings.embedding_model))
    runs = FileRuns(settings.data_dir / "runs")
    if model is not None:
        clients, default = {model.name: model}, model.name
    elif settings.api_key:
        clients = {name: DeepSeekModel(replace(settings, model=name))
                   for name in dict.fromkeys([settings.model, "deepseek-flash", "deepseek-v4-pro"])}
        default = settings.model
    else:
        model = LocalPreviewModel()
        clients, default = {model.name: model}, model.name
    catalog = ModelCatalog(clients, default)
    skills = PersonalSkills(PROJECT_ROOT / "skills", settings.data_dir / "skills" if personal_skills else None)
    materials = MaterialsService(documents, FileNotes(settings.data_dir / "notes"), settings.context_chars)
    registry = tool_registry if tool_registry is not None else ToolRegistry()
    register_calculator(registry)
    register_file_search(registry)
    search_configured = search_adapter is not None or bool(settings.search_api_key)
    if search_configured and 'web_search' not in {tool.name for tool in registry.definitions()}:
        register_web_search(registry, search_adapter if search_adapter is not None else TavilySearch(settings.search_api_key))
    loop = AgentLoop(ToolExecutor(registry), max_rounds=4, max_calls=8, tool_limits={'web_search': 2})
    workflow = SearchWorkflow(loop, configured=search_configured)
    from .application.tasks import TaskManager
    chat=ChatService(sessions, documents, catalog, materials, runs, settings.system_prompt, settings.context_chars, skills,
                     input_preparation=InputPreparation(documents, materials),
                     agent_loop=workflow)
    chat.tasks=TaskManager(settings.data_dir/'tasks',chat)
    return Application(settings, chat, SessionService(sessions, documents, skills), runs, default, catalog, skills)
