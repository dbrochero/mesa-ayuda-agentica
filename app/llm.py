"""Proveedores de decisión del agente detrás de una misma interfaz (C3-C4).

- `reglas`: política determinística, sin LLM ni API key. Es el modo didáctico y la línea base de evaluación.
- `gemini`: Gemini con salida JSON validada por Pydantic.
- `ollama`: modelo local con el mismo contrato.

Como en el laboratorio de la clase 12, no se usa function calling nativo: el modelo devuelve un
`AgentDecision` en JSON y la aplicación decide si la tool está permitida y la ejecuta.
"""
from __future__ import annotations
import logging
import time
from dataclasses import dataclass, field
from typing import Protocol
import httpx
from pydantic import ValidationError
from .contracts import AgentDecision

log = logging.getLogger(__name__)

@dataclass
class LLMResult:
    decision: AgentDecision
    raw: str = ''
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    intentos: int = 1


class DecisionProvider(Protocol):
    name: str
    def decide(self, system: str, user: str, state: dict) -> LLMResult: ...


class LLMOutputError(RuntimeError):
    pass


def _parse(raw: str) -> AgentDecision:
    texto = raw.strip()
    if texto.startswith('```'):
        texto = texto.strip('`').removeprefix('json').strip()
    return AgentDecision.model_validate_json(texto)


@dataclass
class _JsonLLM:
    """Pide JSON, valida con Pydantic y, si falla, reintenta una vez mostrando el error al modelo."""
    max_intentos: int = 2

    def _call(self, system: str, user: str) -> tuple[str, int, int]:
        raise NotImplementedError

    def decide(self, system: str, user: str, state: dict) -> LLMResult:
        inicio, tokens_in, tokens_out, error = time.perf_counter(), 0, 0, ''
        for intento in range(1, self.max_intentos + 1):
            prompt = user if not error else (f'{user}\n\nTu respuesta anterior no respetó el contrato: {error}\n'
                                             'Devolvé solo un JSON válido de AgentDecision.')
            raw, t_in, t_out = self._call(system, prompt)
            tokens_in, tokens_out = tokens_in + t_in, tokens_out + t_out
            try:
                return LLMResult(_parse(raw), raw, tokens_in, tokens_out,
                                 round((time.perf_counter() - inicio) * 1000), intento)
            except (ValidationError, ValueError) as exc:
                error = str(exc)[:500]
        raise LLMOutputError(f'Salida inválida del modelo tras {self.max_intentos} intentos: {error}')


@dataclass
class GeminiProvider(_JsonLLM):
    api_key: str = ''
    model: str = 'gemini-3.1-flash-lite'
    name: str = 'gemini'
    _client: object = field(default=None, repr=False)

    reintentos_red: int = 3  # para 429 (cuota) y 5xx: espera exponencial 2s, 4s, 8s

    def _call(self, system: str, user: str) -> tuple[str, int, int]:
        from google import genai
        from google.genai import errors, types
        if self._client is None:
            self._client = genai.Client(api_key=self.api_key)
        config = types.GenerateContentConfig(system_instruction=system, temperature=0.1,
                                             response_mime_type='application/json')
        for intento in range(self.reintentos_red + 1):
            try:
                resp = self._client.models.generate_content(model=self.model, contents=user, config=config)
                break
            except errors.APIError as exc:
                transitorio = exc.code == 429 or (exc.code or 0) >= 500
                if not transitorio or intento == self.reintentos_red:
                    raise
                log.warning('Gemini respondió %s; reintento en %ss', exc.code, 2 ** (intento + 1))
                time.sleep(2 ** (intento + 1))
        uso = resp.usage_metadata
        return (resp.text or '', getattr(uso, 'prompt_token_count', 0) or 0,
                getattr(uso, 'candidates_token_count', 0) or 0)


@dataclass
class OllamaProvider(_JsonLLM):
    model: str = 'qwen3:8b'
    base_url: str = 'http://localhost:11434'
    name: str = 'ollama'

    def _call(self, system: str, user: str) -> tuple[str, int, int]:
        resp = httpx.post(f'{self.base_url}/api/chat', timeout=120, json={
            'model': self.model, 'stream': False, 'format': AgentDecision.model_json_schema(),
            'options': {'temperature': 0.1},
            'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]})
        resp.raise_for_status()
        data = resp.json()
        return data['message']['content'], data.get('prompt_eval_count', 0), data.get('eval_count', 0)


def get_provider(settings, estricto: bool = False) -> DecisionProvider:
    """Devuelve el proveedor configurado en LLM_PROVIDER.

    Sin GEMINI_API_KEY, `gemini` cae a la política por reglas para que el proyecto corra sin credenciales.
    Con `estricto=True` (evaluación) la falta de clave es un error: no se compara reglas contra reglas.
    """
    if settings.llm_provider == 'gemini':
        if settings.gemini_api_key:
            return GeminiProvider(api_key=settings.gemini_api_key, model=settings.gemini_model)
        if estricto:
            raise RuntimeError('LLM_PROVIDER=gemini requiere GEMINI_API_KEY en el entorno o en .env')
        log.warning('LLM_PROVIDER=gemini sin GEMINI_API_KEY: se usa la política por reglas')
    elif settings.llm_provider == 'ollama':
        return OllamaProvider(model=settings.ollama_model, base_url=settings.ollama_base_url)
    from .policy import ReglasProvider
    return ReglasProvider()
