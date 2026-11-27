from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict

from helios_core import canonical_json, new_id
from helios_prov import utcnow


class GrantError(Exception):
    ...


class ToolsetGrant(BaseModel):
    model_config = ConfigDict(frozen=True)

    grant_id: str
    tenant_id: str
    run_id: str
    tools: dict[str, str]
    resources: dict[str, list[str]] = {}
    issued_at: datetime
    expires_at: datetime
    signature: str = ""

    def signing_bytes(self) -> bytes:
        return canonical_json(self.model_dump(mode="json", exclude={"signature"}))


class GrantSigner:
    def __init__(self, secret: bytes | None = None) -> None:
        env = os.environ.get("HELIOS_GRANT_SECRET", "")
        self._secret = secret or env.encode("utf-8") or secrets.token_bytes(32)

    def _sign(self, grant: ToolsetGrant) -> str:
        return "hmac-sha256:" + hmac.new(self._secret, grant.signing_bytes(), hashlib.sha256).hexdigest()

    def mint(self, *, tenant_id: str, run_id: str, tools: dict[str, str], ttl: timedelta,
             resources: dict[str, list[str]] | None = None) -> ToolsetGrant:
        now = utcnow()
        grant = ToolsetGrant(grant_id=new_id("grt"), tenant_id=tenant_id, run_id=run_id, tools=dict(tools),
                             resources={k: list(v) for k, v in (resources or {}).items()},
                             issued_at=now, expires_at=now + ttl)
        return grant.model_copy(update={"signature": self._sign(grant)})

    def verify(self, grant: ToolsetGrant, *, now: datetime | None = None) -> None:
        if not hmac.compare_digest(grant.signature, self._sign(grant)):
            raise GrantError("grant signature is invalid")
        if (now or utcnow()) >= grant.expires_at:
            raise GrantError("grant has expired")
