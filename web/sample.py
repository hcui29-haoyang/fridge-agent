"""The sample receipt: one real agent run, recorded once and replayed with no AI call.

Judges, red-teamers and visitors without a receipt can see a full plan for free.
scripts/record_sample.py records it (paid, one run); the website's "Try a sample
receipt" button loads it. The saved run keeps its USDA matches; every date is
recomputed from today when it is loaded, so the sample never goes stale.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import date
from pathlib import Path

from agent.run import AgentResult

SAMPLE_PATH = Path(__file__).resolve().parents[1] / "data" / "sample_result.json"
DATE_FIELDS = ("bought", "printed_date")


def save(result: AgentResult, recorded_on: date, path: Path | None = None) -> Path:
    path = path or SAMPLE_PATH
    data = dataclasses.asdict(result)
    data["recorded_on"] = recorded_on.isoformat()
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str) + "\n",
                    encoding="utf-8")
    return path


def available(path: Path | None = None) -> bool:
    return (path or SAMPLE_PATH).is_file()


def load(path: Path | None = None) -> tuple[AgentResult, date] | None:
    """The recorded run and the day it was recorded, or None if there is no sample."""
    path = path or SAMPLE_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        recorded_on = date.fromisoformat(data.pop("recorded_on"))
        for key in DATE_FIELDS:
            data[key] = date.fromisoformat(data[key]) if data.get(key) else None
        fields = {field.name for field in dataclasses.fields(AgentResult)}
        return AgentResult(**{key: value for key, value in data.items() if key in fields}), \
            recorded_on
    except (OSError, ValueError, KeyError, TypeError):
        return None
