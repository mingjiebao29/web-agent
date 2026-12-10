"""Project-local configuration. Loading configuration performs no writes."""

from dataclasses import dataclass, field
import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROMPT = "你是通用智能助手。默认使用简体中文，按用户要求调整语言与回答深度。清晰、直接地帮助用户理解问题和完成任务。使用提供的参考材料时标注来源，区分事实、推测和建议。专项能力以当前启用的技能为准；未启用时按通用助手交流。"


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    api_key: str = field(default="", repr=False)
    model: str = "deepseek-flash"
    api_url: str = "https://api.deepseek.com/chat/completions"
    system_prompt: str = DEFAULT_PROMPT
    port: int = 8788
    timeout: float = 120
    context_chars: int = 32000
    search_api_key: str = field(default='', repr=False)
    embedding_backend: str = 'hashing'
    embedding_model: str = 'hash-ngram-v1'

    @classmethod
    def load(cls, project_root: Path = PROJECT_ROOT) -> "Settings":
        values = {}
        env_file = project_root / ".env"
        if env_file.exists():
            for line in env_file.read_text(encoding="utf-8-sig").splitlines():
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                key, separator, value = line.partition("=")
                if separator:
                    values[key.strip()] = value.strip().strip("\"'")
        def get(key, default=""):
            return os.environ.get(key, values.get(key, default)).strip()
        # WEB_AGENT_* is canonical; retain legacy INTERVIEW_* only for existing installations.
        data_dir = Path(get("WEB_AGENT_DATA_DIR", get("INTERVIEW_DATA_DIR", "data")))
        if not data_dir.is_absolute():
            data_dir = project_root / data_dir
        return cls(data_dir=data_dir.resolve(), api_key=get("DEEPSEEK_API_KEY"),
                   model=get("DEEPSEEK_MODEL", "deepseek-flash"),
                   api_url=get("DEEPSEEK_URL", "https://api.deepseek.com/chat/completions"),
                   system_prompt=get("WEB_AGENT_SYSTEM_PROMPT", get("INTERVIEW_SYSTEM_PROMPT", DEFAULT_PROMPT)),
                   port=int(get("WEB_AGENT_PORT", get("INTERVIEW_PORT", "8788"))),
                   search_api_key=get('TAVILY_API_KEY'),
                   embedding_backend=get('WEB_AGENT_EMBEDDING_BACKEND','hashing'),
                   embedding_model=get('WEB_AGENT_EMBEDDING_MODEL',
                       'hash-ngram-v1' if get('WEB_AGENT_EMBEDDING_BACKEND','hashing')=='hashing'
                       else 'intfloat/multilingual-e5-large'))
