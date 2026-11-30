"""Registry de tools (C9): schema, validación de argumentos, allowlist y manejo de errores."""
from __future__ import annotations
import time
from dataclasses import dataclass
from typing import Any, Callable, Literal
from pydantic import BaseModel, ValidationError


@dataclass
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    fn: Callable[[BaseModel], Any]
    efecto: Literal['lectura', 'escritura'] = 'lectura'


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, ToolSpec] = {}

    def register(self, tool: ToolSpec) -> None:
        if tool.name in self._tools:
            raise ValueError(f'Tool duplicada: {tool.name}')
        self._tools[tool.name] = tool

    def describe(self, names: list[str]) -> list[dict]:
        return [{'name': t.name, 'description': t.description,
                 'args_schema': t.args_model.model_json_schema()} for n in names if (t := self._tools.get(n))]

    def execute(self, name: str, args: dict, allowed: list[str]) -> dict:
        """Nunca lanza: devuelve ok/error para que el agente observe el resultado y decida."""
        inicio = time.perf_counter()
        if name not in allowed or name not in self._tools:
            return {'ok': False, 'error': f'Tool no permitida: {name}', 'latency_ms': 0}
        tool = self._tools[name]
        if tool.efecto != 'lectura':
            return {'ok': False, 'error': f'{name} modifica datos: solo se ejecuta después de la aprobación humana',
                    'latency_ms': 0}
        try:
            parsed = tool.args_model.model_validate(args)
        except ValidationError as exc:
            return {'ok': False, 'error': f'Argumentos inválidos: {exc.errors()[0]["msg"]}', 'latency_ms': 0}
        try:
            output = tool.fn(parsed)
            return {'ok': True, 'output': output, 'latency_ms': round((time.perf_counter() - inicio) * 1000)}
        except Exception as exc:  # la falla de una tool es una observación, no un crash del agente
            return {'ok': False, 'error': f'{type(exc).__name__}: {exc}',
                    'latency_ms': round((time.perf_counter() - inicio) * 1000)}
