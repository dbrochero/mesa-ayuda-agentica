"""Contratos Pydantic. La salida del LLM nunca se ejecuta sin validar (C2, C9)."""
from __future__ import annotations
from typing import Any, Literal
from pydantic import BaseModel, Field, model_validator

Accion = Literal['responder', 'pedir_datos', 'escalar', 'derivar']
Prioridad = Literal['alta', 'media', 'baja']


class Ticket(BaseModel):
    ticket_id: str = Field(pattern=r'^TCK-\d{4}$')
    cliente_id: str = Field(pattern=r'^CLI-\d{3}$')
    remitente: str
    asunto: str = Field(min_length=1, max_length=200)
    mensaje: str = Field(min_length=3, max_length=5000)


class IssuePropuesto(BaseModel):
    titulo: str = Field(min_length=8, max_length=120)
    cuerpo: str = Field(min_length=20, max_length=4000)
    prioridad: Prioridad
    etiquetas: list[str] = Field(default_factory=lambda: ['soporte'])


class PropuestaAccion(BaseModel):
    """Lo que el agente le propone a la persona. Nada se ejecuta hasta que se aprueba."""
    accion: Accion
    prioridad: Prioridad
    respuesta_cliente: str = Field(min_length=20, max_length=4000)
    justificacion: str = Field(min_length=10, max_length=800)
    fuentes: list[str] = Field(default_factory=list)
    issue: IssuePropuesto | None = None
    issue_existente: str | None = None  # URL de un issue abierto que ya cubre el incidente

    @model_validator(mode='after')
    def issue_solo_si_escala(self):
        if self.accion == 'escalar' and self.issue is None and not self.issue_existente:
            raise ValueError('Escalar requiere un issue propuesto o uno existente')
        if self.accion != 'escalar' and self.issue is not None:
            raise ValueError('Solo la acción escalar puede incluir un issue')
        if self.accion == 'responder' and not self.fuentes:
            raise ValueError('Responder requiere al menos una fuente de la KB')
        return self


class AgentDecision(BaseModel):
    """El modelo propone llamar a una tool o terminar con una propuesta."""
    action: Literal['tool_call', 'finish']
    tool_name: str | None = None
    tool_args: dict[str, Any] = Field(default_factory=dict)
    explanation: str = Field(default='', max_length=400)
    propuesta: PropuestaAccion | None = None

    @model_validator(mode='after')
    def contrato(self):
        if self.action == 'tool_call' and not self.tool_name:
            raise ValueError('tool_call necesita tool_name')
        if self.action == 'finish' and self.propuesta is None:
            raise ValueError('finish necesita una propuesta')
        return self


class RevisionHumana(BaseModel):
    decision: Literal['aprobar', 'editar', 'rechazar']
    respuesta_editada: str | None = None
    issue_editado: IssuePropuesto | None = None
    comentario: str = ''
    revisor: str = 'agente-soporte'

    @model_validator(mode='after')
    def editar_requiere_cambios(self):
        if self.decision == 'editar' and not (self.respuesta_editada or self.issue_editado):
            raise ValueError('Editar requiere una respuesta o un issue modificado')
        return self


# --- Argumentos de cada tool ---
class BuscarKbArgs(BaseModel):
    consulta: str = Field(min_length=3, max_length=400)
    limite: int = Field(default=3, ge=1, le=5)


class ConsultarClienteArgs(BaseModel):
    cliente_id: str = Field(pattern=r'^CLI-\d{3}$')


class ClasificarPrioridadArgs(BaseModel):
    descripcion: str = Field(min_length=8, max_length=5000)
    usuarios_afectados: int | None = Field(default=None, ge=0)


class BuscarIssuesArgs(BaseModel):
    consulta: str = Field(min_length=3, max_length=200)
