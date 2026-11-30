"""Trazas en JSONL: una línea por evento, un archivo por ejecución (C15)."""
from __future__ import annotations
import json
from datetime import datetime, timezone
from pathlib import Path


class Tracer:
    def __init__(self, traces_dir: Path | None, run_id: str):
        self.run_id = run_id
        self.events: list[dict] = []
        self.path = None
        if traces_dir is not None:
            traces_dir.mkdir(parents=True, exist_ok=True)
            self.path = traces_dir / f'{run_id}.jsonl'

    def emit(self, event: str, **data) -> None:
        record = {'ts': datetime.now(timezone.utc).isoformat(timespec='milliseconds'), 'run_id': self.run_id,
                  'event': event, **data}
        self.events.append(record)
        if self.path:
            with self.path.open('a', encoding='utf-8') as f:
                f.write(json.dumps(record, ensure_ascii=False, default=str) + '\n')
