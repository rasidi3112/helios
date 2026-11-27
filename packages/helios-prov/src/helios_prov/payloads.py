from __future__ import annotations

import os
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Protocol

from helios_core import canonical_json, content_hash

from helios_prov.models import EntityRef

_REF = re.compile(r"sha256:[0-9a-f]{64}")


class PayloadCorrupted(Exception):
    ...


class PayloadStore(Protocol):
    def put(self, data: bytes) -> str: ...

    def get(self, ref: str) -> bytes: ...

    def verify(self, ref: str) -> bool: ...


def put_json(store: PayloadStore, value: Any) -> str:
    return store.put(canonical_json(value))


def payload_ref(ref: str, role: str, media_type: str = "application/json") -> EntityRef:
    return EntityRef(uri=f"payload:{ref}", hash=ref, role=role, media_type=media_type)


def _check(ref: str) -> str:
    if not _REF.fullmatch(ref):
        raise ValueError(f"not a payload reference: {ref!r}")
    return ref


class InMemoryPayloadStore:
    def __init__(self) -> None:
        self._data: dict[str, bytes] = {}
        self._lock = threading.Lock()

    def put(self, data: bytes) -> str:
        ref = content_hash(data)
        with self._lock:
            self._data.setdefault(ref, bytes(data))
        return ref

    def get(self, ref: str) -> bytes:
        data = self._data[_check(ref)]
        if content_hash(data) != ref:
            raise PayloadCorrupted(ref)
        return data

    def verify(self, ref: str) -> bool:
        try:
            self.get(ref)
        except (KeyError, PayloadCorrupted, ValueError):
            return False
        return True


class FilesystemPayloadStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, ref: str) -> Path:
        algo, hexdigest = _check(ref).split(":", 1)
        return self.root / algo / hexdigest[:2] / hexdigest[2:4] / hexdigest

    def put(self, data: bytes) -> str:
        ref = content_hash(data)
        path = self.path_for(ref)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
            tmp.write_bytes(data)
            os.replace(tmp, path)
        return ref

    def get(self, ref: str) -> bytes:
        data = self.path_for(ref).read_bytes()
        if content_hash(data) != ref:
            raise PayloadCorrupted(ref)
        return data

    def verify(self, ref: str) -> bool:
        try:
            self.get(ref)
        except (FileNotFoundError, PayloadCorrupted, ValueError):
            return False
        return True
