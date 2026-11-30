"""Carga de skills desde skills/<nombre>/ (C10): manifiesto, instrucciones, recursos y ejemplos."""
from __future__ import annotations
import json
from dataclasses import dataclass
from pathlib import Path
import yaml

SKILLS_ROOT = Path(__file__).resolve().parents[1] / 'skills'
SKILLS_PERMITIDAS = {'politica-soporte'}


@dataclass
class Skill:
    name: str
    version: str
    instructions: str
    resources: dict[str, str]
    examples: list[dict]
    allowed_tools: list[str]

    def context(self) -> str:
        partes = [f'SKILL: {self.name} v{self.version}', self.instructions]
        partes += [f'RECURSO ({nombre}):\n{texto}' for nombre, texto in self.resources.items()]
        partes.append('EJEMPLOS (orientativos):\n' + json.dumps(self.examples, ensure_ascii=False))
        return '\n\n'.join(partes)


def _ruta_segura(carpeta: Path, nombre: str) -> Path:
    ruta = (carpeta / nombre).resolve()
    if not ruta.is_relative_to(carpeta.resolve()):
        raise ValueError('Ruta fuera de la carpeta de la skill')
    return ruta


def load_skill(name: str = 'politica-soporte') -> Skill:
    if name not in SKILLS_PERMITIDAS:
        raise ValueError(f'Skill no permitida: {name}')
    carpeta = SKILLS_ROOT / name
    spec = yaml.safe_load((carpeta / 'skill.yaml').read_text(encoding='utf-8'))
    leer = lambda n: _ruta_segura(carpeta, n).read_text(encoding='utf-8')
    return Skill(spec['name'], spec['version'], leer(spec['instructions_file']),
                 {r: leer(r) for r in spec['resources']}, json.loads(leer(spec['examples_file'])),
                 spec['allowed_tools'])
