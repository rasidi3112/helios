from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict

from helios_core import new_id
from helios_l10n.invariants import check_segment
from helios_l10n.profile import Locale
from helios_l10n.templates import Addition, Templates, additions_note, sentences
from helios_models import ModelBinding, ModelRequest, ModelRouter
from helios_prov import ActorRef, PayloadStore, ProvenanceLedger, ProvEventDraft, TraceContext, payload_ref, put_json, utcnow

LOCALIZER = "helios-l10n/templates-v1"
ACTOR = ActorRef(kind="system", id="localizer", version="templates-v1")
MODEL_SCHEMA = {
    "type": "object",
    "properties": {"segments": {"type": "array", "items": {
        "type": "object", "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
        "required": ["id", "text"], "additionalProperties": False}}},
    "required": ["segments"], "additionalProperties": False,
}
AUDIENCES = {"farmer": "farmers", "extension_worker": "agricultural extension workers", "program_staff": "program staff",
             "policy_maker": "policy makers", "researcher": "researchers", "student": "students",
             "general": "a general audience"}


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BriefPlace(_Frozen):
    name: str
    local_name: str | None = None
    country: str
    admin_area_id: str
    query: str
    match: str


class BriefClaim(_Frozen):
    id: str
    rq_id: str | None
    statement: str
    citation: str | None = None
    debate: str | None = None
    refined: bool = False
    first_version: int | None = None
    final_version: int | None = None
    first_verdict: str | None = None
    first_open: list[str] = []
    added: str | None = None
    notes: int = 0


class BriefQuestion(_Frozen):
    id: str
    kind: str
    question: str
    status: str
    notes: list[str] = []
    claims: list[str] = []
    places: list[str] = []


class BriefSource(_Frozen):
    kind: Literal["nasa_power", "openalex", "world_bank", "gazetteer", "computation", "other"]
    publisher: str
    attribution: str | None = None


class BriefDoc(_Frozen):
    question: str
    inquiry_id: str
    run_id: str
    world: str
    commit: str
    claims_uri: str
    places: list[BriefPlace]
    questions: list[BriefQuestion]
    claims: list[BriefClaim]
    gaps: list[dict[str, str]] = []
    sources: list[BriefSource] = []
    verifier: str
    debater: str | None = None


@dataclass
class Segment:
    id: str
    source: str
    text: str | None = None
    method: Literal["template", "model", "kept"] = "kept"
    template: str | None = None
    additions: list[Addition] = field(default_factory=list)
    check: dict[str, Any] | None = None

    @property
    def shown(self) -> str:
        return self.text if self.method != "kept" and self.text else f"[EN] {self.source}"

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "source": self.source, "text": self.text, "method": self.method, "template": self.template,
                "additions": [a.__dict__ for a in self.additions], "check": self.check}


@dataclass
class LocalizedBrief:
    locale: str
    text: str
    segments: list[Segment]
    report: dict[str, Any]
    fallback: bool = False


Checker = Callable[[Segment, Locale], dict[str, Any]]


