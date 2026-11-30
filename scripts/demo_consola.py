"""Recorrido principal desde consola: ticket → agente → revisión humana → ejecución.

Uso:  python -m scripts.demo_consola TCK-1001
"""
from __future__ import annotations
import json
import sys
from app.service import MesaAyuda


def main(ticket_id: str) -> None:
    mesa = MesaAyuda.crear()
    print(f'Proveedor: {mesa.provider.name} · GitHub simulado: {mesa.github.mock}\n')
    st = mesa.procesar(ticket_id)
    for o in st['observaciones']:
        estado = 'ok' if o['resultado']['ok'] else f"error: {o['resultado']['error']}"
        print(f"  tool {o['tool']}({json.dumps(o['args'], ensure_ascii=False)[:80]}) -> {estado}")
    p = st['propuesta']
    print(f"\nPROPUESTA: {p['accion']} · prioridad {p['prioridad']} · fuentes {p['fuentes']}")
    print(f"Justificación: {p['justificacion']}\n\n{p['respuesta_cliente']}\n")
    if p.get('issue'):
        print(f"Issue propuesto: {p['issue']['titulo']}\n")
    decision = input('¿Aprobar (a), editar (e) o rechazar (r)? ').strip().lower()[:1]
    if decision == 'e':
        rev = {'decision': 'editar', 'respuesta_editada': input('Nueva respuesta: ')}
    else:
        rev = {'decision': {'a': 'aprobar', 'r': 'rechazar'}.get(decision, 'rechazar')}
    final = mesa.revisar(st['run_id'], rev)
    print(json.dumps(final['resultado'], ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'TCK-1001')
