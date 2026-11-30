from dataclasses import replace
import pytest
from app.config import settings
from app.service import MesaAyuda


@pytest.fixture
def test_settings(tmp_path):
    return replace(settings, llm_provider='reglas', embeddings_provider='local', min_score_kb=0.22,
                   github_token='', github_repo='', db_path=tmp_path / 'mesa.db',
                   checkpoints_path=tmp_path / 'checkpoints.db', qdrant_path=tmp_path / 'qdrant',
                   traces_dir=tmp_path / 'traces')


@pytest.fixture
def mesa(test_settings):
    m = MesaAyuda.crear(test_settings)
    yield m
    m.retriever.client.close()
