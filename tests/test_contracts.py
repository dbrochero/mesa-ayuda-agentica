import pytest
from pydantic import ValidationError
from app.contracts import AgentDecision, PropuestaAccion, RevisionHumana

BASE = dict(prioridad='baja', respuesta_cliente='Hola, esta es una respuesta de prueba.', justificacion='Motivo de prueba')


def test_responder_exige_fuentes():
    with pytest.raises(ValidationError):
        PropuestaAccion(accion='responder', **BASE)


def test_escalar_exige_issue():
    with pytest.raises(ValidationError):
        PropuestaAccion(accion='escalar', **BASE)


def test_issue_solo_al_escalar():
    issue = dict(titulo='Titulo del issue', cuerpo='Cuerpo suficientemente largo', prioridad='alta')
    with pytest.raises(ValidationError):
        PropuestaAccion(accion='derivar', issue=issue, **BASE)


def test_finish_exige_propuesta_y_tool_call_exige_nombre():
    with pytest.raises(ValidationError):
        AgentDecision(action='finish')
    with pytest.raises(ValidationError):
        AgentDecision(action='tool_call')


def test_editar_exige_cambios():
    with pytest.raises(ValidationError):
        RevisionHumana(decision='editar')