class Localizer:
    def __init__(self, locale: Locale, *, check: Checker | None = check_segment, ledger: ProvenanceLedger | None = None,
                 payloads: PayloadStore | None = None, tenant_id: str = "local", router: ModelRouter | None = None,
                 model: ModelBinding | None = None) -> None:
        self.locale = locale
        self.templates = Templates(locale)
        self._check = check
        self._ledger, self._payloads, self._tenant_id = ledger, payloads, tenant_id
        self._router, self._model = router, model

    def segments(self, claim_id: str, statement: str) -> list[Segment]:
        out = []
        for i, sentence in enumerate(sentences(statement), 1):
            seg = Segment(id=f"{claim_id}#{i}", source=sentence)
            if (r := self.templates.render(sentence)) is not None:
                seg.text, seg.method, seg.template, seg.additions = r.text, "template", r.template, list(r.additions)
            out.append(seg)
        return out

    def brief(self, doc: BriefDoc, *, english: str | None = None, run_id: str | None = None,
              budget_node: str | None = None, trace: TraceContext | None = None) -> LocalizedBrief:
        by_claim = {c.id: self.segments(c.id, c.statement) for c in doc.claims}
        flat = [s for segs in by_claim.values() for s in segs]
        self._stage("generate", run_id, trace, {
            "segments": len(flat), "template": sum(s.method == "template" for s in flat),
            "without_template": [s.id for s in flat if s.method == "kept"],
            "summary": (f"{self.locale.code}: {sum(s.method == 'template' for s in flat)} of {len(flat)} sentences "
                        f"from templates ({self.locale.profile.audience})"),
        })
        missing = [s for s in flat if s.method == "kept"]
        if missing and self._router is not None and self._model is not None and run_id and budget_node:
            self._translate(missing, run_id=run_id, budget_node=budget_node, trace=trace)
        if self._check is not None:
            for s in flat:
                if s.method != "kept":
                    s.check = self._check(s, self.locale)
                    if not s.check["ok"]:
                        s.method = "kept"
        text = render_brief(doc, self.locale, by_claim)
        report = self._report(flat)
        brief = LocalizedBrief(self.locale.code, text, flat, report)
        if english is not None and (problems := brief_problems(doc, text, self.locale)):
            note = "> " + self.locale.label("phrases", "fallback") + "\n\n"
            brief = LocalizedBrief(self.locale.code, note + english, flat,
                                   {**report, "status": "fallback", "problems": problems}, fallback=True)
        self._stage("check", run_id, trace, {
            **{k: v for k, v in brief.report.items() if k != "additions"},
            "summary": (f"{self.locale.code}: {report['template']} template, {report['model']} model, {report['kept']} "
                        f"kept in English; {report['checked']} checked, {report['failed']} failed"
                        + ("; whole brief fell back to English" if brief.fallback else "")),
        }, outputs={"segments": [s.to_json() for s in flat]})
        return brief

    def _report(self, flat: list[Segment]) -> dict[str, Any]:
        checked = [s for s in flat if s.check is not None]
        totals = {k: sum((s.check or {}).get("counts", {}).get(k, 0) for s in checked if s.check and s.check["ok"])
                  for k in ("numbers", "ids", "quotes", "months")}
        additions = [a for s in flat if s.method != "kept" for a in s.additions]
        kept = sum(s.method == "kept" for s in flat)
        return {
            "locale": self.locale.code, "audience": self.locale.profile.audience, "localizer": LOCALIZER,
            "segments": len(flat), "template": sum(s.method == "template" for s in flat),
            "model": sum(s.method == "model" for s in flat), "kept": kept,
            "checked": len(checked), "failed": sum(1 for s in checked if not s.check["ok"]),  # type: ignore[index]
            "invariants": totals, "additions": [a.__dict__ for a in additions],
            "status": "localized" if kept == 0 else "partial",
        }

    def _translate(self, missing: list[Segment], *, run_id: str, budget_node: str, trace: TraceContext | None) -> None:
        assert self._router is not None and self._model is not None
        p = self.locale.profile
        terms = self.locale.glossary.get("terms", {})
        system = (
            f"Translate each English segment into {p.language} ({p.locale}) for {AUDIENCES.get(p.audience, p.audience)}. "
            "Keep every number, unit value, identifier (such as clm_…, iso3166-2:… or a DOI) and every text in “quotes” "
            "exactly as written, and translate month names. Do not add, drop, round or convert anything. Use these terms: "
            + "; ".join(f"{en} = {th}" for en, th in terms.items()) + ". Return one translation per segment id."
        )
        prompt = {"segments": [{"id": s.id, "text": s.source} for s in missing],
                  "place_names": self.locale.glossary.get("places", {})}
        agent = ActorRef(kind="agent", id=new_id("agt"), role="localizer", model=self._model.model)
        try:
            response = self._router.call(
                self._model, ModelRequest(system=system, max_tokens=4000, output_schema=MODEL_SCHEMA,
                                          messages=[{"role": "user", "content": json.dumps(prompt, ensure_ascii=False)}]),
                run_id=run_id, budget_node=budget_node, trace=trace, actor=agent)
            answer = json.loads(response.text)
            Draft202012Validator(MODEL_SCHEMA).validate(answer)
        except Exception as exc:
            self._stage("model", run_id, trace, {"requested": len(missing), "returned": 0, "error": type(exc).__name__,
                                                 "summary": f"model translation failed ({type(exc).__name__})"})
            return
        wanted = {s.id: s for s in missing}
        returned = 0
        for item in answer["segments"]:
            seg = wanted.get(item["id"])
            if seg is not None and item["text"].strip():
                seg.text, seg.method, seg.template = " ".join(item["text"].split()), "model", None
                returned += 1
        self._stage("model", run_id, trace, {"requested": len(missing), "returned": returned, "model": self._model.model,
                                             "summary": f"{returned} of {len(missing)} sentences from {self._model.model}"})

    def _stage(self, stage: str, run_id: str | None, trace: TraceContext | None, activity: dict[str, Any], *,
               outputs: dict[str, Any] | None = None) -> None:
        if self._ledger is None or not run_id:
            return
        refs = []
        if outputs and self._payloads is not None:
            refs = [payload_ref(put_json(self._payloads, outputs), role=f"l10n_{stage}")]
        now = utcnow()
        self._ledger.append(ProvEventDraft(
            tenant_id=self._tenant_id, run_id=run_id, type="l10n.stage", actor=ACTOR,
            activity={"stage": stage, "locale": self.locale.code, **activity}, outputs=refs,
            started_at=now, ended_at=now, trace=trace))


