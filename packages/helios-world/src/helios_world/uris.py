from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote, unquote

ROOT = "helios://worlds"
_HEX = re.compile(r"^[0-9a-f]{12,64}$")


def ref_segment(ref: str) -> str:
    if ref.startswith("sha256:"):
        return ref.split(":", 1)[1]
    return quote(ref, safe="")


def world_uri(world: str) -> str:
    return f"{ROOT}/{world}"


def branch_uri(world: str, branch: str) -> str:
    return f"{ROOT}/{world}/branches/{quote(branch, safe='')}"


def commit_uri(world: str, commit_id: str) -> str:
    return f"{ROOT}/{world}/commits/{ref_segment(commit_id)}"


def claims_uri(world: str, ref: str) -> str:
    return f"{ROOT}/{world}@{ref_segment(ref)}/claims"


def claim_uri(world: str, ref: str, claim_id: str) -> str:
    return f"{claims_uri(world, ref)}/{quote(claim_id, safe='')}"


def evidence_uri(world: str, ref: str, evidence_id: str) -> str:
    return f"{ROOT}/{world}@{ref_segment(ref)}/evidence/{quote(evidence_id, safe='')}"


@dataclass(frozen=True)
class ParsedUri:
    kind: str
    world: str | None = None
    ref: str | None = None
    item: str | None = None


def _ref(segment: str) -> str:
    decoded = unquote(segment)
    return f"sha256:{decoded}" if len(decoded) == 64 and _HEX.fullmatch(decoded) else decoded


def parse_uri(uri: str) -> ParsedUri:
    if uri.rstrip("/") == ROOT:
        return ParsedUri("worlds")
    if not uri.startswith(ROOT + "/"):
        raise ValueError(f"not a helios world URI: {uri!r}")
    parts = uri[len(ROOT) + 1:].split("/")
    head = parts[0]
    world, at, ref = head.partition("@")
    if not world:
        raise ValueError(f"missing world in {uri!r}")
    rest = parts[1:]
    if not at:
        if not rest:
            return ParsedUri("world", world)
        if len(rest) == 2 and rest[0] == "branches":
            return ParsedUri("branch", world, ref=unquote(rest[1]))
        if len(rest) == 2 and rest[0] == "commits":
            return ParsedUri("commit", world, ref=_ref(rest[1]))
        raise ValueError(f"unknown world resource: {uri!r}")
    if rest == ["claims"]:
        return ParsedUri("claims", world, ref=_ref(ref))
    if len(rest) == 2 and rest[0] in ("claims", "evidence"):
        return ParsedUri("claim" if rest[0] == "claims" else "evidence", world, ref=_ref(ref), item=unquote(rest[1]))
    raise ValueError(f"unknown world resource: {uri!r}")


def is_hex_prefix(ref: str) -> bool:
    return bool(_HEX.fullmatch(ref))
