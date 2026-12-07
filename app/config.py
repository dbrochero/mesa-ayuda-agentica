"""Configuración leída del entorno (.env). Ningún secreto vive en el código."""
from __future__ import annotations
import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env')


@dataclass(frozen=True)
class Settings:
    llm_provider: str = os.getenv('LLM_PROVIDER', 'reglas')  # reglas | gemini | ollama
    gemini_api_key: str = os.getenv('GEMINI_API_KEY', '')
    gemini_model: str = os.getenv('GEMINI_MODEL', 'gemini-3.1-flash-lite')
    ollama_model: str = os.getenv('OLLAMA_MODEL', 'qwen3:8b')
    ollama_base_url: str = os.getenv('OLLAMA_BASE_URL', 'http://localhost:11434')
    embeddings_provider: str = os.getenv('EMBEDDINGS_PROVIDER', 'local')  # local | gemini
    gemini_embedding_model: str = os.getenv('GEMINI_EMBEDDING_MODEL', 'gemini-embedding-001')
    github_token: str = os.getenv('GITHUB_TOKEN', '')
    github_repo: str = os.getenv('GITHUB_REPO', '')  # owner/repo donde se crean los issues
    langfuse_public_key: str = os.getenv('LANGFUSE_PUBLIC_KEY', '')
    langfuse_secret_key: str = os.getenv('LANGFUSE_SECRET_KEY', '')
    langfuse_host: str = os.getenv('LANGFUSE_HOST', 'https://cloud.langfuse.com')
    langfuse_environment: str = os.getenv('LANGFUSE_ENVIRONMENT', 'desarrollo')
    data_dir: Path = Path(os.getenv('DATA_DIR', ROOT / 'data'))
    db_path: Path = Path(os.getenv('DB_PATH', ROOT / 'var' / 'mesa_ayuda.db'))
    checkpoints_path: Path = Path(os.getenv('CHECKPOINTS_PATH', ROOT / 'var' / 'checkpoints.db'))
    qdrant_path: Path = Path(os.getenv('QDRANT_PATH', ROOT / 'var' / 'qdrant'))
    traces_dir: Path = Path(os.getenv('TRACES_DIR', ROOT / 'var' / 'traces'))
    max_steps: int = int(os.getenv('AGENT_MAX_STEPS', '5'))
    # Umbral de suficiencia del retriever. Depende del embedder: se calibra con evals/.
    min_score_kb: float = float(os.getenv('KB_MIN_SCORE') or
                                (0.6 if os.getenv('EMBEDDINGS_PROVIDER') == 'gemini' else 0.22))

    @property
    def github_mock(self) -> bool:
        return not (self.github_token and self.github_repo)


settings = Settings()
