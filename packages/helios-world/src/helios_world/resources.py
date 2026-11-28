from __future__ import annotations

from typing import Any

from helios_core import canonical_json
from helios_core.mcp_server import McpServer, ResourceNotFound, ResourceRead
from helios_world.store import WorldError, WorldStore
from helios_world.uris import ROOT, branch_uri, claim_uri, commit_uri, evidence_uri, parse_uri, world_uri

SERVER_NAME = "io.github.helios-collective/world"
SERVER_VERSION = "0.1.0"
MIME = {
    "worlds": "application/json",
    "world": "application/vnd.helios.world+json",
    "branch": "application/json",
    "commit": "application/vnd.helios.commit+json",
    "claims": "application/json",
    "claim": "application/vnd.helios.claim+json",
    "evidence": "application/vnd.helios.evidence+json",
}
IMMUTABLE_TTL_MS = 86_400_000
MUTABLE_TTL_MS = 10_000

TEMPLATES = [
    ("claims", f"{ROOT}/{{world}}@{{ref}}/claims", "Claims at a ref", "Every current claim at a branch or commit."),
    ("claim", f"{ROOT}/{{world}}@{{ref}}/claims/{{claim_id}}", "Claim", "One claim, with its version history."),
    ("evidence", f"{ROOT}/{{world}}@{{ref}}/evidence/{{evidence_id}}", "Evidence item", "One evidence item and its source."),
    ("commit", f"{ROOT}/{{world}}/commits/{{commit_id}}", "Commit", "An immutable commit and its patch."),
    ("branch", f"{ROOT}/{{world}}/branches/{{branch}}", "Branch", "A branch and the commit it points at."),
]


class WorldResources:
    def __init__(self, store: WorldStore) -> None:
        self.store = store

    def list_resources(self) -> list[dict[str, Any]]:
        out = [{"uri": ROOT, "name": "worlds", "title": "Worlds", "mimeType": MIME["worlds"]}]
        for meta in self.store.worlds():
            out.append({"uri": world_uri(meta.world), "name": meta.world, "title": meta.title, "mimeType": MIME["world"]})
            for b in self.store.branches(meta.world):
                out.append({"uri": branch_uri(meta.world, b.name), "name": f"{meta.world} · {b.name}", "mimeType": MIME["branch"]})
        return out

    def list_templates(self) -> list[dict[str, Any]]:
        return [{"uriTemplate": t, "name": name, "title": title, "description": desc, "mimeType": MIME[name]}
                for name, t, title, desc in TEMPLATES]

    def read(self, uri: str) -> ResourceRead:
        try:
            doc, kind, immutable, world = self._document(uri)
        except (ValueError, WorldError) as exc:
            raise ResourceNotFound(str(exc)) from exc
        scope = "private"
        if world is not None and self.store.world_meta(world).visibility == "public":
            scope = "public"
        return ResourceRead(
            contents=[{"uri": uri, "mimeType": MIME[kind], "text": canonical_json(doc).decode("utf-8")}],
            ttl_ms=IMMUTABLE_TTL_MS if immutable else MUTABLE_TTL_MS,
            cache_scope=scope,
        )

    def _document(self, uri: str) -> tuple[dict[str, Any], str, bool, str | None]:
        p = parse_uri(uri)
        store = self.store
        if p.kind == "worlds":
            return {"worlds": [m.model_dump(mode="json") | {"uri": world_uri(m.world)} for m in store.worlds()]}, "worlds", False, None
        assert p.world is not None
        world = p.world
        if p.kind == "world":
            return {
                **store.world_meta(world).model_dump(mode="json"),
                "root_commit": store.root_commit(world),
                "branches": [{"name": b.name, "head": b.head, "uri": branch_uri(world, b.name)} for b in store.branches(world)],
            }, "world", False, world
        assert p.ref is not None
        if p.kind == "branch":
            head = store.resolve(world, p.ref)
            if not any(b.name == p.ref for b in store.branches(world)):
                raise ValueError(f"no branch {p.ref!r}")
            return {"world": world, "branch": p.ref, "head": head, "head_uri": commit_uri(world, head)}, "branch", False, world
        commit_id = store.resolve(world, p.ref)
        immutable = p.ref not in {b.name for b in store.branches(world)}
        if p.kind == "commit":
            return store.get_commit(commit_id).model_dump(mode="json"), "commit", True, world
        state = store.state(world, commit_id)
        if p.kind == "claims":
            return {
                "world": world, "ref": p.ref, "commit": commit_id,
                "claims": [{"id": c.id, "version": c.version, "statement": c.statement, "status": c.status,
                            "rq_id": c.rq_id, "evidence": c.evidence, "uri": claim_uri(world, commit_id, c.id),
                            "verification": (v.verdict if (v := state.verification(c.id)) else None),
                            "debate": (d.verdict if (d := state.debate(c.id)) else None),
                            "refined_from_debate": c.refined_from_debate}
                           for c in sorted(state.claims.values(), key=lambda c: c.id)],
            }, "claims", immutable, world
        assert p.item is not None
        if p.kind == "claim":
            claim = state.claims.get(p.item)
            if claim is None:
                raise ValueError(f"no claim {p.item!r} at {p.ref!r}")
            record, debate = state.verification(claim.id), state.debate(claim.id)
            return {
                **claim.model_dump(mode="json"), "commit": commit_id,
                "versions": [v.model_dump(mode="json") for v in state.history.get(claim.id, [])],
                "evidence_uris": [evidence_uri(world, commit_id, e) for e in claim.evidence],
                "verification": record.model_dump(mode="json") if record else None,
                "debate": debate.model_dump(mode="json") if debate else None,
                "debates": [d.model_dump(mode="json") for d in state.debate_history(claim.id)],
            }, "claim", immutable, world
        evidence = state.evidence.get(p.item)
        if evidence is None:
            raise ValueError(f"no evidence {p.item!r} at {p.ref!r}")
        return {**evidence.model_dump(mode="json"), "commit": commit_id}, "evidence", immutable, world


def build_world_server(store: WorldStore) -> McpServer:
    return McpServer(SERVER_NAME, SERVER_VERSION, tools=[], resources=WorldResources(store),
                     title="Helios world model")


__all__ = ["MIME", "SERVER_NAME", "SERVER_VERSION", "WorldResources", "build_world_server"]