def _names(locale: Locale, names: list[str]) -> str:
    return locale.label("phrases", "and").join(locale.place(n) for n in names)


def _question(locale: Locale, q: BriefQuestion) -> str:
    places = _names(locale, q.places)
    if q.kind == "literature":
        m = re.search(r"“([^”]+)”", q.question)
        return (locale.label("questions", "literature", terms=m[1], places=places) if m
                else locale.label("questions", "literature_places_only", places=places))
    try:
        return locale.label("questions", q.kind, places=places)
    except KeyError:
        return q.question


def _tally(locale: Locale, table: str, counts: dict[str, int]) -> str:
    return " ".join(locale.label("phrases", "count", label=locale.term(table, k), n=n) for k, n in counts.items() if n)


def render_brief(doc: BriefDoc, locale: Locale, by_claim: dict[str, list[Segment]]) -> str:
    L = lambda table, key, **v: locale.label(table, key, **v)  # noqa: E731
    claims = {c.id: c for c in doc.claims}
    text_of = {cid: " ".join(s.shown for s in segs) for cid, segs in by_claim.items()}

    lines = [f"# {doc.question}", "", "_" + L("phrases", "summary", inquiry=doc.inquiry_id, run=doc.run_id,
                                                world=doc.world, commit=doc.commit) + "_", "", f"## {L('headings', 'places')}"]
    for p in doc.places:
        thai = locale.place(p.name)
        lines.append("- " + L("phrases", "place", name=thai, english=f" ({p.name})" if thai != p.name else "",
                              country=locale.country(p.country), id=p.admin_area_id, query=p.query,
                              match=locale.term("match", p.match)))
    lines += ["", f"## {L('headings', 'findings')}"]
    for q in doc.questions:
        lines.append(f"### {q.id} · {_question(locale, q)}")
        for cid in q.claims:
            c = claims.get(cid)
            if c is None:
                continue
            tags = [cid, locale.term("citation", c.citation or "unchecked")]
            if c.debate:
                tags.append(locale.term("debate", c.debate))
            if c.refined:
                tags.append(locale.term("debate", "refined"))
            lines.append(f"- {text_of[cid]} [{' · '.join(tags)}]")
        if q.status != "answered":
            lines.append("- " + L("phrases", "status", status=locale.term("status", q.status),
                                  notes="; ".join(q.notes) or "—"))
        lines.append("")

    counts: dict[str, int] = {}
    for c in doc.claims:
        counts[c.citation or "unchecked"] = counts.get(c.citation or "unchecked", 0) + 1
    lines += [f"## {L('headings', 'citations')}",
              "- " + L("phrases", "citations", n=len(doc.claims), verifier=doc.verifier, tally=_tally(locale, "citation", counts))]

    debated = [c for c in doc.claims if c.debate]
    if debated:
        final: dict[str, int] = {}
        for c in debated:
            final[c.debate] = final.get(c.debate, 0) + 1  # type: ignore[index]
        refined = [c for c in debated if c.refined]
        line = L("phrases", "debate", n=len(debated), debater=doc.debater or "", tally=_tally(locale, "debate", final))
        if refined:
            line += L("phrases", "debate_refined", n=len(refined))
        lines += ["", f"## {L('headings', 'debate')}", "- " + line]
        for c in refined:
            segs = by_claim[c.id]
            k = len(sentences(c.added or ""))
            added = " ".join(s.shown for s in segs[-k:]) if k else ""
            lines.append("- " + L("phrases", "refined", label=locale.term("debate", "refined"), rq=c.rq_id, id=c.id,
                                  first=c.first_version, first_verdict=locale.term("debate", c.first_verdict or ""),
                                  challenges=", ".join(locale.term("challenges", r) for r in c.first_open) or "—",
                                  final=c.final_version, added=added, final_verdict=locale.term("debate", c.debate or "")))
        for c in debated:
            if c.debate != "accepted":
                lines.append("- " + L("phrases", "open", label=locale.term("debate", c.debate or ""), rq=c.rq_id, id=c.id,
                                      challenges=", ".join(locale.term("challenges", r) for r in c.first_open) or "—"))
            elif c.notes:
                lines.append("- " + L("phrases", "noted", rq=c.rq_id, id=c.id, n=c.notes))
        lines.append("- " + L("phrases", "debate_detail"))

    if doc.gaps:
        lines += ["", f"## {L('headings', 'gaps')}"]
        for g in doc.gaps:
            known = locale.lexicon.get("gaps", {}).get(g["topic"])
            lines.append("- " + (known or L("phrases", "gap_other", topic=g["topic"], detail=g["detail"])))

    lines += ["", f"## {L('headings', 'sources')}"]
    for s in doc.sources:
        if s.kind == "nasa_power":
            lines.append("- " + L("phrases", "source_nasa", attribution=s.attribution or ""))
        elif s.kind == "openalex":
            lines.append("- " + L("phrases", "source_openalex"))
        elif s.kind == "world_bank":
            lines.append("- " + L("phrases", "source_world_bank", attribution=s.attribution or ""))
        elif s.kind == "gazetteer":
            lines.append("- " + L("phrases", "source_gazetteer", publisher=s.publisher))
        elif s.kind == "computation":
            lines.append("- " + L("phrases", "source_computation", publisher=s.publisher))
        else:
            lines.append(f"- {s.publisher}")

    flat = [s for segs in by_claim.values() for s in segs]
    added = [a for s in flat if s.method != "kept" for a in s.additions]
    checked = [s for s in flat if s.check is not None and s.check["ok"]]
    lines += ["", f"## {L('headings', 'localization')}",
              "- " + L("phrases", "l10n_segments", n=len(flat), template=sum(s.method == "template" for s in flat),
                       model=sum(s.method == "model" for s in flat), kept=sum(s.method == "kept" for s in flat))]
    if checked:
        totals = {k: sum(s.check["counts"].get(k, 0) for s in checked) for k in ("numbers", "ids", "quotes", "months")}  # type: ignore[index]
        lines.append("- " + L("phrases", "l10n_invariants", **totals))
    if added:
        lines.append("- " + L("phrases", "l10n_added", items=additions_note(added)))
    if any(s.method == "kept" for s in flat):
        lines.append("- " + L("phrases", "l10n_kept"))
    lines.append("- " + L("phrases", "l10n_source"))

    lines += ["", f"## {L('headings', 'check')}", "- " + L("phrases", "check_claims", uri=doc.claims_uri),
              f"- `python -m helios_world show {doc.world} --ref {doc.commit}`",
              f"- `python -m helios_prov verify {doc.run_id}`"]
    return "\n".join(lines) + "\n"


def brief_problems(doc: BriefDoc, text: str, locale: Locale) -> list[str]:
    problems = []
    for c in doc.claims:
        line = next((ln for ln in text.splitlines() if f"[{c.id} · " in ln), None)
        if line is None:
            problems.append(f"{c.id} is missing")
            continue
        if locale.term("citation", c.citation or "unchecked") not in line:
            problems.append(f"{c.id} lost its citation verdict")
        if c.debate and locale.term("debate", c.debate) not in line:
            problems.append(f"{c.id} lost its debate verdict")
    return problems
