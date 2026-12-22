"""What every enricher fork keeps in its job folder: the records asked for and the fields requested.

`meta.json` holds the record ids and the field requests; each enum's allowed values go to `values_<field>.txt`
(one per line), the same file the pileorder job reads, so both forks check answers against one list.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from connector_kit.core import ConfigError, FieldRequest, Flag, ValueList

META = "meta.json"

OTHER = Flag.OTHER
NOT_IN_LIST = Flag.NOT_IN_LIST
INVALID = Flag.INVALID
MODEL_FLAG = Flag.MODEL_FLAG
FLAGS = Flag.ALL

DEFAULT_ESCAPE = "Other"

_FIELD_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_RESERVED = frozenset({"id", "source", "needs_review", "status"})


@dataclass(frozen=True)
class JobMeta:
    source: str
    ids: tuple[str, ...]
    requests: tuple[FieldRequest, ...]


def values_file(field: str) -> str:
    return f"values_{field}.txt"


def escape_of(request: FieldRequest) -> str:
    return request.escape or DEFAULT_ESCAPE


def check_requests(requests: Sequence[FieldRequest]) -> None:
    if not requests:
        raise ConfigError("no fields requested")
    names = [r.name for r in requests]
    for r in requests:
        if not _FIELD_NAME.match(r.name) or r.name in _RESERVED:
            raise ConfigError(
                f"field '{r.name}': use lowercase letters, digits and underscores, starting with a letter "
                f"(not {', '.join(sorted(_RESERVED))})"
            )
        if names.count(r.name) > 1:
            raise ConfigError(f"field '{r.name}' is requested twice")
        if r.kind == "enum":
            if r.values is None or not r.values.values:
                raise ConfigError(f"field '{r.name}': an enum needs a non-empty value list")
            bad = [v for v in r.values.values if not v.strip() or "\n" in v or v.lstrip().startswith("#")]
            if bad:
                raise ConfigError(f"field '{r.name}': values must be one line each, not empty, not starting with '#'")
            if escape_of(r) in r.values.values:
                raise ConfigError(f"field '{r.name}': the escape value '{escape_of(r)}' is in the value list")


def write_meta(job_dir: Path, source: str, ids: Sequence[str], requests: Sequence[FieldRequest]) -> None:
    check_requests(requests)
    job_dir.mkdir(parents=True, exist_ok=True)
    fields = []
    for r in requests:
        data: dict[str, Any] = asdict(r)
        data.pop("values")
        if r.values is not None:
            _write_if_changed(job_dir / values_file(r.name), "\n".join(r.values.values) + "\n")
            data["values_source"] = r.values.source
        fields.append(data)
    doc = {"source": source, "ids": list(ids), "fields": fields}
    _write_if_changed(job_dir / META, json.dumps(doc, indent=2, ensure_ascii=False) + "\n")


def read_meta(job_dir: Path) -> JobMeta:
    path = job_dir / META
    if not path.is_file():
        raise ConfigError(f"{job_dir}: not a prepared job (no {META}); build it first")
    doc = json.loads(path.read_text(encoding="utf-8"))
    requests = []
    for data in doc["fields"]:
        source = data.pop("values_source", None)
        request = FieldRequest(**data)
        if source is not None:
            lines = (job_dir / values_file(request.name)).read_text(encoding="utf-8").splitlines()
            request = replace(request, values=ValueList(tuple(v for v in lines if v), source))
        requests.append(request)
    return JobMeta(doc["source"], tuple(doc["ids"]), tuple(requests))


def _write_if_changed(path: Path, text: str) -> None:
    """Leave an unchanged file alone, so its time stamp keeps saying when the content last changed."""
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return
    path.write_text(text, encoding="utf-8")
