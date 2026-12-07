"""Proveedores de decisión sin red: selección por configuración, parseo y reintentos de Gemini."""
from dataclasses import replace
from types import SimpleNamespace
import pytest
from google.genai import errors
from app.llm import GeminiProvider, LLMOutputError, get_provider
from app.policy import ReglasProvider

FINISH = ('{"action": "finish", "propuesta": {"accion": "pedir_datos", "prioridad": "media", '
          '"respuesta_cliente": "Hola, ¿qué mensaje de error ves exactamente?", "justificacion": "Faltan datos"}}')


class FakeModels:
    def __init__(self, respuestas):
        self.respuestas, self.llamadas = list(respuestas), 0

    def generate_content(self, **kwargs):
        self.llamadas += 1
        r = self.respuestas.pop(0)
        if isinstance(r, Exception):
            raise r
        return SimpleNamespace(text=r, usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=5))


def _gemini(respuestas, monkeypatch):
    monkeypatch.setattr('app.llm.time.sleep', lambda s: None)
    models = FakeModels(respuestas)
    return GeminiProvider(api_key='x', _client=SimpleNamespace(models=models)), models


def test_sin_clave_gemini_cae_a_reglas(test_settings):
    cfg = replace(test_settings, llm_provider='gemini', gemini_api_key='')
    assert isinstance(get_provider(cfg), ReglasProvider)
    with pytest.raises(RuntimeError):
        get_provider(cfg, estricto=True)


def test_con_clave_usa_gemini(test_settings):
    cfg = replace(test_settings, llm_provider='gemini', gemini_api_key='x', gemini_model='m')
    p = get_provider(cfg)
    assert isinstance(p, GeminiProvider) and p.model == 'm'


def test_gemini_valida_json_y_reintenta_si_rompe_el_contrato(monkeypatch):
    prov, models = _gemini(['{"action": "finish"}', '```json\n' + FINISH + '\n```'], monkeypatch)
    res = prov.decide('sys', 'user', {})
    assert res.decision.propuesta.accion == 'pedir_datos' and res.intentos == 2
    assert res.input_tokens == 20 and models.llamadas == 2


def test_gemini_salida_invalida_persistente_es_error(monkeypatch):
    prov, _ = _gemini(['no es json', 'tampoco'], monkeypatch)
    with pytest.raises(LLMOutputError):
        prov.decide('sys', 'user', {})


def test_gemini_reintenta_cuota_agotada(monkeypatch):
    prov, models = _gemini([errors.ClientError(429, {}), FINISH], monkeypatch)
    assert prov.decide('sys', 'user', {}).decision.action == 'finish' and models.llamadas == 2


def test_gemini_no_reintenta_errores_del_cliente(monkeypatch):
    prov, models = _gemini([errors.ClientError(400, {})], monkeypatch)
    with pytest.raises(errors.ClientError):
        prov.decide('sys', 'user', {})
    assert models.llamadas == 1
