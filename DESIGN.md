# Helios Collective

**A hierarchical multi-agent platform for auditable, localized, cross-domain knowledge synthesis, built on the Model Context Protocol**

Design document v0.1 · 2026-11-28 · Status: proposal, ready for build planning
Protocol baseline: MCP **2026-07-28** (stateless core), backward compatible with **2025-11-25** servers

---

## Executive summary

Helios Collective is an open-source platform that turns a hard, cross-domain question into a temporary team of specialized AI agents. An example question: *"Which climate-resilience strategies will work for rainfed rice–cassava smallholders in Northeast Thailand, and how should village extension volunteers explain them?"* The team works through a compiled plan over typed MCP tools and an evidence-grounded argumentation process, and it produces a localized deliverable that can be audited end to end. The core bet is that synthesis quality comes from structure, not from a bigger prompt. Tools are composed by typed graph search instead of being handed to an agent as a flat list. A claim is accepted only after a formally scored debate in which every argument must cite verified evidence. What the team learns is committed to a versioned, branchable *world model* that any MCP client can read as resources. Every model call, tool call, belief update and merge is written to a hash-chained provenance ledger that exports as RO-Crate. Outputs are localized as a structured transformation covering terminology, units, calendars, channel, audience and the language of uncertainty, with mechanical invariant checks, rather than being translated at the end. When the planner cannot find a tool for a data type it needs, a Capability Expansion agent drafts a new MCP server specification and scaffold, verifies them in a sandbox, and opens a pull request for human review. Helios runs from one Docker Compose file on PostgreSQL and S3-compatible storage and works with any model provider. It is designed so that a provincial NGO, an agricultural research center and a ministry can each self-host it, share public world models, and check one another's conclusions. A team of six can ship a useful MVP (one domain pack, ten MCP servers, five languages) in five to six months.

---

## Contents

1. Vision & Positioning
2. Core Architecture
3. Rare Technical Features
4. Agent Roles & Hierarchy
5. MCP Integration Design
6. Technical Stack
7. Sample End-to-End Workflow
8. Project Structure & Implementation Outline
9. Open-Source & Global Adoption Strategy
10. Risks, Limitations & Mitigations
11. Evaluation Criteria
Appendix A: Standards and specifications relied on · Appendix B: Open questions to settle in Milestone 0

### Conventions and glossary

- Numbers marked *(illustrative)* show data shapes and orders of magnitude. They are **not research findings**.
- `helios://` URIs are resource URIs served by Helios's own MCP servers.
- Custom `_meta` keys and extension identifiers use the reverse-DNS prefix `io.github.helios-collective/`. This is a GitHub-namespace placeholder; replace it with the project's own domain once one is registered.

| Term | Meaning |
|---|---|
| Inquiry / `InquirySpec` | The user's question plus its structured scope: geography, population, deliverables, constraints, evidence policy |
| Research Question (RQ) | A node in the plan tree, with required output types, acceptance criteria and a budget |
| Role template | A versioned definition of an agent role: prompt, skills, output schemas, tool-type policy, rubric |
| Agent instance | A role template bound to a model, a toolset grant, memory scopes and a budget for one run |
| Capability descriptor | The normalized and enriched record of one MCP tool or resource template |
| Semantic type | The typed meaning of a tool's input or output, e.g. `geo:AdminArea`, `ts:Daily[precipitation_flux]` |
| `ToolPlan` | A compiled DAG of tool calls that achieves a `ToolGoal` |
| Claim | An atomic, scoped proposition with evidence links and a computed strength |
| Argument | A typed support, attack, rebuttal or refinement node in a debate graph |
| World / branch / commit | A versioned knowledge base, its lines of development, and its immutable snapshots |
| Contention | A detected conflict between claims, resolved by debate or by a curator |
| `ProvEvent` | One append-only provenance record: activity, inputs, outputs, actor, hash |
| Locale profile | Language, script, region, calendar, units, audience, channel and reading level |
| Domain pack | A bundle of role templates, ontology slice, playbooks, output templates and eval tasks for one domain |

---

## 1. Vision & Positioning

### 1.1 The problem: why agent + MCP setups fail at global knowledge synthesis

The questions Helios targets share five properties:

1. They **span domains**, such as climate science, agronomy, economics and institutions.
2. They need **heterogeneous sources**: peer-reviewed literature, official statistics, gridded climate and soil data, knowledge graphs, and grey literature in local languages.
3. The evidence **conflicts and depends on context**. An RCT in Ghana is not a field result in Khon Kaen.
4. The outputs **inform decisions that affect people**, so they have to be checkable.
5. The audience is usually **not the analyst** but a field worker, a minister or a teacher, who needs the result in their own language and format.

Today's stacks (an LLM agent, a set of MCP servers, maybe a multi-agent chat) fail at these in predictable ways:

| # | Failure mode | Mechanism |
|---|---|---|
| F1 | **Flat tool lists don't compose** | MCP made connecting tools easy. It did not make it reliable to choose among hundreds of tools or to chain them. Agents receive N tool schemas in context, at hundreds of tokens each, and choose by how similar the descriptions sound. They rediscover the same four-step chains (place name → admin boundary → raster subset → zonal statistics) on every run, or skip them and estimate from memory. Nothing checks that an output of tool A is a valid input to tool B. |
| F2 | **No epistemics** | A single agent, or a free-form multi-agent chat, produces one fluent narrative. Whichever message comes last settles a disagreement. Citations are attached afterwards and often don't support the sentence. Claims have no notion of strength, scope or dissent. Several 2024–2025 evaluations found that free-form multi-agent debate often fails to beat simpler baselines such as self-consistency or majority voting at matched compute. Debate needs structure and evidence gates to be worth what it costs. |
| F3 | **Amnesia** | Every run starts from zero. The same papers are re-read and re-extracted, regional knowledge never accumulates, and two teams studying neighboring provinces cannot build on each other's verified claims. |
| F4 | **Logs are not provenance** | Traces show what a process did. They cannot answer: *which source span supports sentence 14 of the brief, which agent proposed it, which critique changed it, and would it still hold if we re-ran with today's data?* Government and research users need that answer before they adopt anything. |
| F5 | **English first, translation last** | Retrieval favors English-language literature and study sites in the Global North. Outputs are translated at the end, and that loses units, calendars, terminology and channel limits: a Thai SMS fits 70 characters in a single UCS-2 message, or 67 per segment when concatenated, not 160. It also loses the local framing that makes advice usable. Worse, evidence from one context gets applied to another without any external-validity check. |
| F6 | **Static capabilities** | When the needed source has no MCP server, the agent quietly degrades or invents numbers. Nothing records the unmet need, so nobody builds the connector. |
| F7 | **Trust gaps** | Servers listed in a registry are third-party code and text. Their tool descriptions can carry injected instructions and can change after approval. Tool outputs bring untrusted content into the agent's context. Multi-tenant deployments risk leaking data across tenants. |

### 1.2 What Helios is, and is not

Helios is an **epistemic operating layer on top of MCP**. It decides which tools to use and how to chain them, which claims survive scrutiny, what gets remembered, and how to present a result to a specific audience, and it can show how each of those decisions was made.

It is **not**:
- a chat assistant (the primary interface is a research workspace with plans, evidence maps, debates and deliverables);
- a RAG system over a pile of documents;
- a general agent framework (it uses ordinary model APIs and a small agent loop it owns);
- an autonomous actor in the world. In v1 every external tool is read-only, and Helios writes only to its own world models and to pull requests.

### 1.3 Why Helios is rare

The table compares categories, not individual products. Products within each category vary and change quickly.

| Capability | General agent frameworks | Hosted "deep research" agents | Scholarly AI search/synthesis | **Helios** |
|---|---|---|---|---|
| Tool selection | Developer-defined lists; some offer dynamic tool search | Fixed, vendor-chosen tools (mostly web) | Fixed literature indexes | **Typed graph planning over any registered MCP server** |
| Validation | Whatever you build | Self-critique; citations to pages | Citations to papers; some evidence-strength summaries | **Evidence-gated, formally scored debate with explicit dissent** |
| Memory | Checkpoints or app-defined stores | Per session | Personal libraries | **Shared, versioned, branchable world models exposed as MCP resources** |
| Audit | Traces and logs | Source lists | Source lists | **Hash-chained, claim-level provenance; RO-Crate export; replay** |
| Localization | Not addressed | Output language | Mostly English | **Structured localization with invariant checks and human review** |
| Capability growth | Manual | Vendor roadmap | Vendor roadmap | **Demand-driven server proposals with verified scaffolds** |
| Deployment | Library | SaaS | SaaS (a few open, e.g. OpenScholar) | **Self-hosted or hosted; open license; works with any model provider** |

Closest relatives, and what Helios takes from each:
- Stanford's STORM/Co-STORM: multi-perspective question asking.
- Ai2's OpenScholar: retrieval-grounded scientific QA.
- Living systematic reviews and evidence gap maps: methodology.
- GRADE: grading certainty of evidence.
- Semantic-web service composition (OWL-S, WSMO): typed composition.
- Quantitative bipolar argumentation (DF-QuAD): formal aggregation of debate.

None of the individual pieces is new. What is rare is combining them, making them native to MCP, and putting them in front of non-expert users in their own language.

### 1.4 Target users worldwide and concrete adoption paths

| Segment | Job to be done | Entry path | Why they stay |
|---|---|---|---|
| **Evidence & research teams** (universities, CGIAR centers, national agricultural research systems, think tanks) | Rapid evidence assessments; living evidence maps | Self-host or hosted workspace; import from Zotero/RIS; RO-Crate export | Reproducibility bundles they can cite in papers; shared world models |
| **NGOs & development practitioners** | Program design, proposals, field guidance | Hosted community instance with Inquiry Templates; no install | Localized deliverables (print, SMS); the "Why?" panel for donors |
| **Governments & public agencies** (agriculture, health, education, disaster management; local government) | Policy briefs with an audit trail; data sovereignty | Self-host on their own cloud or on-prem; local models for sensitive data; Digital Public Good recognition to ease procurement | Audit; private registries; connectors to national data |
| **Educators & students** | Teaching evidence literacy and argumentation | Classroom templates; read-only debate viewer; local-model mode | Debate replays as teaching material |
| **Independent builders & data stewards** | Publishing MCP servers and domain packs | Copier templates, conformance kit, "Helios Verified" badge | Usage and attribution analytics; demand signals from gap reports |

**Adoption plan for the first 18 months:**
1. **Three lighthouse pilots with co-design partners** in different regions and languages: agriculture and climate in Southeast Asia, WASH or public health in East Africa, and water or education in Latin America. Each pilot produces a public world model, localized templates and a published evaluation.
2. **Four distribution channels:**
   - a one-command Docker Compose install;
   - a hosted community instance with quotas;
   - Helios as an MCP server, so people can call it from MCP hosts they already use (`helios_submit_inquiry`, results as resources, the evidence map as an MCP App);
   - a gallery of public world models that anyone can browse without an account.
3. **Building local capacity:**
   - workshops run with regional networks;
   - documentation translated with community help;
   - a "train-the-trainer" track for extension services and university departments.

---

## 2. Core Architecture

### 2.1 Requirements and constraints

**Functional**

| ID | Requirement |
|---|---|
| FR1 | Accept an inquiry (structured fields plus free text), clarify it, and propose a plan the user can review and edit |
| FR2 | Form teams and compile tool plans dynamically from registered MCP servers |
| FR3 | Validate claims through citation checks and debate, and report dissent |
| FR4 | Persist results in versioned world models and expose them as MCP resources |
| FR5 | Produce localized deliverables for several audiences and channels from one synthesis |
| FR6 | Record and export complete provenance, and support replay |
| FR7 | Detect capability gaps; draft and verify new MCP servers for human review |
| FR8 | Support multiple tenants, with private and public data and private and public worlds |

**Non-functional (targets)**

| Area | Target |
|---|---|
| Cost | Hard cap on every run, configurable (defaults: US$25 for the quality profile, US$12 for economy). An inquiry the size of §7 costs ≈ US$17 (quality) or ≈ US$8 (economy) in model spend (§10.3). Validated in Milestone 0. |
| Latency | Plan proposal ≤ 2 min. A standard inquiry runs 30–90 min wall clock (it is a research job, not a chat), with progress streamed throughout. |
| Self-host scale (Milestone 1) | One node (8 vCPU / 32 GB RAM) with remote model APIs sustains about 10 concurrent inquiries |
| Hosted scale (Milestone 2) | 2,000 inquiries/day. At about 1,000 tool calls and 400 model calls per inquiry, that is about 23 tool calls/s and 9 model calls/s on average, about 230/s and 90/s at a 10× peak, and about 1,000 provenance events/s at peak, which one well-provisioned Postgres handles with partitioning and batched inserts. |
| Storage | About 10–30 MB of unique payload per inquiry after content-addressed dedupe and zstd compression, or about 40 GB/day hosted. Raw payloads stay hot for 90 days; hashes and small payloads are kept indefinitely. |
| Availability | Hosted API/UI: 99.5% monthly. Inquiries are durable workflows, so a crash loses at most the step in flight. |
| Reproducibility | Every deliverable is pinned to a world commit and a provenance run ID. Replay reproduces the orchestration decisions exactly, given recorded outputs. |
| Security | Tenant isolation (row-level security, per-tenant keys, per-tenant server sandboxes); external tools are read-only in v1; no secrets ever enter model context |
| Portability | Runs fully offline with local open-weight models (lower quality, labeled as such) for sensitive or low-connectivity settings |
| Accessibility | Web UI meets WCAG 2.2 AA and is RTL-ready; complex-script rendering (Thai, Lao, Khmer, Burmese, Devanagari, Arabic) is verified in CI |

**Constraints:**
- The team is about 6 engineers.
- The data and science ecosystem is overwhelmingly Python.
- The protocol baseline is MCP 2026-07-28, which is stateless: no `initialize` handshake, no sessions, `server/discover`, multi-round-trip requests, and `subscriptions/listen`.
- Helios must interoperate with servers on 2025-11-25, which will be most of the ecosystem through 2027.
- Sampling, Roots and Logging are deprecated in 2026-07-28, so Helios **does not depend on them**.

### 2.2 Layered architecture

```
                 Clients: web workspace · CLI · REST/SSE API · MCP hosts (Helios-as-a-server)
                                              │  HTTPS + OIDC  /  MCP Streamable HTTP + OAuth 2.1
┌─────────────────────────────────────────────▼───────────────────────────────────────────────┐
│ L1  USER GATEWAY    intake & clarification · plan review · review queues · delivery ·        │
│                     feedback · MCP facade (tools / resources / prompts / MCP Apps UI)        │
└─────────────────────────────────────────────┬───────────────────────────────────────────────┘
                                              │ InquirySpec
┌─────────────────────────────────────────────▼───────────────────────────────────────────────┐
│ L2  ORCHESTRATOR    durable workflows (DBOS on Postgres): Research Planner (HTN) ·           │
│                     Team Composer · Budget Ledger · Debate Engine · Merge Coordinator ·      │
│                     human-in-the-loop waits · Replay controller                              │
└───────┬───────────────────────────────┬───────────────────────────────────┬─────────────────┘
        │ TaskAssignment (HMP)          │ ToolGoal → ToolPlan                │ LocalizationRequest
┌───────▼──────────────────┐   ┌────────▼─────────────────────────┐   ┌─────▼─────────────────┐
│ L5  AGENT RUNTIME POOL   │   │ L3b CAPABILITY REGISTRY          │   │ L7  LOCALIZATION      │
│ stateless step workers · │   │ descriptors · type lattice ·     │   │     ENGINE            │
│ role templates · context │   │ capability graph · ranking ·     │   │ locale profiles ·     │
│ assembly · typed outputs │   │ health · gap detection           │   │ glossaries · invariant│
└───┬─────────────────┬────┘   └────────▲─────────────────────────┘   │ checks · renderers    │
    │ model calls     │ tool calls      │ server/discover · */list ·   └───────────────────────┘
┌───▼──────────┐ ┌────▼─────────────────┴──────────────────────────────────────────────────────┐
│ MODEL ROUTER │ │ L3a MCP GATEWAY   per-step toolsets · Cedar policy · schema validation ·      │
│ adapters ·   │ │                   caching · rate limits · MRTR & Tasks handling · injection   │
│ budgets ·    │ │                   guards · provenance hooks                                   │
│ data-class   │ └───────┬───────────────────────────────────────────┬─────────────────────────┘
│ routing      │         │ MCP: stdio (sandboxed) / Streamable HTTP  │ MCP (internal)
└──────────────┘ ┌───────▼───────────────────────────┐   ┌───────────▼─────────────────────────┐
                 │ First-party & external MCP servers│   │ L4  SHARED WORLD MODEL STORE        │
                 │ scholarly · climate · geo · stats │   │ helios-world MCP server: worlds,    │
                 │ open data · KG · translate · docs │   │ branches, claims, arguments         │
                 └───────────────────────────────────┘   │ (event-sourced, Merkle commits)     │
                                                         └─────────────────────────────────────┘
┌─────────────────────────────────────────────────────────────────────────────────────────────┐
│ L6  AUDIT & PROVENANCE   every layer emits ProvEvents → hash-chained ledger (Postgres) +     │
│                          content-addressed payloads (S3) → lineage API · RO-Crate · replay   │
└─────────────────────────────────────────────────────────────────────────────────────────────┘
  Storage: PostgreSQL 17+ (pgvector, PostGIS) · S3-compatible object store · OpenBao (secrets)
```

**The diagram in words.** Requests enter through the **User Gateway (L1)**, which turns them into an `InquirySpec`. The **Orchestrator (L2)** owns each inquiry as a durable workflow. It plans research questions, forms a team, allocates budgets, runs debates and coordinates merges. Agents run in the **Agent Runtime Pool (L5)** as stateless step workers. Each step calls models through the **Model Router** and calls tools only through the **MCP Gateway (L3a)**. The gateway enforces policy and hands each agent step only the tools its compiled plan allows. Those plans come from the **Capability Registry (L3b)**, which keeps a typed graph of every known tool and ranks alternatives at runtime. Knowledge is persisted in the **Shared World Model Store (L4)**, which is itself an MCP server, so agents, the UI and external MCP clients all read the same versioned resources. The **Localization Engine (L7)** turns a language-neutral synthesis into audience-specific deliverables. Underneath everything, the **Audit & Provenance Layer (L6)** receives an event from every component, so the audit trail mirrors the control flow exactly.

### 2.3 Layer responsibilities and interfaces

| Layer | Responsibilities | Interfaces | State owned | Scaling |
|---|---|---|---|---|
| **L1 User Gateway** | Inquiry Builder (a guided form plus free text, not a chat); clarification (at most 5 questions); plan review; human review queues; delivery; feedback; the MCP facade | REST + SSE (`/v1/...`, §2.8); MCP server facade; OIDC for the web; OAuth 2.1 resource server for MCP | Users, tenants, workspaces, review tasks | Stateless; horizontal |
| **L2 Orchestrator** | `run_inquiry` workflow; HTN planning; team composition; budget ledger; debate engine; merge coordination; durable waits for humans | Internal Python API; DBOS workflows, steps and queues; HMP messages (§4.3) | Runs, plan trees, rosters, budgets, debate state | Stateless workers; DBOS queues with per-tenant and per-provider concurrency limits |
| **L3a MCP Gateway** | MCP *client* to every downstream server; MCP *server* to agents (an ephemeral, plan-scoped toolset per step); policy, validation, caching, rate limits, MRTR and Tasks handling, injection guards, provenance emission | MCP 2026-07-28 both ways, with 2025-11-25 fallback downstream | Connection pools, cache, rate-limit counters, tool grants | Stateless (thanks to the stateless protocol); shard by tenant |
| **L3b Capability Registry** | Aggregation from registries; normalization; semantic enrichment; capability graph; ranking; health; gap detection | Implements the official MCP Registry OpenAPI (read side) for its curated sub-registry; internal planning API | Server records, descriptors (pinned hashes), reliability posteriors, gap clusters | Read-heavy; in-memory graph rebuilt from Postgres when the registry snapshot changes |
| **L4 World Model Store** | Event-sourced claims, entities, evidence and arguments; branches and merges; contradiction detection; materialized views | `helios-world` MCP server (resources + tools); the same library in-process for the orchestrator | Worlds, commits, materialized views | Postgres; read replicas for public worlds |
| **L5 Agent Runtime Pool** | Materialize an agent instance for each step; assemble context; run the model and tool loop; validate typed outputs; emit messages and patches | Internal step API; MCP (as a client of the gateway) | None (all state is in L2 and L4) | Horizontal workers |
| **L6 Audit & Provenance** | Append-only ledger; hash chain; signing; payload store; lineage queries; RO-Crate and PROV export; replay and drift | `helios-prov` library; read-only `helios-prov` MCP server; export API | Ledger, payload objects | Partitioned tables; batched writes |
| **L7 Localization Engine** | Locale profiles, glossaries, templates, generation, invariant checks, rendering (PDF/HTML/SMS/JSON), review routing | Internal API; reads glossaries and style guides as MCP resources | Locale assets (versioned) | Horizontal |
| **Model Router** | Provider adapters; per-call budget enforcement; prompt-cache discipline; batch submission; refusal and fallback handling; data-class routing (sensitive data goes to local models) | Internal Python API | Price tables, usage ledger | In-process library |

### 2.4 How agents are instantiated

- A **role template** is a versioned file in a domain pack. It specifies purpose, skills (taxonomy tags with proficiency), a system prompt template, output JSON Schemas, the semantic tool types the role may use, the default model tier and effort, memory scopes, an evaluation rubric, and a pointer to its calibration record.
- An **agent instance** is `RoleTemplate@version × ModelBinding × ToolsetGrant × MemoryScopes × BudgetSlice × RunContext`. The Team Composer creates it and stores it as an immutable row; only its status changes.
- **No long-lived agent processes.** An instance is *materialized for each step* from durable state: inbox messages, plan node, world-model slice and a bounded scratchpad. Each step is a short, fresh model conversation. That gives four properties:
  - crash recovery (DBOS resumes from the last completed step);
  - horizontal scaling;
  - exact provenance (the full input to the step is a recorded artifact);
  - append-only transcripts by construction, so the runtime never edits a live conversation.
- **Per-step context assembly** (target ≤ 30k tokens), with stable content first so prompt caching works:
  1. the role system prompt (cached);
  2. tool definitions for *this step only*, in deterministic order (cached per plan step);
  3. the task assignment;
  4. a world-model slice, as claim and evidence summaries keyed by ID;
  5. inbox messages;
  6. the scratchpad summary.

  Large artifacts are passed by URI and read through `resources/read` only when needed.
- **Model binding** comes from the deployment's model profile (§6.4). **Critic diversity rule:** when two or more model families are configured, a critic is bound to a different family from the proponents it reviews.

```python
instance = AgentInstance(
    id=new_id("agt"),
    role=catalog.get("agronomy-specialist", version="1.3.0"),
    model=profile.bind("agronomy-specialist"),          # e.g. ModelBinding("claude-opus-5-5", effort="medium")
    grant=gateway.mint_grant(run_id, plan_nodes=["RQ2"], ttl=timedelta(hours=2)),
    memory=MemoryScopes(read=["world:sea-agri@runs/r_01J…", "playbooks:agri-climate@2.1"],
                        write=["world:sea-agri@runs/r_01J…#proposals"]),
    budget=ledger.allocate(parent=rq2_budget, usd=Decimal("2.50"), tokens=600_000),
)
```

### 2.5 How teams are formed dynamically

1. The **Research Planner** decomposes the `InquirySpec` into RQs using HTN-style decomposition guided by domain-pack method libraries. Each RQ is tagged with required skills (e.g. `climate.hazard_stats`, `agronomy.rainfed_rice`, `econ.risk_finance`, `social.institutions_gender`, `geo.raster_analysis`) and required output types.
2. The **Team Composer** solves a weighted set cover. It chooses role templates *R* that minimize Σ cost(r), subject to:
   - every required skill is covered with proficiency ≥ θ (default 0.6);
   - there are at most 6 specialists;
   - the mandatory critics (Methodologist, Context-Validity) are always included;
   - the Harm & Equity critic is included whenever the deliverables recommend actions to people (the default);
   - there is one Localization agent per target locale family.

   At this size a greedy approximation is enough. An exact CP-SAT model (OR-Tools) is available behind a flag.
3. `cost(r)` is expected tokens (from RQ complexity estimates) × the price of the model binding, plus a coordination overhead of +8% per additional member, which reflects the extra messages and synthesis load.
4. **Proficiency** comes from calibration records for each role@version × skill, measured on the eval suite. For specialists it is the precision of proposed claims; for critics it is the rate of attacks that hold up.
5. The output is a `TeamRoster` with RQ → instance assignments and budget slices proportional to complexity. **20% of the run budget stays unallocated** as a reserve for debates and replanning.
6. **Dynamic adjustment.** If a debate raises a new sub-question (for example, soil salinity), or an RQ is blocked by a capability gap, the Orchestrator may add one specialist (capped) by re-running the composer against the remaining budget.
7. **Plan review checkpoint.** Expert users can edit the plan before execution: add or remove RQs, pin or ban sources, change the budget. For novice users the plan is approved automatically unless its estimated cost exceeds their cap.

### 2.6 How MCP servers are discovered and ranked at runtime

**Discovery sources, highest precedence first:**
1. the tenant's private registry;
2. the Helios curated sub-registry;
3. the official MCP Registry, which Helios consumes as an aggregator with an hourly pull, as the registry intends (it is still in preview);
4. local configuration.

Only servers *enabled for the tenant* are ever candidates. The official registry handles namespace verification but delegates security scanning to package registries and aggregators, so Helios's sub-registry adds its own trust tiers and scans (§5.4).

**Introspection.** Helios first calls `server/discover` and records supported versions, `capabilities` (including `extensions`) and `io.modelcontextprotocol/serverInfo`. It then calls `tools/list`, `resources/list`, `resources/templates/list` and `prompts/list`, respecting their `ttlMs` and `cacheScope`. Finally it opens `subscriptions/listen` for `toolsListChanged`, `resourcesListChanged` and `promptsListChanged`. For 2025-11-25 servers, the SDK falls back to `initialize`, and Helios treats `notifications/tools/list_changed` the same way.

**Normalization and pinning.** Each tool becomes a `CapabilityDescriptor` (§3.1) with
`descriptor_hash = sha256(JCS({name, title, description, inputSchema, outputSchema, annotations, _meta}))`.
The hash is pinned at approval. Any change in a later listing **quarantines** the tool until it is re-reviewed. This is the defense against "rug pull" description swaps.

**Runtime selection for a `ToolGoal`, in two stages:**
1. **Candidate filter.** Keep tools whose semantic output type is compatible under the type lattice and that pass the hard filters: tenant policy, licence compatibility with the deliverable, health is *up*, and credentials are available. That typically leaves 5–50 candidates. For untyped, exploratory goals, fall back to hybrid retrieval (BM25 plus multilingual embeddings) over descriptions.
2. **Score.**

```
score(t) = w_sem·sem(goal, t) + w_cov·coverage(t, ctx) + w_rel·θ̃(t, b)
         − w_cost·ĉ(t) − w_lat·l̂95(t) + w_trust·trust(t) + w_fresh·fresh(t, ctx)

θ̃(t, b) ~ Beta(α_tb, β_tb)   Thompson sample of success probability in context bucket b
                              (region class × data type × time-span class)
trust ∈ {verified 1.0, audited 0.8, community 0.5, probation 0.3}
ĉ, l̂95 = normalized expected cost and p95 latency
```

Weights live in configuration and are tuned on the eval suite. The planner (§3.1) turns these scores into edge costs when it composes multi-step plans.

**Health.**
- *Passive:* EWMA of success, error and latency from every call.
- *Active:* a canary every 10 minutes for remote servers, i.e. one cheap known-answer call per server, declared in its probe file. 2026-07-28 removed `ping`, so liveness checks use `server/discover` (which is cacheable) plus the canaries.
- *Circuit breaker:* opens at ≥ 50% errors over the last 20 calls, or after 3 consecutive timeouts; goes half-open after 5 minutes.

### 2.7 Data and control flow for a complete task

| # | Step | Component | Artifact produced (each also emits ProvEvents) |
|---|---|---|---|
| 1 | Intake & clarification | L1 + intake step | `InquirySpec` v1 (confirmed by the user) |
| 2 | Scoping & entity resolution: places → geoBoundaries IDs; crops/practices → AGROVOC URIs; organizations → Wikidata QIDs | L2 → L3a (KG and geo servers) | `ScopeResolution`; run branch `runs/<run_id>` forked from `main@<commit>` of each base world |
| 3 | Research planning | L2 Research Planner | `ResearchPlan` (an RQ tree with output types, acceptance criteria, budgets) |
| 4 | Plan review (optional) | L1 | Approved plan; confirmed budget cap |
| 5 | Team formation | L2 Team Composer | `TeamRoster`; toolset grants; budget slices |
| 6 | Tool planning | L3b planner | `ToolPlan`s per RQ (k = 2–3 alternatives, independence constraints) |
| 7 | Execution | L2 (deterministic steps) + L5 (agentic steps) ↔ L3a | Artifacts; `EvidenceItem`s with source spans; `ClaimProposal` patches on the run branch |
| 8 | Automatic validation | L5 validators + L4 | Citation-verification verdicts; unit checks; `Contention`s against base worlds |
| 9 | Debate | L2 Debate Engine | `DebateRecord`s: strengths, verdicts, refinements, minority reports |
| 10 | Synthesis | L5 Synthesizer | `SynthesisDoc`: language-neutral, every sentence bound to claim IDs |
| 11 | Localization | L7 | `LocalizedArtifact`s plus invariant reports; review tasks if required |
| 12 | Delivery | L1 | Deliverables, the "Why?" panel, an RO-Crate bundle |
| 13 | Merge | L2 Merge Coordinator + L4 | Merge request: run branch → world `main`, gated by policy |
| 14 | Learning loop | L2/L3b | Calibration updates, reliability posteriors, plan memoization, gap clusters → Capability Expansion |

### 2.8 Cross-cutting design

**Key API contracts (REST; every write is idempotent via `Idempotency-Key`):**

| Endpoint | Purpose |
|---|---|
| `POST /v1/inquiries` | Create an inquiry from a draft spec; returns `inquiry_id` and clarification questions |
| `POST /v1/inquiries/{id}/confirm` | Confirm the spec; starts planning |
| `GET/PATCH /v1/runs/{id}/plan` · `POST /v1/runs/{id}/plan/approve` | Review, edit and approve the plan |
| `GET /v1/runs/{id}/events` (SSE) | Live progress: steps, debates, budget |
| `GET /v1/runs/{id}/deliverables` · `GET /v1/deliverables/{id}?format=pdf\|html\|json\|sms` | Fetch deliverables |
| `GET /v1/claims/{claim_ref}/explain` | Lineage for the "Why?" panel |
| `GET /v1/runs/{id}/export/ro-crate` | Reproducibility bundle |
| `GET/POST /v1/reviews` | Human review queue (localization, merges, capability proposals) |
| `GET /v1/worlds/...` | Read-only mirror of the world-model resources for non-MCP clients |

**Caching strategy:**
1. **Discovery and list results** follow the server's `ttlMs` and `cacheScope`. `public` entries can be shared across tenants; `private` entries are cached per tenant.
2. **Tool results** are cached only when a tool is `readOnlyHint && idempotentHint` or explicitly allowlisted. The key is `descriptor_hash + JCS(arguments)`, with TTLs set per server: for example 7 days for scholarly metadata, 30 days for reanalysis climate data, and 0 for anything time-sensitive. (MCP's cacheability fields cover discovery, lists and resource reads, not tool results, so Helios owns this policy.)
3. **Document extraction** is cached by `content_hash + extractor_version`, so reading a paper is paid for once across all runs and tenants for public documents.
4. **Prompt caching** relies on stable prefixes: frozen role prompts, canonically serialized tool definitions in deterministic order (2026-07-28 asks servers for deterministic `tools/list` order), and volatile content last.
5. **Plan memoization** keys on (goal type, constraint class, registry snapshot hash).

**Queues and events.**
- DBOS queues keyed by (tenant, provider) enforce concurrency and rate limits.
- Run events flow to SSE.
- An outbox table drives webhooks (Milestone 2).

**Error handling and retry policy:**

| Condition | Policy |
|---|---|
| Network error, 5xx or 429 from a read-only/idempotent tool | Exponential backoff with full jitter, at most 4 attempts; honor `Retry-After` |
| Streamable HTTP response stream breaks (2026-07-28 removed resumability) | Re-issue as a *new* request only if the tool is idempotent; otherwise mark the step failed and try the fallback plan |
| Tool output fails `outputSchema` | One repair attempt (re-call with the same args if idempotent), then mark the tool *degraded* for that context bucket |
| `resultType: "input_required"` (MRTR) | Route each `inputRequest` to its declared handler (human queue or policy auto-answer), then retry the original request with `inputResponses` and the opaque `requestState` |
| Task handle returned (Tasks extension) | Durable polling with `tasks/get` and backoff (DBOS sleep), bounded by the step's wall-clock budget |
| Model `refusal` stop reason | Use the provider's fallback per policy (e.g. server-side fallbacks on the Claude API), record it, and mark the step |
| Budget exhausted | Graceful degradation: stop opening new debates and synthesize with *unresolved* labels; never fail silently |

### 2.9 What we would revisit as the system grows

- Move the provenance ledger to its own Postgres cluster, with an analytical copy in a column store, beyond about 5k events/s.
- Add a Temporal backend behind the `DurableRuntime` interface for very large or multi-region deployments.
- Add a dedicated graph engine if cross-world graph analytics become central. Relational edge tables with recursive CTEs are enough until then.
- Shard the gateway by tenant, and optionally put an off-the-shelf MCP/agent gateway in front of it for transport-level network policy.
- Federate Helios instances by syncing signed world commits (Milestone 3).

---

## 3. Rare Technical Features

Each feature below lists its data structures, algorithm, failure handling and limits. Schemas are written as Pydantic v2 models. JSON Schemas are generated from them and published under `schemas/` (§8).

### 3.1 Graph-based dynamic tool composition over MCP capability descriptors

**Goal.** Agents should receive *compiled, typed plans* instead of flat tool catalogs. LLM tokens should be spent only where judgment is needed, and there should be independent data paths for cross-validation.

#### 3.1.1 Capability descriptors

```python
class SemanticIO(BaseModel):
    param: str                      # JSON Pointer into inputSchema/outputSchema, e.g. "/properties/bbox"
    type: str                       # lattice type, e.g. "geo:BBox", "ts:Daily[precipitation_flux; unit=mm/d]"
    required: bool = True

class Coverage(BaseModel):
    spatial: str | None = None      # "global", "global-land", GeoJSON ref, or list of admin-area ids
    temporal: tuple[date | None, date | None] | None = None
    languages: list[str] = []       # BCP 47, for tools that return text
    resolution: str | None = None   # e.g. "0.05deg", "daily", "ADM2"

class CostModel(BaseModel):
    usd_per_call: Decimal = Decimal(0)
    rate_limit: str | None = None   # e.g. "1/s", "10000/day"
    latency_p50_ms: int | None = None
    latency_p95_ms: int | None = None

class CapabilityDescriptor(BaseModel):
    tool_ref: str                   # "<server_name>@<version>#<tool_name>"
    server_name: str                # registry name, e.g. "io.github.helios-collective/climate"
    descriptor_hash: str            # sha256 over RFC 8785 (JCS) of the raw MCP tool definition
    title: str
    description: str
    input_schema: dict
    output_schema: dict | None
    annotations: ToolAnnotations    # readOnlyHint, destructiveHint, idempotentHint, openWorldHint
    inputs: list[SemanticIO]
    outputs: list[SemanticIO]
    coverage: Coverage
    cost: CostModel
    data_license: str | None        # SPDX id where possible, else "LicenseRef-…"
    trust_tier: Literal["verified", "audited", "community", "probation"]
    annotation_source: Literal["server_meta", "overlay", "inferred"]
    annotation_confidence: float    # < 0.8 → excluded from compiled (deterministic) plans
    probe_ref: str | None           # known-answer probe for canaries and validation
```

**Where semantic annotations come from, in order of precedence:**
1. **Server-declared `_meta`** on the tool definition, under the key `io.github.helios-collective/semantics`. All first-party servers declare it, and cooperating community servers are encouraged to:

```json
"_meta": {
  "io.github.helios-collective/semantics": {
    "inputs":  [{"param": "/properties/bbox",  "type": "geo:BBox"},
                {"param": "/properties/start", "type": "time:Date"},
                {"param": "/properties/end",   "type": "time:Date"}],
    "outputs": [{"param": "/properties/series", "type": "ts:Daily[precipitation_flux; unit=mm/d]"}],
    "coverage": {"spatial": "global-land", "temporal": ["1981-01-01", null], "resolution": "0.05deg"},
    "cost": {"usd_per_call": 0, "latency_p95_ms": 8000}
  }
}
```

A tool **result** may also report what that call actually cost, under `_meta["io.github.helios-collective/cost"]` = `{"usd": "<decimal>", "basis": "live" | "cache" | "fixture" | "not_sent"}`. The gateway reserves the declared `usd_per_call` before the call and settles the reported figure afterwards, or the declared one when none is reported.

2. **Overlay files** in the Helios sub-registry (`overlays/<server_name>.yaml`), contributed by PR, for popular servers that don't declare semantics themselves.
3. **Inference with probe validation.** A model maps schema parameters to lattice types. Its structured output is constrained to the lattice's type IDs through a JSON Schema `enum`. Helios then runs the server's known-answer probes in a sandbox and checks that outputs parse as the declared types. Inferred annotations carry a confidence; below 0.8 they are used only in agentic steps, never in compiled ones.

#### 3.1.2 The semantic type lattice

- **What it is.** A small, closed, versioned vocabulary, about 150 types in v1, kept in `ontology/types/*.yaml`. Each type has an ID, a description, a JSON Schema for its value shape, parent types, and parameters. Climate variables use **CF Standard Names**; units use **UCUM** codes.
- **Families:**

| Family | Example types |
|---|---|
| Geography | `geo:PlaceName`, `geo:AdminArea[ISO3;level]`, `geo:BBox`, `geo:Point`, `geo:Polygon` |
| Time | `time:Date`, `time:DateRange`, `time:Year`, `time:Season` |
| Series and rasters | `ts:Daily[var;unit]`, `ts:Monthly[var;unit]`, `raster:COG[var]`, `raster:STACItem` |
| Statistics | `stat:Indicator[code;unit]`, `stat:Count[type]` |
| Bibliographic | `bib:DOI`, `bib:WorkId` (OpenAlex id or DOI), `bib:WorkRecord`, `bib:FullText`, `doc:Passage[span]` |
| Knowledge-graph IDs | `kb:WikidataQID`, `kb:AgrovocURI` |
| Text | `text:Text[lang]` |
| Handles | `handle:*` |

- **Handles.** MCP 2026-07-28 removed protocol sessions, so state that spans calls travels as explicit **server-minted handles** passed as ordinary arguments. The lattice types those handles (e.g. `handle:Dataset[ts]`) so plans can thread them from one call to the next safely.
- **Subsumption.** `ts:Daily[precipitation_flux; unit=mm/d] ⊑ ts:Daily[*] ⊑ ts:Series`. Unit changes go through UCUM-aware converter tools.
- **Converters are ordinary tools** (e.g. `geo_admin_to_bbox: geo:AdminArea → geo:BBox`), so the graph treats conversions like any other step.

#### 3.1.3 The capability graph

- **Structure.** A directed AND/OR hypergraph:
  - *type nodes* are OR nodes: any single producer suffices;
  - *tool nodes* are AND nodes: every required input must be available;
  - edges are `type → tool` (consumes), `tool → type` (produces), and zero-cost `type → supertype` (subsumption).
- **Build.** The graph is built from the descriptors visible to the tenant plus the lattice, and updated incrementally on `toolsListChanged`. Each version gets a snapshot hash that keys plan memoization and replay.
- **Size.** 10³–10⁴ tool nodes and about 150–300 type nodes. It fits in memory, using plain adjacency dicts or `rustworkx` for speed.

#### 3.1.4 The planning algorithm

A `ToolGoal` has three parts:
- `produce`: the target type T\*;
- `have`: typed facts F, e.g. `geo:PlaceName("Khon Kaen")`, `time:DateRange(1991-01-01, 2025-12-31)`;
- `constraints`: required coverage, licence class, maximum cost and latency, and `independent_sources: n`.

**Edge cost** for one tool in context `ctx` (bucket *b*):

```
cost(t) = w_c·ĉ(t) + w_l·l̂95(t) − w_r·log θ̂(t,b) + w_cov·pen_cov(t, ctx) + w_lic·pen_lic(t, ctx)
```

The term `−log θ̂` makes per-step reliabilities multiply along a chain. A plan's total cost therefore tracks its overall success probability, Π θ̂.

**Search: Knuth's generalization of Dijkstra (1977) on the AND/OR graph**, after backward pruning. With additive "superior" costs it finds optimal hyperpaths in O(E log V).

```python
def best_derivations(G: CapabilityGraph, goal: ToolGoal, ctx: PlanContext) -> dict[TypeKey, Derivation]:
    relevant = G.backward_reachable(goal.produce, max_depth=6, ctx=ctx)   # tools that could matter
    pending  = {t: len(t.required_inputs) for t in relevant}
    best: dict[TypeKey, Derivation] = {}
    pq = [(0.0, f.type_key, Derivation.fact(f)) for f in goal.have]
    heapify(pq)
    while pq:
        c, ty, d = heappop(pq)
        if ty in best:
            continue
        best[ty] = d                                       # cost of ty is now final
        if ty == goal.produce:
            break
        for sup in G.supertypes(ty):                       # subsumption: zero-cost lift
            heappush(pq, (c, sup, d.lift(sup)))
        for tool in G.consumers(ty, within=relevant):
            pending[tool] -= 1
            if pending[tool] == 0:                         # all required inputs derived
                ins = [best[i.type_key] for i in tool.required_inputs]
                total = edge_cost(tool, ctx) + sum(x.cost for x in ins)
                for out in tool.outputs:
                    heappush(pq, (total, out.type_key, Derivation.via(tool, ins, total)))
    return best
```

1. **Extraction.** Follow back-pointers from T\* to a DAG, deduplicating shared sub-derivations and recomputing the exact cost. (The summed priority double-counts shared ancestors, which is harmless for ranking.)
2. **Alternatives.** Find k = 2–3 diverse plans Yen-style: multiply the cost of tools already used by (1+λ), with λ = 1.0, and search again.
3. **Independence.** If `independent_sources ≥ 2`, each plan must use a different set of *source* tools, i.e. tools that originate data. Helios enforces this by default for hazard statistics and key indicators.
4. **Reproducibility.** Planning uses posterior means. Thompson sampling is used only to break near-ties (within 5%), with a seed recorded in provenance, so plans replay exactly.
5. **Latency.** Typically under 50 ms after pruning. Plan templates are memoized by (goal type, constraint class, registry snapshot).

#### 3.1.5 Compiled plans, validation and execution modes

```python
class ArgBinding(BaseModel):
    param: str                                         # JSON Pointer in the tool's inputSchema
    source: Literal["fact", "step_output", "agent_fill", "constant"]
    ref: str | None = None                             # e.g. "s2:/properties/bbox" or a fact id
    hint: str | None = None                            # guidance for agent_fill (e.g. "queries in th and en")

class PlanStep(BaseModel):
    id: str
    tool_ref: str
    descriptor_hash: str                               # pinned; mismatch at call time → abort step
    bindings: list[ArgBinding]
    mode: Literal["deterministic", "agentic"]          # deterministic ⇔ no agent_fill bindings
    retry: RetryPolicy
    timeout_s: int
    produces: list[str]

class ToolPlan(BaseModel):
    id: str
    goal: ToolGoal
    steps: list[PlanStep]
    edges: list[tuple[str, str]]
    expected: PlanEstimate                             # usd, latency, success probability
    fallbacks: list[str]                               # alternative plan ids
    registry_snapshot: str
    planner_seed: int
```

**Validation before anything runs:**
1. **Type check.** Every binding is type-compatible.
2. **Schema feasibility.** Facts and constants validate against `inputSchema` fragments.
3. **Policy.** A Cedar check (§5.4) covers every tool in the plan, so a forbidden tool rejects the plan up front instead of failing mid-run.
4. **Semantic sanity.** One cheap model call answers "does this plan answer the goal?" with a structured verdict. For example, it catches monthly data feeding a daily dry-spell goal. A failure demotes the plan.

**Two execution modes:**
- *Deterministic* steps run directly in the orchestrator and cost no LLM tokens. An example is resolve admin area → bbox → fetch daily precipitation → zonal mean → dry-spell statistics.
- *Agentic* steps (search queries, choosing documents) go to the specialist, which sees **only that step's tools** plus `wm_query` and `wm_propose_patch`, with binding hints. In pilot domains we expect 60–80% of tool calls to be deterministic *(illustrative; measured in Milestone 1)*.

#### 3.1.6 Adapting at runtime

- **Step fails.** Record a failure in the reliability posterior (β += 1), then switch to the fallback plan. If every fallback fails, re-plan without the failed tools. If no plan exists at all, emit a `CapabilityGap(goal_type, constraints, attempted_tools, rq_id)` for Capability Expansion (§3.4). The RQ then continues in degraded mode: agentic search over generic tools, with its claims flagged `data_gap`, which caps their base score at 0.5.
- **Step succeeds.** Record a success (α += 1) and update the latency and cost EWMAs.
- **Description changed.** If the `descriptor_hash` differs at call time, abort the step and quarantine the tool (§2.6).

#### 3.1.7 Prior art and honest limits

- **Prior art.** Typed service composition is old (OWL-S, WSMO). It failed in part because its ontologies were heavy and nobody maintained them. Helios differs in three ways:
  - the vocabulary is small and closed;
  - annotation is model-assisted and validated by probes;
  - the system **falls back to ordinary agentic tool use** when no typed path exists.

  Typed planning is an accelerator and a safety net, not a prerequisite.
- **Main failure mode.** A mis-annotated tool. Mitigations: probes, canaries, annotation confidence, and human-reviewed overlays.
- **Relation to provider-side tool search** (deferred tool loading, BM25/regex tool search). Tool search answers *"which tool?"*. The planner answers *"which chain of tools, cross-validated, within budget?"*. Helios uses provider tool search only inside agentic steps that have many candidate tools.

---

### 3.2 Evidence-Grounded Argumentation Protocol (EGAP): formal multi-agent debate and consensus


**Design principles:**
1. Arguments are **typed** and must cite **verified evidence or a deterministic computation**. Rhetoric without evidence has a capped weight.
2. Aggregation is **formal and deterministic**: a quantitative bipolar argumentation framework under DF-QuAD semantics. LLMs *classify*; they never *vote* on outcomes.
3. **Independence comes first.** Initial positions and initial critiques are generated in isolation, and critics run on a different model family where one is configured.
4. **Disagreement is an output.** *Contested* is a legitimate verdict, and minority reports are kept.
5. **Debate only where it matters**: selection by materiality, plus early termination.

#### 3.2.1 Objects

```python
AttackType = Literal[
    "evidence_quality",    # design, risk of bias, sample size, imprecision
    "external_validity",   # context mismatch: agro-ecology, farming system, institutions, era
    "contrary_evidence",   # other evidence points the other way
    "causal_mechanism",    # implausible or missing mechanism, confounding
    "scope_overreach",     # claim broader than the evidence supports
    "citation_mismatch",   # cited span does not say this
    "numeric_error",       # units, arithmetic, conversion: MUST attach a compute check
    "harm_equity",         # who bears costs and risks; who is excluded
]

class Argument(BaseModel):
    id: str
    debate_id: str
    round: int
    author: str                                   # agent instance id
    kind: Literal["support", "attack", "rebuttal", "concession", "refinement"]
    target: str                                   # existing claim or argument id → graph stays acyclic
    attack_type: AttackType | None = None
    statement: str                                # ≤ 120 words, pivot language
    evidence: list[EvidenceRef] = []              # each carries a source span and verification status
    computation: ComputeRef | None = None         # required for numeric_error
    proposed_refinement: ScopePatch | None = None # for refinement and concession
    rationale: str                                # short, explicit, auditable
    # set by the protocol, never by the author:
    base_score: float | None = None
    edge_weight: float | None = None              # 0 | 0.5 | 1, set by the judge
```

Claims use the `Claim` schema in §5.3: a scoped statement, an effect, evidence, a status, a strength and conditions.

#### 3.2.2 Participants

| Participant | Kind | Job |
|---|---|---|
| Proponents | Specialist agents | Defend claims they proposed, or that they are assigned to advocate |
| Critics | Methodologist, Context-Validity, Harm & Equity (+ domain critics) | Typed attacks |
| Citation Verifier | Pipeline, not a debater | Checks every `EvidenceRef` against its source span |
| Judge | Narrow classifier calls, not a debater | Assigns edge validity and weight; decides whether an argument is novel; decides whether a concession or refinement is substantive |
| Moderator | **Deterministic code** | Runs rounds, enforces limits, computes scores, decides termination |

**How the judge works:**
- It uses structured outputs and a model family different from the proponents' where available.
- For high-materiality claims it makes three independent calls with prompt variants and takes the majority.
- Several current frontier APIs, including current Claude models, no longer accept sampling parameters such as temperature. Robustness therefore comes from independent calls and model diversity, not from sampling settings.

#### 3.2.3 Protocol rounds

```
Round 0  INDEPENDENT POSITIONS
  proponents:  submit claim + evidence bundle + ≤ 3 supports           (cannot see critiques)
  critics:     each drafts ≤ 3 typed attacks independently             (cannot see other critics)
Round r ≥ 1  RESPONSE
  proponents:  for each unanswered attack → rebuttal | concession | refinement
               refinement = new claim version (supersedes) with narrower scope/conditions;
               the judge re-targets existing arguments that still apply
  critics:     ≤ 1 counter per thread per round (second-order attack on a rebuttal)
After every round:
  verify citations → judge edges & novelty → compute base scores → DF-QuAD strengths
  → termination check
Limits: R_max = 3 rounds · ≤ 4 arguments per agent per round · statement ≤ 120 words
```

#### 3.2.4 Scoring

**Base score of an argument:** τ(a) = q(a) · v(a) · c(a)

*q, evidence quality.* The default starting value depends on the design of the cited evidence; each domain pack tunes it:

| Evidence | Starting q |
|---|---|
| Systematic review or meta-analysis with risk-of-bias assessment | 0.90 |
| Randomized controlled trial | 0.80 |
| Official statistics or instrumented measurement (descriptive claims) | 0.80 |
| Quasi-experimental (difference-in-differences, RDD, IV, matched panel) | 0.65 |
| Process-based model output (crop or climate models) | 0.55 |
| Observational with controls | 0.50 |
| Case study, grey literature, expert opinion | 0.35 |
| Local knowledge recorded with consent | 0.60 for descriptive claims · 0.35 for causal claims |

Multiplicative GRADE-style downgrades:

| Concern | Factor |
|---|---|
| Serious risk of bias | ×0.80 |
| Imprecision (CI crosses null, or small n) | ×0.85 |
| Inconsistency across studies | ×0.85 |
| Outside the recency policy | ×0.90 |

Indirectness is handled separately, by *c*.

*v, citation verification:*

| Result | v |
|---|---|
| Span entails the statement | 1.0 |
| Span is relevant but weaker or hedged | 0.5 |
| Span does not support the statement | 0 |

A v of 0 rejects the argument and logs a calibration penalty against its author.
- Arguments with no evidence (pure reasoning) are capped at τ ≤ 0.30.
- A `numeric_error` attack backed by a **passing deterministic computation** gets q = 0.95, because it is verifiable.

*c, applicability to the target context* (0.3–1.0). It is the weighted similarity between the evidence's context and the claim's scope across:
- agro-ecological zone (e.g. FAO GAEZ class);
- farming system and crop;
- socio-economic band (income group, farm-size class);
- institutional setting (input markets, insurance, extension);
- era.

It is computed from structured metadata, and the judge may adjust it by ±0.1 with a stated reason. It is 1.0 when the claim is scoped to the evidence's own context.

**Claim base score.** The best directly cited evidence sets it: τ(C) = maxᵢ qᵢ·vᵢ·cᵢ. This follows GRADE's "start from the best available design". Additional evidence enters as *support* arguments.

**Edge weight** w(e) ∈ {0, 0.5, 1}. The judge sets it based on whether the relation actually bears on its target. Edges with w = 0 stay in the record but do not propagate.

**Strength aggregation: DF-QuAD** (Rago, Toni, Aurisicchio & Baroni, KR 2016), extended with edge weights. With every w = 1 it reduces to standard DF-QuAD.

```
F(v₁..vₙ) = 1 − Π(1 − vᵢ)            F(∅) = 0
v_a = F({ w(e)·σ(a) : a attacks x })     v_s = F({ w(e)·σ(s) : s supports x })
σ(x) = τ(x) − τ(x)·(v_a − v_s)        if v_a ≥ v_s
σ(x) = τ(x) + (1 − τ(x))·(v_s − v_a)  otherwise
```

New arguments may only target nodes that already exist, so the graph is **acyclic by construction**. Strengths are computed in one deterministic pass in reverse topological order, and the same record always yields the same verdict.

**Verdict bands** (defaults; each domain pack may tune them):

| Condition | Verdict |
|---|---|
| No evidence-backed support | **Insufficient evidence** (whatever σ is) |
| σ ≥ 0.75, and no unanswered attack with w·σ ≥ 0.4 | **Accepted (strong)** |
| 0.60 ≤ σ < 0.75 | **Accepted**, or **Accepted with conditions** if refinements were adopted |
| 0.45 ≤ σ < 0.60, or any unanswered *critical* attack (w·σ ≥ 0.5) | **Contested**: both sides are reported |
| σ < 0.45 | **Not supported** |

Each band maps to calibrated, locale-specific uncertainty language at localization time (§3.6.4).

#### 3.2.5 Early termination

The moderator stops debating a claim after round *r* if **any** of these hold:
1. **Convergence:** |σᵣ − σᵣ₋₁| < ε (0.02), and the verdict band is the same as in round r−1.
2. **Exhaustion:** novelty rate < 0.25, i.e. the judge marks fewer than a quarter of this round's new arguments as non-redundant.
3. **Decisiveness:** the *flip potential* Φ = 0. Φ is the largest band change any single unanswered attack could cause if it were given w = 1 and left unrebutted. Computing it means re-running DF-QuAD hypothetically, which costs no tokens.
4. **Hopelessness:** σ < 0.30, and no evidence-backed rebuttal is pending.
5. **Budget:** the debate's budget slice is spent. The verdict is the current band, marked `terminated: budget`.
6. **Cap:** r = R_max.

**Which claims are debated at all** is decided by materiality. A claim is debated if:
- it feeds a draft recommendation (from the SynthesisDoc dependency graph);
- or it belongs to a `Contention`;
- or τ ∈ [0.35, 0.80] and it is not a descriptive claim backed by official statistics;
- or a human flagged it.

The expectation is 15–30 debated claims out of 60–150 extracted per inquiry *(illustrative)*. Claims that are not debated still go through citation verification.

#### 3.2.6 Scoring agents and resisting collusion

- **Critic quality:** the *validated-attack rate*, i.e. the share of attacks with w ≥ 0.5 that lower σ by ≥ 0.05 and survive rebuttal, minus the *spurious-attack rate* (w = 0).
- **Proponent quality:** the acceptance rate of proposed claims, with penalties for `citation_mismatch` (v = 0).
- **Calibration:** on eval tasks with expert-adjudicated claims, compute the Brier score of σ against expert verdicts. This is used **offline** to tune the q tables and band thresholds for each domain pack. It is never used to re-weight agents in the middle of a live run, which keeps runs reproducible.
- **Guards against sycophancy and collusion:**
  - "no free concessions": the moderator rejects a concession that cites no new evidence or stated reason;
  - proponents never see σ during a debate;
  - judge prompts never reveal which side is ahead;
  - argument order is shuffled before judging;
  - the same agent instance can never be both proponent and judge.

#### 3.2.7 Outputs

A `DebateRecord` contains:
- the argument DAG, with every base score, edge weight and rationale;
- σ trajectories for each round;
- the termination reason, verdict and conditions;
- a **minority report**: the strongest unrebutted attack, summarized;
- the cost.

Each record is committed to the world model and linked from the "Why?" panel.

#### 3.2.8 Why this should beat naive debate, and how we will know

We expect gains from three places:
1. *Evidence gating plus citation verification*, which removes the most common synthesis error: sentences their sources don't support.
2. *Typed external-validity attacks*, which target the most common domain error in development evidence: transferring results across contexts.
3. *Conditional acceptance*, which turns "it depends" into explicit, usable conditions.

The protocol is evaluated against self-consistency at **matched cost** (§11). If it does not win on the subset of material claims, the default configuration shrinks to verification only plus a single critique round, and the full protocol becomes opt-in.

---

### 3.3 Persistent, versioned shared world models as MCP resources

#### 3.3.1 What a world is

A **world** is a named, licensed, versioned knowledge base for a domain or region (e.g. `sea-agri-climate`). It contains:
- entities;
- claims, with scope, effect and evidence;
- evidence items, with source spans;
- arguments and debate records;
- references to content-addressed datasets (time series, raster subsets, tables);
- assumptions;
- views.

A world's visibility is `public`, `tenant`, or `private`. An inquiry forks a **run branch** from `main` of one or more worlds and proposes a merge when it finishes.

#### 3.3.2 Storage: event-sourced Merkle commits

- **Patches.** Every change is a `Patch`, a list of typed operations, committed to a branch:
  - entities: `AddEntity`, `UpdateEntityFields`, `AddAlias`, `MergeEntities(sameAs)`, `SplitEntity`;
  - evidence and claims: `AddEvidence`, `AddClaim`, `SupersedeClaim`, `RetractClaim`;
  - debate: `AddArgument`, `AttachDebateRecord`;
  - other: `AddDatasetRef`, `AddAssumption`, `ResolveContention`.
- **Commits.**

```
Commit.id = sha256(JCS({parents: [1..2], patch_hash, author, run_id, created_at, message}))
```

  Commits are signed with the deployment key. Claim versions, arguments and evidence are immutable and content-addressed. Branches are mutable references (name → commit).
- **Materialized views.** A projector incrementally updates a materialized view of each branch head in Postgres: `wm_entity`, `wm_claim_current`, `wm_evidence`, `wm_argument`, `wm_edge`. These carry pgvector embeddings and **PostGIS scope geometries** for search and overlap queries. Historical commits are readable by replaying from the nearest checkpoint (one every 1,000 commits). Such reads are slow but rare, and they make every citation reproducible.
- **Why event sourcing:**
  - audit falls out of the design;
  - branching is cheap (it is only references);
  - merges are deterministic;
  - time travel supports reproducibility.

#### 3.3.3 Exposure over MCP (`helios-world` server)

**Resources** are read-only by MCP design. URI templates follow RFC 6570.

| URI template | Content | MIME type |
|---|---|---|
| `helios://worlds` | Worlds visible to the caller | `application/json` |
| `helios://worlds/{world}` | License, maintainers, branches, merge policy, stats | `application/vnd.helios.world+json` |
| `helios://worlds/{world}@{ref}/claims/{claim_id}` | Claim version at `ref` | `application/vnd.helios.claim+json` |
| `helios://worlds/{world}@{ref}/entities/{entity_id}` | Entity | `application/vnd.helios.entity+json` |
| `helios://worlds/{world}@{ref}/evidence/{evidence_id}` | Evidence item, with span and source link | `application/vnd.helios.evidence+json` |
| `helios://worlds/{world}@{ref}/debates/{debate_id}` | Debate record | `application/vnd.helios.debate+json` |
| `helios://worlds/{world}@{ref}/views/evidence-map{?concept,region}` | Evidence map (practice × outcome × context) | `application/vnd.helios.view+json` |
| `helios://worlds/{world}/commits/{commit_id}` | Commit and patch | `application/vnd.helios.commit+json` |
| `helios://worlds/{world}/branches/{branch}` | Branch head | `application/json` |

- `{ref}` is a branch name or a commit hash. **Deliverables always cite `@<commit>`**, which never changes.
- Commit-addressed reads return a long `ttlMs`, with `cacheScope: "public"` for public worlds. Branch-addressed reads return a short `ttlMs` (10 s), and clients can watch for changes through `subscriptions/listen` with `resourceSubscriptions`.
- Clients get argument completion (`completion/complete`) for `world`, `ref` and `claim_id`.

**Tools** cover writes and structured queries:

| Tool | Behavior |
|---|---|
| `wm_query(world_ref, query)` | Typed query DSL: concepts, scope intersection, status, strength range, evidence tier, full-text and vector search. **Never raw SQL.** |
| `wm_propose_patch(branch, patch)` | Validated against JSON Schema and invariants: a claim must cite ≥ 1 evidence item; scope must resolve; immutable objects cannot be edited. Allowed only on branches the caller's grant covers. |
| `wm_fork(world, from_ref, branch)` | Creates a run or working branch |
| `wm_diff(a_ref, b_ref)` | Structural and semantic diff |
| `wm_open_merge_request(source, target, summary)` | Starts the gated merge workflow |
| `wm_explain(claim_ref)` | Lineage summary, also used by the "Why?" panel |

#### 3.3.4 Conflict resolution

| Conflict | Detection | Resolution |
|---|---|---|
| **Structural**: the same field edited on both branches | 3-way merge against the merge base | Set-valued fields (aliases, evidence lists, tags) use OR-set union with tombstones. Scalar fields use **source-precedence rules** from an authoritative-source registry: a national statistics office outranks an international aggregate for national figures, and a newer vintage from the same source wins. Anything else becomes a `ConflictMarker` for a curator. |
| **Semantic**: claims disagree | Contradiction detector (below) | **Never overwrite.** Create a `Contention` and resolve it by EGAP over the *union* of both argument graphs. Possible outcomes: one claim stands and the other is not supported, or a **conditional resolution** that keeps both with refined, non-overlapping scopes. |
| **Identity**: duplicate entities | Canonical IDs (Wikidata, AGROVOC, geoBoundaries) + embedding similarity + model check | A reversible `sameAs` merge; the canonical ID is chosen by authority ranking; `SplitEntity` undoes it |

**Key property.** Evidence and arguments are append-only, so merging two branches' argument graphs is a **set union**, and claim strengths are *recomputed* deterministically afterwards. A "strength conflict" therefore cannot exist. Only changes to claim *content* (supersessions) can conflict, and those become Contentions.

**Contradiction detection.** It runs on every proposed claim and on every merge:
1. **Candidates:** claims with the same subject and outcome concept IDs, plus the 20 nearest neighbors by embedding.
2. **Scope overlap:** spatial overlap (`ST_Intersects` on scope geometries, or admin-hierarchy containment), temporal overlap, and population or farming-system overlap.
3. **Conflict:** opposite effect directions, or non-overlapping confidence intervals for the same metric.
4. **Confirmation:** an NLI check by a small model (contradiction / entailment / neutral), with a rationale.
5. **Output:** a `Contention{claims, kind: direct | magnitude | scope, evidence}`.

**Merge policy** is stored per world and readable as a resource:

```yaml
merge_policy:
  require_validator_signoff: true
  require_debate_for: [contested, contention]
  human_approval: maintainers        # none | tenant_admin | maintainers (2 approvals for public worlds)
  max_unresolved_contentions: 0
  license_check: true                # evidence licences must be compatible with the world licence
```

#### 3.3.5 Living evidence

- **The Curator agent** runs on a schedule and re-queries scholarly sources for each world's concepts, filtered by publication date. It flags claims whose evidence base has changed: a new systematic review, a contrary study, or a **retraction**, detected through Crossref metadata, which includes the Retraction Watch database Crossref made openly available. Each flag opens a re-evaluation task.
- **Dates on claims.** A claim carries a `valid_time` (the period its scope covers) and an `evidence_vintage`. Views can filter by "as of" date.

#### 3.3.6 Interoperability

- **Export:**
  - JSON-LD using PROV-O (provenance), SKOS (concepts) and schema.org (datasets and creative works);
  - nanopublication-style bundles for each claim (assertion + provenance + publication info) for linked-data consumers.
- **Import:** signed commits from other Helios instances, as part of federation in Milestone 3.

---

### 3.4 Agent-generated MCP server proposals and scaffolding

#### 3.4.1 Detecting gaps and measuring demand

- **Sources:** `CapabilityGap` events from the planner, repeated tool failures, and explicit requests from users ("connect to portal X").
- **Clustering.** Gaps are grouped by (goal type, coverage region, data domain) into a `GapCluster` with a demand score:

```
demand = Σ over blocked RQs (materiality × recency decay)
```

- **Who acts.** Maintainers triage the top clusters every week. The Capability Expansion agent works only on clusters above a threshold, or when asked explicitly.

#### 3.4.2 Helios Capability Proposal (HCP)

```yaml
hcp_version: 1
id: hcp_2026_0142
title: "Thailand open agricultural statistics: typed provincial indicators"
gap_cluster: gc_00731                     # demand evidence: e.g. 14 blocked RQs across 9 runs
proposed_server:
  name: io.github.helios-collective/th-agri-stats
  transport: streamable-http
  protocol_versions: ["2026-07-28", "2025-11-25"]
  upstream:
    - kind: ckan                          # national open-data portal (CKAN API)
      base_url: "<portal URL found while drafting; reviewer verifies>"
      datasets: ["<dataset ids found while drafting>"]
      terms_of_use_url: "<captured while drafting>"
  data_license: "LicenseRef-to-verify"    # a human MUST confirm before activation
  auth: none
  rate_limits: { requests_per_second: 1 }
tools:
  - name: get_indicator
    title: Agricultural indicator by province and year
    annotations: { readOnlyHint: true, idempotentHint: true, openWorldHint: true }
    input_schema_ref: schemas/get_indicator.input.json
    output_schema_ref: schemas/get_indicator.output.json
    semantics:
      inputs:  [{ param: /properties/province, type: "geo:AdminArea[THA;1]" },
                { param: /properties/year,     type: "time:Year" }]
      outputs: [{ param: /properties/value,    type: "stat:Indicator[irrigated_area; unit=rai]" }]
tests:
  probes:   [{ args: { province: "Khon Kaen", year: 2023 }, expect: { schema_valid: true } }]
  fixtures: { recorded: true }            # VCR-style cassettes, replayed in CI without network
risk_assessment:
  personal_data: none
  injection_surface: "dataset descriptions are free text → returned as untrusted content"
  egress_hosts: ["<portal host>"]
reviewers_required: 2
```

#### 3.4.3 Generating the scaffold: as little free-form code as possible

1. **A deterministic `copier` template** for Python (official MCP SDK 2.x) or TypeScript (official SDK). It includes:
   - a stateless Streamable HTTP server and stdio entry point;
   - `server/discover` metadata;
   - OpenTelemetry tracing that honors `traceparent` in `_meta`;
   - a probe file and conformance tests;
   - a distroless, non-root Dockerfile and a CI workflow.
2. **OpenAPI-driven clients.** When the upstream API publishes OpenAPI, generate a typed client from it. Then hand-shape a *few task-shaped tools*, never one tool per endpoint.
3. **LLM-written code is limited** to:
   - adapter functions that map upstream responses to the output schema;
   - plain-language tool descriptions, linted for injection-like patterns;
   - unit tests built from recorded fixtures.

   This runs as a code-and-test loop **inside a sandbox**: a coding-agent harness such as the Claude Agent SDK, or a plain model plus a test runner. During fixture recording, the only network access allowed is to the declared upstream hosts.
4. **Lint-enforced constraints:**
   - no `eval`/`exec`, no subprocess calls, no dynamic imports;
   - no writes outside a temp directory;
   - dependencies pinned with hashes;
   - dependency licences on an allowlist (MIT, BSD, Apache-2.0, MPL-2.0, ISC, …).

#### 3.4.4 Automated verification in a gVisor sandbox

| Check | Tooling (examples) | Gate |
|---|---|---|
| Build and unit tests | `uv`, `pytest` | Pass |
| MCP conformance | MCP Inspector (CLI mode) and the official conformance scenarios where they cover the feature; Helios contract tests (`server/discover`, deterministic `tools/list`, `resultType`, error codes, `outputSchema` validity) | Pass |
| Output conformance | Replay fixtures; validate `structuredContent` against `outputSchema` | 100% |
| Semantic annotations | Probe outputs parse as the declared lattice types | Pass |
| Security | Semgrep, Bandit, osv-scanner, gitleaks, Trivy (image) | No high or critical findings |
| Description lint | Injection heuristics + classifier on `title`/`description` | No flags |
| Egress | Network-namespace allowlist = declared hosts only | Holds |
| Licences | Dependency licences checked automatically; the data licence and ToS **confirmed by a human** | Human sign-off |

#### 3.4.5 Human review and lifecycle

```
draft → verified → in_review → approved (probation) → trusted → deprecated → retired
```

- **The pull request.** The proposal is opened as a PR in `helios-community-servers`, or in a tenant's private repository. It contains the HCP, the generated code, the verification report, the demand evidence, and provenance links to the runs that needed the server.
- **Approval.** Two maintainers approve for the public registry; a tenant admin approves for private use. Reviewers must explicitly confirm the data licence and the ToS.
- **Probation.**
  - Trust tier 0.3.
  - At most 5% of traffic where alternatives exist.
  - Hourly canaries.
  - Promoted to `trusted` after 30 days or 500 successful calls with < 2% errors.
- **Agents never** deploy servers, merge PRs, hold publishing credentials, or publish to the official MCP Registry. Maintainers publish under the project's namespace.

#### 3.4.6 Explicitly out of scope

- Scraping sites whose ToS prohibit it.
- Getting around authentication.
- Servers with write access or side effects.
- Personal-data sources, without a separate data-protection review.

---

### 3.5 Provenance graph: every tool call, belief and consensus step

#### 3.5.1 Model (compatible with W3C PROV)

- **Entities:**
  - specs and plans (`InquirySpec`, `ResearchPlan`, `ToolPlan`);
  - tool results and documents with their spans;
  - knowledge objects (`EvidenceItem`, claim versions, arguments, `DebateRecord`, commits);
  - outputs (`SynthesisDoc`, `LocalizedArtifact`, deliverables).
- **Activities:** model calls, tool calls, resource reads, plan compilation, debate rounds, scoring, merges, localization stages, human reviews.
- **Agents:** agent instances (role@version, model ID, prompt hash), humans (pseudonymous IDs), organizations, and MCP servers (`name@version` + descriptor hash).
- **Relations:** `used`, `wasGeneratedBy`, `wasDerivedFrom`, `wasAttributedTo`, `wasAssociatedWith`, `actedOnBehalfOf`, `wasInformedBy`.

#### 3.5.2 Event schema

```python
class ProvEvent(BaseModel):
    id: str                                   # ULID
    tenant_id: str
    run_id: str
    seq: int                                  # monotonic within a run
    type: Literal["model.call", "tool.call", "resource.read", "plan.compiled", "claim.proposed",
                  "evidence.verified", "argument.added", "debate.round", "debate.closed",
                  "commit.created", "merge.completed", "l10n.stage", "review.decision",
                  "budget.charge", "policy.decision", "capability.gap",
                  "capability.discovered",             # server/discover + tools/list
                  "branch.forked", "deliverable.rendered"]  # world branch created; deliverable produced
    actor: ActorRef                           # agent instance | human | system component
    activity: dict                            # typed per event type: model id + effort, tool_ref + descriptor_hash, …
    inputs: list[EntityRef]                   # content hashes + URIs
    outputs: list[EntityRef]
    started_at: datetime
    ended_at: datetime
    cost: Cost | None                         # tokens (input / output / cache read / cache write), USD, latency
    trace: TraceContext                       # W3C traceparent, also propagated to MCP servers via _meta
    prev_hash: str                            # previous event in this run (hash chain)
    event_hash: str                           # sha256(JCS(event minus event_hash and signature))
```

- **Payloads** (prompts, responses, tool results, documents) live in content-addressed object storage at `sha256/ab/cd/<hash>`, compressed with zstd. When they include tenant-private or personal data, they are encrypted with per-tenant or per-subject keys.
- **Storage.** Events are append-only rows in a monthly-partitioned `prov_event` table. Edges go to `prov_usage(activity, entity)` and `prov_generation(entity, activity)` for lineage queries.

#### 3.5.3 Integrity

- **Chains and roots.** Each run is a hash chain. Every day, a **Merkle root** is computed over each tenant's run heads and signed with the deployment's Ed25519 key. Optionally (Milestone 3), the root is anchored in a public transparency log such as Sigstore Rekor.
- **Verification.** `helios prov verify <run_id>` recomputes the chain, the payload hashes and the signatures.
- **Erasure without breaking audit (crypto-shredding).** Destroying a subject's key makes their payloads unreadable while the hashes keep the chain verifiable. This reconciles audit trails with erasure rights under data-protection laws (GDPR, Thailand's PDPA, Indonesia's PDP Law, Vietnam's Decree 13/2023, the Philippines' Data Privacy Act).

#### 3.5.4 Lineage queries and the "Why?" panel

```sql
-- Everything a claim version was derived from, up to 12 hops back
WITH RECURSIVE lineage(entity, depth) AS (
    SELECT CAST(:claim_ref AS text), 0
  UNION
    SELECT u.entity, l.depth + 1
    FROM lineage l
    JOIN prov_generation g ON g.entity = l.entity      -- the activity that produced it
    JOIN prov_usage      u ON u.activity = g.activity  -- what that activity consumed
    WHERE l.depth < 12
)
SELECT DISTINCT entity, min(depth) AS depth FROM lineage GROUP BY entity ORDER BY depth;
```

Clicking "Why?" on any sentence of a deliverable traces this path:
1. the sentence's claim references;
2. the claim version at its pinned commit;
3. the evidence spans, with links to the sources;
4. the debate summary: key attacks and rebuttals, σ trajectory, verdict, conditions;
5. the tool calls that retrieved the evidence, and the agents and models involved;
6. the world commit and the run ID.

#### 3.5.5 Replay and drift

- **Record/replay.** Helios re-executes the orchestration with recorded model and tool outputs; DBOS already persists step outputs. It must reproduce the same plans, verdicts and `SynthesisDoc` **byte for byte**, and CI runs this as a regression test.
- **Live re-execution.** Helios runs the same `InquirySpec` against today's tools and models and produces a **drift report**: changed sources, changed claim strengths and verdicts, changed recommendations.
- **Reproducibility comes from recording, not from seeds.** Frontier APIs do not guarantee deterministic sampling, and current Claude models no longer accept sampling parameters at all.
- **What is recorded about reasoning:** inputs, outputs, and any reasoning *summaries* the provider returns. Agents must also emit explicit, short `rationale` fields in their structured outputs. Audit relies on those fields, never on hidden chain-of-thought.

#### 3.5.6 Export

**RO-Crate (Workflow Run Crate profile)** produces a zip containing:
- `ro-crate-metadata.json` (JSON-LD);
- the deliverables and the `SynthesisDoc`;
- claim and evidence JSON;
- PROV-JSON for the run;
- a payload hash manifest;
- an environment manifest: Helios version, registry snapshot, role-template versions, model IDs.

Users can deposit the crate in a repository such as Zenodo to get a DOI.

---

### 3.6 Adaptive localization layer


#### 3.6.1 Principle: localize presentation, never evidence

- **One source of truth.** The `SynthesisDoc` is language-neutral, and every sentence in it is bound to claims.
- **What localization may change:** language, register, structure, examples, units, calendars, channel formatting, and the wording of uncertainty.
- **What it must not change:** claim content, numbers, conditions or verdicts. A mechanical invariant checker enforces this.
- **Context adaptation is a separate job.** Deciding which recommendation suits which context is the Synthesizer's work, conditioned on scope. Localization does not do it.

#### 3.6.2 Locale profile

```python
class LocaleProfile(BaseModel):
    locale: str                        # BCP 47: "th-TH", "lo-LA", "km-KH", "vi-VN", "id-ID", "fil-PH", "sw-KE", ...
    script: str | None = None          # ISO 15924 when non-default (e.g. "Arab" for Jawi Malay)
    calendar: str = "gregorian"        # CLDR calendar id: "buddhist", "islamic-umalqura", ...
    numbering: str = "latn"            # CLDR numbering system: "latn", "thai", "arab", ...
    units: UnitPolicy                  # e.g. land area: primary "rai", secondary "ha"
    audience: Literal["farmer", "extension_worker", "program_staff", "policy_maker",
                      "researcher", "student", "general"]
    expertise: Literal["novice", "practitioner", "expert"]
    reading_level: str                 # band defined by the locale style guide, e.g. "basic"
    channel: Literal["print_a5", "print_a4", "web", "pdf_brief", "sms", "ivr_script", "slides", "json"]
    presentation: Literal["case_first", "principle_first", "qa", "stepwise", "narrative"]
    style_guide: str                   # resource URI of a partner-authored, versioned style guide
    glossaries: list[str]              # resource URIs: AGROVOC-derived + community glossaries
    uncertainty_lexicon: str           # resource URI: verdict band → calibrated phrases (+ icons)
    review_policy: Literal["none", "spot_check", "required"]
```

#### 3.6.3 Pipeline

1. **Content selection.** Pick the claims, conditions and examples that matter for this audience. Rank examples by *evidence distance* to the user's context (same province, then same agro-ecological zone, same country, same region, elsewhere) and label each example with its distance.
2. **Structure plan.** Choose a template from the library, indexed by audience × channel × locale. Examples:
   - a field guide (A5, 8 pages: the problem → 3 practices → when and how → costs → who to contact);
   - a policy brief (2–4 pages plus an evidence table);
   - an SMS series (segments of ≤ 67 characters for UCS-2 scripts);
   - an IVR script.
3. **Generate directly in the target language** from the structured `SynthesisDoc`, with terminology forced from glossaries: AGROVOC's multilingual labels as the base, community glossaries as overrides. Helios does not generate a whole document and then translate it, because translation errors compound. For languages where the model is weak, it falls back to pivot generation, then a specialized MT model (e.g. MADLAD-400 or Opus-MT, whichever scores better for the language pair), then **mandatory human review**.
4. **Locale formatting** through ICU/CLDR (Babel/PyICU):
   - numbers and dates (e.g. Buddhist Era years for `th-TH`: 2026 CE = **2569 BE**);
   - units (land area in rai with hectares in parentheses; 1 rai = 1,600 m²);
   - currency.
5. **Invariant check: mechanical first, model second.**
   - Extract the invariants from the `SynthesisDoc`: quantities (value, unit, range), dates and windows, conditions (if/unless), negations, verdict bands, named programs and agencies.
   - Parse the localized text with locale-aware number and unit parsing. Unit conversions must be **exactly** right: "5–10% of a 15-rai farm" must become "0.75–1.5 rai".
   - A structured model check classifies each condition, negation and hedge as preserved, altered or missing.
   - Safety-critical statements (chemical doses, financial commitments, health) are spot-checked by back-translation.
   - On any violation, regenerate the affected segment (at most twice), then send it to a human reviewer.
6. **Length and readability.** Channel budgets are enforced: the SMS segment budget, and page count measured by the renderer. Readability is rated by a model against the locale style guide, because formula-based readability metrics don't exist for many languages.
7. **Rendering.** HTML/PDF via Typst or WeasyPrint with Noto fonts. Thai, Lao, Khmer and Burmese have no spaces between words and need dictionary-based line breaking, so CI renders golden samples for each locale and diffs them.
8. **Review routing.** Follow the `review_policy`, overridden upward by risk: anything involving money, chemicals or health requires review. Reviewers are native-speaking practitioners from partner organizations. **Their edits become pull requests to glossaries and style guides** (versioned resources). That is how the Localization agent's procedural memory improves: through reviewed changes, never through self-modification.

#### 3.6.4 Adapting reasoning style without stereotypes

- **Presentation strategies:** case-first (open with a local example), principle-first, Q&A, stepwise, narrative.
- **Defaults** come from **partner-authored locale style guides and explicit user choices**. Helios does not hard-code national-culture stereotypes. Alternatives are A/B tested with local reviewers (§11).
- **Uncertainty language.** Each locale has a calibrated lexicon that maps verdict bands to phrases, modeled on IPCC calibrated language, with reviewed translations. Researchers get numeric strengths and confidence intervals; farmers get verbal phrasing plus a three-level icon.
- **Expertise:**
  - *novice*: fewer claims, explicit steps, glossary boxes;
  - *expert*: evidence tables, effect sizes, links to debates and to the provenance bundle.

#### 3.6.5 Measuring quality

- MQM-style error annotation by professional reviewers: accuracy, terminology, fluency, locale conventions, style.
- The invariant-violation rate.
- Reviewer edit distance.
- Task-based usability tests with the target audiences (§11).

---

## 4. Agent Roles & Hierarchy

### 4.1 Hierarchy

```
Tier 0   ORCHESTRATOR AGENT (1 per inquiry): plan, team, budget, re-planning, escalation
             │
Tier 1   WORKSTREAM LEADS (optional; only when the plan has > 4 RQs; max 3, each a scoped mini-orchestrator)
             │
Tier 2   DOMAIN SPECIALISTS (≤ 6)  │  CRITICS / VALIDATORS (≤ 4)  │  SYNTHESIZER (1)  │  LOCALIZATION (1 per locale family)

On-demand service agents (outside the roster):  CAPABILITY EXPANSION · CURATOR · INTAKE
Deterministic services (code, not agents):      Debate Moderator · Citation Verifier pipeline · Numeric/Unit Checker ·
                                                Budget Ledger · Invariant Checker · Team Composer solver
```

**Hard limits:**
- at most 2 tiers below the Orchestrator;
- at most 14 agent instances per inquiry;
- only the Orchestrator creates agents; workstream leads may request up to 3 children each, within their delegated budget;
- no agent can raise its own budget.

These limits rule out runaway recursion, which is the most common way multi-agent systems blow up their costs.

### 4.2 Role catalog

Default model bindings below are for the *Claude quality profile* (§6.4). Every binding is configuration, not code.

| Role | Responsibilities | Main outputs | Tool access (semantic families) | Default binding |
|---|---|---|---|---|
| **Orchestrator** | Interpret the `InquirySpec`; HTN decomposition with domain-pack methods; estimate RQ complexity and skills for the composer; monitor; re-plan; escalate; apply the materiality rule; summarize the run. Routine coordination is deterministic code; the LLM is used only for planning decisions. | `ResearchPlan`, re-plan decisions with rationale, `Escalation`s | `kg:*`, `geo:resolve*`, `wm_query` | `claude-opus-5-5`, effort `high` |
| **Workstream Lead** *(optional)* | Orchestrator duties for a cluster of RQs | Sub-plans, progress reports | as Orchestrator | `claude-opus-5-5`, effort `high` |
| **Domain Specialists** (multiple; each a role template in a domain pack) | Execute tool plans; fill agentic steps (queries, document choice); extract evidence with spans; propose scoped claims; defend claims as proponents | `EvidenceItem`s, `ClaimProposal` patches, data products, debate arguments | Per role: e.g. Climate Hazard Analyst → `climate:*`, `geo:*`, `compute:*`; Agronomist → `bib:*`, `kb:*`, `geo:soil*` | `claude-opus-5-5`, effort `medium` (`low` for search-only steps) |
| **Methodologist** (critic) | Study design, statistics, risk of bias, GRADE-style downgrades | `evidence_quality`, `causal_mechanism` and `numeric_error` attacks | `bib:*`, `compute:*` | Different model family if configured; else `claude-opus-5-5`, effort `high` |
| **Context-Validity Critic** | External validity: transferability to the target agro-ecology, farming system, institutions and era | `external_validity`, `scope_overreach` attacks | `geo:*`, `stat:*`, `wm_query` | Different family if configured; else `claude-opus-5-5`, effort `medium` |
| **Harm & Equity Critic** | Distributional effects; excluded groups (landless, women, older farmers, ethnic minorities, migrants); maladaptation; do-no-harm | `harm_equity` attacks; required conditions | `bib:*`, `stat:*` | Different family if configured; else `claude-opus-5-5`, effort `medium` |
| **Data Quality Validator** | Checks data products for coverage gaps, units, anomalies and whether the resolution is adequate | Data-quality reports, `numeric_error` attacks | `compute:*`, `ts:*`, `raster:*` | `claude-opus-5-5`, effort `low` |
| **Synthesizer** | Builds an Evidence-to-Decision frame for each strategy option: benefits, harms, certainty, resources, equity, acceptability, feasibility, conditions, monitoring indicators. Writes the claim-bound `SynthesisDoc`. | `SynthesisDoc` | `wm_query`, `helios-prov` resources | `claude-opus-5-5`, effort `high` |
| **Localization** | §3.6 pipeline for one locale family | `LocalizedArtifact`s, invariant reports, glossary PR proposals | `translate:*`, `kg:concept_labels`, locale resources | `claude-opus-5-5`, effort `medium` (+ MT fallback) |
| **Capability Expansion** | §3.4: gap analysis, HCP drafting, sandboxed scaffolding, verification, PR | `ServerProposal`, scaffold, `VerificationReport` | Registry read; sandbox only | `claude-opus-5-5`, effort `high` |
| **Curator** | Maintains worlds: entity resolution, staleness, retraction checks, re-evaluation tasks (scheduled) | Maintenance branches, re-evaluation tasks | `bib:*`, `kg:*`, `wm_*` | `claude-opus-5-5`, effort `low` |
| **Intake** | Drafts the `InquirySpec`; asks at most 5 clarification questions, presented as a form | `InquirySpec` draft | `kg:*`, `geo:resolve*` | `claude-opus-5-5`, effort `medium` |

**Example specialist roster for the agri-climate domain pack v1:**
- Climate Hazard Analyst
- Agronomy & Cropping Systems
- Water & Land Management
- Agricultural Economist
- Social & Institutional Analyst
- Geospatial & Remote Sensing Analyst
- Policy & Programs Specialist

**How the Citation Verifier pipeline works.**
1. Locate the span: exact quote match, then fuzzy match, then semantic match within the source document.
2. Classify entailment with a structured output (verified / partial / unsupported), keeping the span as evidence.
3. With Claude models, there is an optional speed-up: document blocks with `citations: {enabled: true}` return exact `char_location`/`page_location` spans. The Citations feature cannot be combined with `output_config.format` (structured outputs), so citation-bearing calls and structured classification calls are kept separate.

### 4.3 Communication protocol: Helios Message Protocol (HMP)

**Principles:**
1. **Typed envelopes.** Each payload is validated against a versioned JSON Schema.
2. **Content by reference.** Large content is passed as `helios://` resource URIs, never inline.
3. **Every message is persisted** and is part of provenance.
4. **Durable mailboxes.** Delivery uses DBOS `send`/`recv`, keyed by agent instance and topic.
5. **Star topology.** Agents never message each other freely. The Orchestrator, or the Moderator during a debate, routes every message. That keeps the communication graph bounded and auditable.

```python
class HMPEnvelope(BaseModel):
    msg_id: str                      # ULID
    run_id: str
    schema: str                      # e.g. "hmp/ClaimProposal@1"
    sender: str                      # agent instance id | "orchestrator" | "moderator"
    recipient: str                   # agent instance id | "role:<role_id>" | "orchestrator" | "moderator"
    in_reply_to: str | None = None
    plan_node: str | None = None     # RQ or plan-step id
    refs: list[str] = []             # helios:// URIs (world objects, artifacts)
    budget_ctx: BudgetCtx            # remaining slice visible to the recipient
    trace: TraceContext              # W3C traceparent
    created_at: datetime
    payload: dict                    # validated against `schema`
    payload_hash: str
```

| Message | From → To | Purpose | Key payload fields |
|---|---|---|---|
| `TaskAssignment` | Orchestrator → any role | Assign an RQ or step | `rq_id`, `objective`, `acceptance_criteria`, `tool_plan_ids`, `deadline`, `budget` |
| `ProgressReport` | Any → Orchestrator | Status and blockers | `status`, `steps_done`, `blockers` |
| `EvidenceBundle` | Specialist → Orchestrator | Evidence extracted (already written to the run branch) | `evidence_refs`, `coverage_notes` |
| `ClaimProposal` | Specialist → Orchestrator | New or updated claims | `patch_ref`, `claim_refs`, `materiality_hints` |
| `ReviewRequest` | Orchestrator → Critic | Ask for critique | `claim_refs`, `focus` (attack types), `round` |
| `ArgumentSubmission` | Proponent/Critic → Moderator | Debate move | `arguments: list[Argument]` |
| `DebateUpdate` | Moderator → participants | Round results (proponents never see σ) | `open_attacks`, `round`, `limits` |
| `CapabilityGapReport` | Planner/Specialist → Orchestrator | Unmet capability | `goal_type`, `constraints`, `attempts` |
| `BudgetRequest` / `BudgetDecision` | Agent ↔ Orchestrator | Ask for more budget | `amount`, `justification` / `granted`, `new_cap` |
| `Escalation` | Agent/Orchestrator → human queue | Needs a human decision | `question`, `options`, `deadline`, `default_if_timeout` |
| `SynthesisRequest` / `SynthesisDraft` | Orchestrator ↔ Synthesizer | Drafting | `claim_set`, `etd_frame` / `synthesis_doc_ref` |
| `LocalizationRequest` / `LocalizedArtifactReady` | Orchestrator ↔ Localization | Deliverables | `synthesis_ref`, `locale_profile` / `artifact_ref`, `invariant_report` |

**Task lifecycle (state machine):**

```
ASSIGNED → ACCEPTED → IN_PROGRESS → SUBMITTED → UNDER_REVIEW → DONE
                         │    ▲                      │
                         ▼    │                      ▼
                       BLOCKED ─► ESCALATED     REVISION_REQUESTED → IN_PROGRESS
          (deadline or budget exhausted) ─► ABANDONED   (partial results are kept and labeled)
```

**Shared state works as a blackboard over MCP.**
- **Reads and writes.** The run branch of the world model is the blackboard. Agents read claims and evidence as resources and write through `wm_propose_patch`. Messages carry references, not content.
- **Concurrency.** It is optimistic: each patch declares its `base_commit`. If the branch has moved, the projector rebases the patch, and edits that genuinely conflict become `ConflictMarker`s (§3.3.4).

### 4.4 Memory model by role

| Role | Working memory (rebuilt every step) | Episodic (across runs) | Semantic (shared) | Procedural (how-to) | May write |
|---|---|---|---|---|---|
| Orchestrator | Plan state, roster, budget, open escalations | **Plan library**: past plans with outcomes and cost, retrieved by inquiry similarity | World summaries (read) | Planning methods (domain packs) | Plan, roster, merge requests |
| Domain Specialist | RQ scratchpad (≤ 2k-token summary) and step context | None directly; learning flows through worlds and playbook PRs | World slices (read); run branch (propose) | **Playbooks** per role (method notes, e.g. "dry-spell statistics need ≥ 30 years of daily data") | Run-branch proposals |
| Critics | Claims under review and their evidence | Matches from the critique library | World (read) | **Critique library** (recurring failure patterns, with examples) | Arguments only |
| Synthesizer | Accepted and contested claims; EtD frame | Prior syntheses for the same world or region ("what we said last time, and why it changed") | World (read) | EtD and report templates | `SynthesisDoc` |
| Localization | `SynthesisDoc` and locale assets | Prior outputs and reviewer edits for the same locale and audience | Glossaries (read) | Style guides, templates, uncertainty lexicons | `LocalizedArtifact`s; glossary PR *proposals* |
| Capability Expansion | Gap cluster; upstream docs | Prior proposals and their review outcomes | Registry (read) | Templates, lint rules | Proposals and PRs (sandbox repo) |
| Curator | World diff; feeds | Maintenance history | World (read/propose) | Curation rules | Maintenance branches |

**Memory rules:**
1. **No agent writes to its own procedural memory.** Changes to prompts, playbooks, critique libraries or glossaries go through human-reviewed PRs. Runs pin the versions they use, so behavior stays reproducible.
2. **Episodic stores** are tenant-scoped and append-only, and are used only for retrieval. No model is fine-tuned on them in v1.
3. **Working memory** is rebuilt for each step from durable state. When content has to be summarized, the summarization is itself a recorded step.

---

## 5. MCP Integration Design

### 5.1 Server lifecycle: register, discover, approve, compose, retire

```
 sources ──► REGISTER ──► INTROSPECT ──► ENRICH ──► APPROVE ──► ENABLE(tenant) ──► PLAN/USE ──► MONITOR ──► RETIRE
 (official    (server.json   (server/discover,  (semantics,  (pin hashes,  (policy,       (§3.1)      (health,     (registry status
  registry,    + Helios       */list, listen)    probes,      trust tier,   quotas,                    canaries,    deprecated/deleted;
  sub-registry,  record)                         overlays)    egress list)  secrets)                   changes →    plans stop using;
  private, HCP)                                                                                        quarantine)  replays still work)
```

**A server record** is the registry's `server.json` (packages, remotes, environment variables, transport) plus Helios fields:
- trust tier;
- overlay reference;
- probe file;
- sandbox profile;
- egress allowlist;
- rate-limit policy;
- data licence;
- tenant enablement;
- pinned descriptor hashes.

**Launching servers:**
- *Package-based servers* (npm, PyPI or OCI image per `server.json`) run as **per-tenant containers**: stdio inside a gVisor sandbox, with a read-only root filesystem, seccomp, no host mounts, and egress through an allowlisting proxy.
- *Remote servers* use Streamable HTTP and OAuth 2.1.

**Gateway behavior on the 2026-07-28 protocol:**

| Concern | Design |
|---|---|
| **Agent-facing toolsets** | For each agentic step, the gateway mints a short-lived signed grant listing the allowed `tool_ref`s (with pinned hashes) and any argument constraints. The agent's MCP client presents the grant, and `tools/list` returns only those tools, in deterministic order, namespaced `<server_slug>__<tool>`. |
| **Version bridging** | Upstream, the gateway speaks 2026-07-28 to agents. Downstream it speaks 2026-07-28, or 2025-11-25 through the SDK's `initialize` fallback. Stateless servers can be called from any gateway replica; legacy stateful servers get a session pool keyed by (tenant, server). |
| **MRTR (`resultType: "input_required"`)** | Each `inputRequest` is classified and routed: **URL-mode** (e.g. OAuth consent) goes to the user or tenant admin through the User Gateway, with a durable wait; **form elicitation** is auto-answered when tenant policy pre-approves it, otherwise it goes to a human. The original request is then retried with `inputResponses` and the server's opaque `requestState`. Legacy `sampling/createMessage` from older servers is **denied by default**, because Sampling is deprecated. A tenant can turn on a budgeted "legacy sampling bridge" that routes through the Model Router and is recorded. Roots are never exposed. |
| **Long-running work** | Helios advertises the `io.modelcontextprotocol/tasks` extension (Beta). When a server returns a task handle, Helios polls `tasks/get` with backoff (a durable DBOS sleep) and uses `tasks/update` for mid-flight input. If the pinned SDK version doesn't yet implement the extension, the gateway implements this small JSON-RPC surface itself. |
| **Change notifications** | One `subscriptions/listen` stream per server, opting in to `toolsListChanged`, `resourcesListChanged`, `promptsListChanged` and `resourceSubscriptions`. Any change in a descriptor hash quarantines the tool. |
| **Tracing** | The gateway injects `traceparent` and `tracestate` into `_meta` on every downstream request (per the 2026-07-28 conventions). The same trace IDs appear in ProvEvents. |
| **HTTP specifics** | The required `Mcp-Method` and `Mcp-Name` headers let edge proxies apply policy without parsing bodies. No resumability: broken streams follow the retry policy in §2.8. |
| **Logging** | No MCP Logging (deprecated). Helios uses OpenTelemetry, and captures `stderr` from stdio servers. |
| **Caching** | Lists and resource reads honor `ttlMs`/`cacheScope`; tool results follow Helios policy (§2.8). |

**Helios as an MCP server (the facade).**
- **Tools:**
  - `helios_submit_inquiry`, which returns a task handle where the client supports Tasks, or a run ID to poll otherwise;
  - `helios_get_run`;
  - `helios_explain_claim`;
  - `helios_search_worlds`.
- **Resources:** deliverables and worlds.
- **Prompts:** Inquiry Templates.
- **MCP Apps UI** (`io.modelcontextprotocol/ui`, Stable): an interactive evidence map and debate viewer, with plain-text fallbacks for hosts that don't support MCP Apps.

### 5.2 Recommended initial MCP servers

Policy: **adopt a maintained server from the registry when one exists and passes the Helios audit; otherwise write a thin first-party wrapper.** First-party servers are deterministic and LLM-free, so every model call happens in the agent runtime, where it is budgeted and recorded. Each one declares semantic `_meta` annotations.

| Server (`io.github.helios-collective/…`) | Wraps (public APIs / data) | Example tools | Semantic outputs | Notes | Milestone |
|---|---|---|---|---|---|
| `scholarly` | OpenAlex, Crossref, Semantic Scholar, Unpaywall, CORE, Europe PMC, arXiv | `search_works`, `get_work`, `get_oa_fulltext`, `citations`, `find_reviews` | `bib:WorkRecord`, `bib:FullText`, `doc:Passage` | Some APIs require keys and apply usage tiers or rate limits (e.g. OpenAlex, Semantic Scholar, CORE); open-access full text only | 1 |
| `regional-scholarly` | OAI-PMH harvesting of regional journal platforms (many run on OJS) and institutional repositories (DSpace, incl. agricultural research repositories) | `search_regional`, `get_record` | `bib:WorkRecord[lang]` | Per-source ToS review; brings in non-English literature; 2 sources in Milestone 1 | 1 → 2 |
| `opendata-ckan` | Any CKAN portal (e.g. HDX and many national portals) | `search_datasets`, `get_dataset`, `fetch_resource` (size-capped, typed preview) | `stat:Table`, `handle:Dataset` | Configured per portal | 1 |
| `stats` | World Bank Indicators API, FAOSTAT, UN SDG API, generic SDMX (many statistical agencies) | `search_indicators`, `get_indicator` | `stat:Indicator[…]` | Mostly keyless | 1 |
| `climate` | NASA POWER, Copernicus CDS (ERA5 / ERA5-Land; per-tenant key; long jobs use Tasks), CHIRPS | `daily_series`, `climatology`, `onset_dates`, `dry_spells`, `spi` | `ts:Daily[…]`, `stat:HazardIndex` | Indices computed locally (xarray); method parameters recorded | 1 |
| `geo` | geoBoundaries, Nominatim (self-hosted at scale, per its usage policy), Overpass (limited), SoilGrids, STAC APIs (e.g. Earth Search, Planetary Computer) + COG zonal statistics | `resolve_place`, `admin_area`, `admin_to_bbox`, `soil_properties`, `stac_search`, `zonal_stats` | `geo:*`, `raster:*`, `ts:*` | Uses geoBoundaries (CC BY 4.0) for admin boundaries, given open-licence constraints | 1 |
| `kg` | Wikidata SPARQL, AGROVOC (SKOS, multilingual) | `link_entity`, `concept_labels`, `broader`, `narrower` | `kb:WikidataQID`, `kb:AgrovocURI`, `text:Text[lang]` | Respects query-service limits; labels cached | 1 |
| `translate` | Local MT via CTranslate2 (MADLAD-400 and Opus-MT models); optional LibreTranslate instance | `translate(text, src, tgt, glossary)`, `term_lookup` | `text:Text[lang]` | Works offline; model licence and quality recorded per language pair | 1 |
| `docs-ingest` | User uploads (PDF/DOCX/HTML): Docling parsing, Tesseract OCR (incl. Thai, Lao, Khmer, Burmese), span-anchored chunking | `ingest`, `get_passages`, `find_span` | `doc:Document`, `doc:Passage[span]` | Tenant-private storage; malware scan | 1 |
| `compute` | Sandboxed deterministic analytics: UCUM unit conversion, random-effects meta-analysis (statsmodels), trend tests, descriptive statistics | `convert_units`, `meta_analysis`, `trend_test`, `describe` | `stat:*` | No network access | 1 |
| `helios-world` / `helios-prov` | Helios's own world models and provenance | §3.3.3, §3.5.4 | — | Internal and facade | 1 |
| `fetch` (official reference server) | Web pages | `fetch` | `doc:Document` | Open-world and untrusted; robots.txt respected; per-tenant domain allowlist | 1 |
| *Later candidates* | WHO GHO OData API (health), UNESCO UIS (education), FAO AQUASTAT (water), WOCAT (sustainable land-management practices), national statistics SDMX endpoints | | | Subject to API and ToS review | 2+ |

### 5.3 Resource schemas for the shared world model

The `Argument` and `ProvEvent` schemas are in §3.2.1 and §3.5.2.

```python
class ConceptRef(BaseModel):
    scheme: Literal["agrovoc", "wikidata", "helios"]  # "helios" = project-local concept ids
    id: str                                           # AGROVOC URI, Wikidata QID, or local id
    label: dict[str, str] = {}                        # BCP 47 → label (cached)

class Scope(BaseModel):
    areas: list[str]                                  # geoBoundaries ids / admin codes
    geometry_ref: str | None = None                   # helios://…/geometries/{sha256} (simplified GeoJSON)
    period: tuple[date | None, date | None] | None = None
    population: list[ConceptRef] = []                 # e.g. smallholders, female-headed households
    farming_system: list[ConceptRef] = []             # e.g. rainfed lowland rice
    agro_ecology: list[str] = []                      # e.g. FAO GAEZ classes
    exclusions: list[str] = []

class Effect(BaseModel):
    outcome_metric: ConceptRef                        # yield, income variability, hungry months, …
    direction: Literal["increase", "decrease", "no_effect", "mixed"]
    magnitude: float | None = None
    unit: str | None = None                           # UCUM, "%", "pp"
    ci: tuple[float, float] | None = None
    ci_level: float | None = 0.95
    comparator: str | None = None                     # "non-adopters", "pre-intervention", …

class EvidenceItem(BaseModel):
    id: str
    source: SourceRef                                 # DOI/URL/dataset handle + retrieving tool-call ref
    span: SpanRef | None                              # page/char offsets + quote hash (quote in payload store)
    design: Literal["systematic_review", "meta_analysis", "rct", "quasi_experimental", "observational",
                    "official_statistics", "model_output", "case_study", "grey_literature",
                    "expert_opinion", "local_knowledge"]
    context: Scope                                    # where/when/who the evidence comes from
    sample_size: int | None = None
    risk_of_bias: Literal["low", "some_concerns", "high", "unclear"] = "unclear"
    language: str                                     # BCP 47 of the source
    license: str | None
    extracted_by: str                                 # agent instance id
    verification: Literal["pending", "verified", "partial", "unsupported"] = "pending"
    consent: ConsentRecord | None = None              # REQUIRED when design == "local_knowledge"

class Claim(BaseModel):
    id: str                                           # stable across versions, "clm_…"
    version: int
    supersedes: str | None = None
    world: str
    statement: str                                    # canonical pivot-language text, ≤ 60 words
    kind: Literal["descriptive", "causal", "predictive", "recommendation"]
    subject: list[ConceptRef]                         # intervention / practice / hazard
    outcome: list[ConceptRef]
    effect: Effect | None = None
    scope: Scope
    evidence: list[str]                               # EvidenceItem ids (≥ 1 enforced)
    status: Literal["proposed", "under_debate", "accepted", "accepted_conditional", "contested",
                    "not_supported", "insufficient_evidence", "retracted"]
    strength: float | None = None                     # σ from latest DebateRecord, else τ
    conditions: list[str] = []
    debate: str | None = None
    valid_time: tuple[date | None, date | None] | None = None
    evidence_vintage: date | None = None
    license: str                                      # computed from evidence licences
    created_in: str                                   # commit id

class Entity(BaseModel):
    id: str
    kind: Literal["place", "crop", "practice", "organization", "program", "dataset", "hazard", "population"]
    canonical: ConceptRef | None = None
    aliases: dict[str, list[str]] = {}                # BCP 47 → aliases
    attributes: dict[str, Any] = {}
    same_as: list[str] = []

class Contention(BaseModel):
    id: str
    claims: list[str]
    kind: Literal["direct", "magnitude", "scope"]
    status: Literal["open", "debating", "resolved", "resolved_conditional", "escalated"]
    resolution: str | None = None                     # DebateRecord id or curator decision ref

class Patch(BaseModel):
    base_commit: str
    ops: list[PatchOp]                                # discriminated union (§3.3.2)
    author: ActorRef
    run_id: str | None
    message: str
```

**Example resource:** `helios://worlds/sea-agri-climate@9f3c…/claims/clm_01JF…` *(illustrative content)*

```json
{
  "id": "clm_01JF8K2M", "version": 3, "supersedes": "clm_01JF8K2M@2", "world": "sea-agri-climate",
  "statement": "On-farm ponds sized at roughly 5–10% of farm area reduce dry-season income shortfalls for rainfed rice smallholders, where soils permit water retention or ponds are lined.",
  "kind": "causal",
  "subject": [{"scheme": "agrovoc", "id": "<AGROVOC URI: farm ponds>"}],
  "outcome": [{"scheme": "helios", "id": "income_variability"}],
  "effect": {"outcome_metric": {"scheme": "helios", "id": "income_variability"}, "direction": "decrease"},
  "scope": {"areas": ["<geoBoundaries ids: NE Thailand provinces>"],
            "farming_system": [{"scheme": "agrovoc", "id": "<rainfed lowland rice>"}]},
  "evidence": ["ev_01JF7Q", "ev_01JF7R"],
  "status": "accepted_conditional", "strength": 0.68,
  "conditions": ["soil texture allows water retention, or the pond is lined",
                 "household can spare land and labor for construction"],
  "debate": "dbt_01JF9A", "license": "CC-BY-4.0", "created_in": "9f3c…"
}
```

### 5.4 Security model: tool permissions and multi-tenancy

**Threat model and mitigations:**

| Threat | Vector | Mitigation |
|---|---|---|
| **Tool poisoning** | Hidden instructions in tool titles or descriptions | Lint plus classifier at approval; descriptions shown to agents only for tools in the plan grant; policy never derives from descriptions |
| **Rug pull** | Description or schema changes after approval | Descriptor hash checked on every call; `toolsListChanged` subscription; automatic quarantine and re-review |
| **Prompt injection via outputs** | Malicious text in documents, web pages or dataset descriptions | Content from `openWorldHint` tools and from documents is tagged *untrusted* and spotlighted with delimiters and provenance tags. **Plan locking:** plans compile before untrusted data is read, and untrusted outputs fill typed slots only (a CaMeL-inspired separation of control and data flow). Agentic steps cannot reach tools outside their grant. Any re-plan triggered by content goes through the Orchestrator as a schema-constrained summary. |
| **Exfiltration via arguments** | An agent encodes private data into an external query | Data-class labels propagate through provenance as taint. Steps holding *private* data may not send free-text arguments to open-world tools (Cedar policy below); typed arguments (`geo:BBox`, `bib:DOI`) are allowed; DLP patterns run on outbound text. |
| **Cross-tenant leakage** | Shared caches, processes or tables | Postgres row-level security on every tenant table (`SET app.tenant_id` per transaction); per-tenant object-storage prefixes and keys; **per-tenant stdio server containers**; cache keys scoped per tenant whenever `cacheScope` is `private` |
| **Credential theft** | Tokens leaking into prompts or logs | Secrets in OpenBao or cloud KMS; downstream OAuth tokens held only by the gateway and **never shown to models**; short-lived grants; client credentials keyed by issuer, `iss` validation (RFC 9207), Client ID Metadata Documents preferred (2026-07-28) |
| **Supply chain** | Malicious third-party or generated servers | Registry namespace verification plus Helios audit tiers; pinned image digests; SBOMs and cosign signatures for first-party images; gVisor, seccomp, read-only root filesystem, and an egress-allowlisting proxy |
| **World-model poisoning** | Low-quality or malicious claims merged into public worlds | Merge gating (validators + 2 maintainers); verified evidence required; attribution in provenance; per-contributor rate limits; revert by supersession; anomaly alerts on contributor behavior |
| **Cost abuse / DoS** | Runaway runs or deliberate overload | Per-tenant quotas and budgets; hard caps per run; queue concurrency limits; rate limits |
| **Credibility laundering** | Using an "audited" look to lend weight to weak conclusions | Deliverables carry their world commit, run ID and signature; outputs drawn from private, unreviewed worlds are marked as "unreviewed analysis"; public worlds are governed by named maintainers |

**Permission tiers:**

| Tier | Examples | v1 default |
|---|---|---|
| T0 | Read public data (scholarly, stats, climate) | Allowed in plans |
| T1 | Read tenant-private data (uploads, private portals) | Allowed, with data-class propagation |
| T2 | Sandboxed computation | Allowed |
| T3 | Write Helios internal state (run-branch patches, merge requests, HCP PRs in the sandbox repo) | Role-scoped |
| T4 | External side effects (sending messages, posting, writing to external systems) | **Disabled in v1.** Future: human approval per call |

**Authorization policies in Cedar** (evaluated by the gateway at plan compilation *and* on every call):

```cedar
// A tool call is permitted only if the tool is in the step's grant, read-only, and tenant-visible.
permit (
  principal is Helios::AgentInstance,
  action == Helios::Action::"CallTool",
  resource is Helios::Tool
)
when {
  principal.grant.tools.contains(resource) &&
  resource.readOnly &&
  ["verified", "audited", "community", "probation"].contains(resource.trustTier) &&
  (resource.tenantScope == "public" || resource.ownerTenant == principal.tenant)
};

// Steps holding tenant-private data may not send free text to open-world tools.
forbid (
  principal is Helios::AgentInstance,
  action == Helios::Action::"CallTool",
  resource is Helios::Tool
)
when { resource.openWorld && context.stepDataClass == "private" && context.hasFreeTextArgs };

// Anything that is not read-only requires an explicit human approval for this specific call.
forbid (principal, action == Helios::Action::"CallTool", resource is Helios::Tool)
unless { resource.readOnly || context.humanApproved };
```

**Multi-tenancy model.**

*Hierarchy:*
- **Tenant** (an organization).
- **Workspaces** within a tenant.
- **Members**, with roles: owner, admin, analyst, reviewer, viewer.
- **Worlds**: private, tenant or public.
- **Runs**.

*Isolation, layer by layer:*

| Layer | Mechanism |
|---|---|
| Identity | OIDC with a tenant claim |
| Database | Row-level security |
| Storage | Per-tenant prefixes and keys |
| Compute | Per-tenant server containers and queues |
| Network | Per-server egress allowlists |
| Model routing | Data-class rules, e.g. `allow_external_models_for: [public]` sends private data only to local models or tenant-approved providers |

**The MCP facade as an OAuth 2.1 resource server.** It publishes Protected Resource Metadata and accepts Client ID Metadata Documents. It keeps Dynamic Client Registration only for compatibility, since DCR is deprecated in 2026-07-28.

**Data protection.**
- Default domain packs avoid personal data. Survey microdata is used only in aggregated form.
- Each tenant has a configurable retention policy.
- Provenance-preserving erasure works through crypto-shredding (§3.5.3).
- A data-protection impact assessment (DPIA) template ships for government deployments.

---

## 6. Technical Stack

### 6.1 Languages

| Language | Used for | Why |
|---|---|---|
| **Python 3.12+** (3.13 supported) | All core services, agents, gateway, world model, first-party MCP servers | The science and data ecosystem lives here: xarray, rasterio/rioxarray, geopandas, statsmodels, Docling. The official MCP Python SDK 2.x speaks 2026-07-28 and falls back to `initialize` for older servers. DBOS Transact and Pydantic v2 are Python-native. And this is the language researchers who will contribute domain packs already use. |
| **TypeScript** | Web workspace (React + Vite SPA), MCP Apps UI bundle, TypeScript server template | Accessible, fully internationalized UI; many MCP server authors write TypeScript |
| *Not in v1:* Rust/Go services | — | Hot paths already sit on compiled libraries (`pydantic-core`, `rustworkx`). Revisit only if profiling demands it. |

**Tooling:**
- `uv` workspaces for packaging;
- `ruff` and `pyright` for linting and type checks;
- `pytest`, plus `hypothesis` property tests for DF-QuAD invariants, merge commutativity and invariant extraction;
- `pre-commit`;
- Renovate for dependency updates.

### 6.2 MCP SDK usage

- **Python SDK 2.x (`mcp`):**
  - the *high-level* server API for first-party servers;
  - the *low-level* server API on the gateway's agent-facing side, because the tool list changes per grant;
  - the client API on the gateway's downstream side.
- **Pin and test.** SDK minor versions are pinned. CI runs conformance tests against **both** 2026-07-28 and 2025-11-25 peers.
- **Tasks.** The `io.modelcontextprotocol/tasks` extension (Beta) comes from the SDK where available. Otherwise the gateway implements its small JSON-RPC surface itself.
- **TypeScript SDK** for the community server template and the MCP Apps UI.
- **MCP Inspector** for local debugging, and in CLI mode for CI smoke tests.

### 6.3 Orchestration: a small owned agent loop on durable workflows (ADR-001)

**Decision.** Own the agent loop, about 1–2k lines, built on **DBOS Transact** durable workflows in Postgres. Do not build the core on a general agent framework.

**Why:**
1. Four core properties need control at *every* model and tool boundary, which frameworks abstract away:
   - plan-scoped toolsets;
   - per-call budget enforcement;
   - exact provenance;
   - byte-for-byte replay.
2. DBOS provides durable workflows, steps, queues, messaging (`send`/`recv`) and durable sleep **inside Postgres**. Self-hosters therefore run one stateful dependency, not two. Step outputs are checkpointed, so crash recovery and record/replay come built in.
3. Provider independence lives in the Model Router (§6.4), not in a framework.

**Alternatives considered:**

| Alternative | Verdict |
|---|---|
| Temporal | Excellent and battle-tested, but it adds a separately operated server cluster. Kept as a future backend behind the `DurableRuntime` interface. |
| LangGraph | Strong for graph-structured agent apps with checkpointing. Helios's plans are generated at runtime and its debates are protocol-driven, so we would be fighting the abstraction. |
| Pydantic AI, OpenAI Agents SDK, Google ADK, Microsoft Agent Framework | Good agent loops, but tying the core's lifecycle to one framework's releases is a long-term risk. Domain packs may use them *inside* a role if they implement the `AgentRuntime` interface. |
| Hosted agent runtimes (e.g. Claude Managed Agents) | Attractive for a hosted service, but they conflict with a core that must be fully self-hostable and work with any provider. A possible optional backend later. |
| Claude Agent SDK | Used optionally, as a coding harness *inside* the Capability Expansion sandbox only. |

**The loop.** Every model call and every tool call is its own durable step, so recovery resumes from the last completed call, and replay is the same workflow fed recorded step outputs:

```python
@DBOS.workflow()
def agent_turns(instance_id: str, task_id: str) -> StepResult:          # deterministic given step outputs
    inst, task = load_instance(instance_id), load_task(task_id)
    ctx = assemble_context(inst, task)                                   # pure function of durable state
    tools = toolset_for(inst.grant_id, task.step_id)                     # plan-scoped, deterministic order
    for _ in range(inst.role.max_turns):                                 # e.g. 12
        resp = call_model(inst.model_binding, ctx.render(), tools, inst.budget_id)   # @DBOS.step
        if resp.stop_reason == "tool_use":
            results = [call_tool(inst.grant_id, tc) for tc in resp.tool_calls]       # @DBOS.step each;
            ctx = ctx.append(resp, results)                                          # run concurrently
            continue                                                                 # append-only
        return finalize(inst, task, resp)        # validate output schema, emit HMP messages and patches
    return StepResult.incomplete(reason="max_turns")
```

### 6.4 Model layer

**The Model Router** is an in-process library with three adapters:
1. **Native Anthropic SDK adapter.** It uses:
   - prompt caching;
   - structured outputs (`output_config.format`) and `strict: true` tools;
   - Citations;
   - Message Batches (50% cheaper) for offline work;
   - the `effort` setting;
   - `refusal` stop-reason handling with server-side fallbacks.

   Forced `tool_choice` is not available on the current Opus and Sonnet models, so the adapter uses `auto` with strict tools and prompt instructions instead.
2. **OpenAI-compatible adapter.** This covers OpenAI, Azure, many hosted open-weight providers, and local vLLM, Ollama and llama.cpp servers.
3. **LiteLLM adapter** for the long tail of providers.

Every adapter reports input, output, cache-read and cache-write tokens to the Budget Ledger *before* the step completes.

**Model profiles** (configuration). Defaults follow one rule: *use the most capable model and tune effort per role first; move a route to a cheaper model only after the eval harness shows parity on that route.*

| Profile | Orchestrator · Synthesizer · Judge | Specialists · Critics · Localization | Extraction · citation checks · NLI | Notes |
|---|---|---|---|---|
| `claude-quality` *(default on Claude)* | `claude-opus-5-5`, effort `high` | `claude-opus-5-5`, effort `medium` | `claude-opus-5-5`, effort `low` | One model, so one prompt-cache namespace; effort is the main lever |
| `claude-economy` *(opt-in, per route, eval-gated)* | `claude-opus-5-5` | `claude-sonnet-5-5` | `claude-haiku-5-5` | Enabled route by route only after parity is shown on HeliosBench (§11) |
| `mixed-family` | Provider A frontier model | Provider A frontier model | Small model | Critics on provider B, which satisfies the diversity rule (§2.4) |
| `local` (sovereign / offline) | Open-weight frontier-class model via vLLM | Open-weight model | Small open-weight model | Lower quality, and deliverables say so |
| `+regional` (add-on) | — | Regional-language models (e.g. SEA-LION for Southeast Asian languages) as localization *reviewers* | — | Per locale; licence-checked |

Provider facts the design relies on (verified for current Claude models; each adapter documents its own):
- **Sampling parameters** such as `temperature` are no longer accepted, so there is no temperature-0 determinism and replay works by recording (§3.5.5).
- **Thinking** is adaptive, controlled through `effort`, and billed as output.
- **Cache reads** cost about 5% of the base input price on Opus 5.5 ($0.20 vs $4.00 per MTok), which makes stable prefixes very valuable.

### 6.5 Storage

| Store | Technology | Holds | Notes |
|---|---|---|---|
| Relational + vector + geo | **PostgreSQL 17/18** with `pgvector` (HNSW), `PostGIS`, `pg_trgm`, `pg_partman` | Runs, workflows (DBOS), world-model materialized views, registry, provenance ledger, budgets | One database to operate. Postgres full-text search cannot segment Thai, Lao, Khmer or Burmese, so lexical search uses multilingual embeddings + trigram in v1, with OpenSearch (ICU analyzers) optional in Milestone 2. |
| Embeddings | A local multilingual embedding service (e.g. BGE-M3 or Qwen3-Embedding; open licences) | Claim, evidence and tool-description vectors | Runs offline. The model ID is recorded with every vector, and re-embedding is a background job. |
| Graph | Relational edge tables (`wm_edge`, `prov_usage`, `prov_generation`) + recursive CTEs | Argument graphs, lineage | JSON-LD export. An optional Neo4j/Memgraph adapter comes only if analytics demand it. |
| Objects | **Any S3-compatible store**: SeaweedFS or Garage in Compose; S3, GCS or Azure Blob in the cloud; filesystem in laptop mode | Payloads, documents, datasets, deliverables, RO-Crates | Content-addressed (`sha256/…`), zstd-compressed; per-tenant encryption keys |
| Secrets | OpenBao (MPL-2.0 fork of Vault) or a cloud KMS / secret manager | Provider keys, downstream OAuth tokens, signing keys | The gateway alone reads downstream tokens |

### 6.6 Deployment model

**Self-hosted (Docker Compose).** `docker compose --profile core up` starts:

| Service | Role | Sizing (single node) |
|---|---|---|
| `postgres` (custom image with PostGIS + pgvector) | All relational, vector, geo and workflow state | 2 vCPU · 8 GB |
| `objectstore` (SeaweedFS or Garage) | S3-compatible payload store | 1 vCPU · 2 GB · disk |
| `openbao` | Secrets | 0.5 vCPU · 512 MB |
| `helios-api` | L1 + MCP facade + static web UI | 1 vCPU · 2 GB |
| `helios-worker` (×N) | L2 orchestrator, L5 agent runtime, L7 localization | 2 vCPU · 4 GB each |
| `helios-gateway` | L3a gateway + L3b registry | 1 vCPU · 2 GB |
| `helios-world` | L4 world-model MCP server + provenance MCP server | 1 vCPU · 2 GB |
| `egress-proxy` | Host allowlisting for sandboxed servers | 0.5 vCPU · 256 MB |
| `embeddings` | Local multilingual embeddings | 2 vCPU · 4 GB (CPU) |
| `mcp-*` | First-party servers, one container per tenant for stdio | 0.25–1 vCPU each |
| *profile* `local-models` | vLLM or Ollama | GPU node recommended |
| *profile* `observability` | OTel Collector + Grafana LGTM | 2 vCPU · 4 GB |
| *profile* `sso` | Keycloak | 1 vCPU · 2 GB |

**Hardware tiers:**

| Setup | Hardware | Capacity |
|---|---|---|
| Laptop / small VM (remote model APIs) | 4 vCPU · 16 GB RAM · 100 GB disk | Small team |
| Recommended single node | 8 vCPU · 32 GB | About 10 concurrent inquiries |
| Local models | A GPU with ≥ 24 GB VRAM for mid-size open-weight models; CPU-only small models work for MT and fallback roles, slowly | — |

**Cloud.**
- A Helm chart arrives in Milestone 2: managed Postgres (pgvector and PostGIS are offered by the major managed-Postgres services), managed object storage, and workers autoscaled on queue depth (KEDA).
- The hosted community instance starts in one region. Government partners get in-country deployments for data residency.

**Air-gapped.** An offline bundle contains:
- signed images;
- local models;
- a snapshot of the registry and its overlays;
- cached public worlds;
- a mirror of the documentation.

### 6.7 Observability and evaluation infrastructure

- **OpenTelemetry everywhere:** traces using the GenAI semantic conventions for model spans, plus metrics and logs. Trace context is propagated into MCP `_meta` (`traceparent`, `tracestate`), and OTLP exports to any backend: Grafana LGTM, Jaeger, or LLM-focused tools such as Langfuse or Phoenix.
- **Provenance and telemetry are separate systems.** Provenance is complete, immutable and audit-grade. Telemetry is sampled and operational. Shared trace IDs join them.
- **Dashboards:**
  - cost per run by role, model and tool;
  - prompt-cache hit rate;
  - tool error rates and breaker states;
  - share of tool calls that are deterministic;
  - debate rounds and termination reasons;
  - verdict mix;
  - citation-unsupported rate;
  - invariant-violation rate;
  - review turnaround.
- **Alerts:**
  - more than 5% of runs over budget;
  - citation-unsupported rate above 8% per day;
  - a tool quarantined;
  - a provider error spike;
  - queue latency above its SLO.
- **Evaluation:**
  - HeliosBench tasks built on **Inspect** (the UK AI Security Institute's open-source eval framework);
  - replay-mode regression tests on every PR (cheap and deterministic);
  - weekly live benchmark runs;
  - human-evaluation tooling built into the review app (§11).

---

## 7. Sample End-to-End Workflow

> **Scenario.** A program officer at a provincial NGO in Khon Kaen, Northeast Thailand, works with about 1,200 rainfed rice and cassava smallholder households in three districts. They ask: *"What evidence-based strategies can help farmers here cope with erratic rainfall (late monsoon onset, mid-season dry spells, sudden floods) that they can realistically adopt?"* They need (1) a Thai field guide for village extension volunteers and (2) a four-page English brief for a donor. They are not a climate scientist. Their tenant uses the `claude-quality` profile with a US$20 cap per run.
>
> All counts, scores and costs below are *(illustrative)*: they show data shapes and the orders of magnitude the design targets, not research results.

### Step 0: Intake and clarification (T+0 → T+4 min)

- **The user fills in the Inquiry Builder.** They pick the template *"Climate adaptation options for farming communities"*, type the question in Thai, draw the three districts on the map, tick *rice* and *cassava*, and select the two deliverables.
- **The Intake agent asks four clarification questions** (shown as a form, not a chat):
  1. Irrigation access? *"Mostly rainfed; some farm ponds."*
  2. Include women-headed households explicitly? *"Yes."*
  3. Time horizon? *"Next 1–5 years."*
  4. Field-guide language? *"Standard Thai, with a glossary of local Isan terms."*

  It also records a preference for low-cost options.

```json
{
  "inquiry_id": "inq_01JG4T7ZQ8",
  "question": "What evidence-based strategies can help smallholder farmers in these districts cope with erratic rainfall (late onset, mid-season dry spells, sudden floods) that they can realistically adopt?",
  "question_lang": "th",
  "requester": {"org_type": "ngo", "role": "program_officer", "expertise": "practitioner"},
  "geography": {"areas": ["<geoBoundaries ADM2 ids: 3 districts>"], "context_area": "<ADM1: Khon Kaen>"},
  "population": ["smallholder households", "women-headed households"],
  "farming_systems": ["rainfed lowland rice", "cassava"],
  "hazards": ["late monsoon onset", "mid-season dry spells", "flash floods"],
  "horizon": "P5Y",
  "constraints": {"budget_usd": 20, "deadline": "PT3H", "data_policy": "public_only", "prefer": ["low_cost", "low_labor"]},
  "evidence_policy": {"min_design_for_causal": "quasi_experimental", "recency_years": 20,
                      "grey_literature": true, "source_languages": ["en", "th", "lo", "vi", "km"]},
  "deliverables": [
    {"id": "d1", "audience": "extension_worker", "locale": "th-TH", "channel": "print_a5", "expertise": "novice", "max_pages": 8},
    {"id": "d2", "audience": "program_staff", "locale": "en", "channel": "pdf_brief", "expertise": "practitioner", "max_pages": 4}
  ],
  "assumptions": ["mostly rainfed; some farm ponds exist", "no large infrastructure within horizon"]
}
```

### Step 1: Scoping (T+4 → T+6)

- **Entity resolution:**
  - `geo__resolve_place` and `geo__admin_area` map the drawn districts to geoBoundaries ADM2 IDs and Khon Kaen to ADM1.
  - `kg__link_entity` maps *rainfed lowland rice*, *cassava*, *drought*, *flood* and *farm ponds* to AGROVOC concepts, and the relevant agencies and programs to Wikidata QIDs.
- **Base world.** `sea-agri-climate@main` is a public world maintained by a university partner. It holds about 2,400 claims, about 180 of them scoped to Thailand or Lao PDR. Helios forks the run branch `runs/r_01JG…` from commit `9f3c…`.

### Step 2: Research plan (T+6 → T+9)

| RQ | Question | Output types | Budget slice |
|---|---|---|---|
| RQ1 | Hazard profile: onset variability, dry-spell frequency (Jun–Sep), extreme daily rainfall, trends 1991–2025, ENSO association | `stat:HazardIndex[*]`, `ts:Daily[precipitation_flux]` | 5% |
| RQ2 | Practice evidence: tolerant varieties; planting-date and direct-seeding strategies; on-farm water harvesting; diversification and integrated farming; soil organic matter on sandy soils; climate information services; index insurance; savings and credit | causal claims with `Effect` | 35% |
| RQ3 | Local context: soil texture and salinity, irrigation coverage, farm sizes, labor migration | `stat:*`, descriptive claims | 10% |
| RQ4 | Economics and adoption: costs, returns, labor, barriers | causal and descriptive claims | 12% |
| RQ5 | Equity: women-headed households, older farmers, tenants and the landless | claims, conditions | 8% |
| RQ6 | Institutions and programs: extension services, crop insurance, weather information services, local government programs | descriptive claims, entities | 10% |
| — | Reserve for debate and re-planning | — | 20% |

The estimate shown to the user is *US$13–18, 60–90 min*. This user is a practitioner and the estimate is under their cap, so the plan is approved automatically. An expert could have edited it.

### Step 3: Team formation (T+9)

| Instance | Role | Assigned | Binding (`claude-quality`) |
|---|---|---|---|
| agt-1 | Climate Hazard Analyst | RQ1 | `claude-opus-5-5`, effort medium |
| agt-2 | Agronomy & Cropping Systems | RQ2 (varieties, planting, diversification) | `claude-opus-5-5`, effort medium |
| agt-3 | Water & Land Management | RQ2 (water, soil), RQ3 (soils) | `claude-opus-5-5`, effort medium |
| agt-4 | Agricultural Economist | RQ4, RQ2 (insurance, credit) | `claude-opus-5-5`, effort medium |
| agt-5 | Social & Institutional Analyst | RQ5, RQ6, RQ3 (migration) | `claude-opus-5-5`, effort medium |
| agt-6 … agt-9 | Methodologist · Context-Validity · Harm & Equity · Data Quality | all RQs | `claude-opus-5-5`, effort high / medium / medium / low |
| agt-10 | Synthesizer | — | `claude-opus-5-5`, effort high |
| agt-11, agt-12 | Localization (th, en) | d1, d2 | `claude-opus-5-5`, effort medium |

That is 12 instances, within the cap of 14. Only one model family is configured, so the diversity rule falls back to independent prompts and the three-call judge majority.

### Step 4: Tool discovery and compiled plans (T+9 → T+10)

**RQ1 goal:** `stat:HazardIndex[dry_spell_frequency]` for 3 ADM2 areas, 1991–2025, with `independent_sources: 2`.

| Plan | Steps | Mode | Expected success | p95 latency | Tool cost |
|---|---|---|---|---|---|
| A | `geo__admin_to_bbox` → `climate__daily_series(source=CHIRPS)` → `geo__zonal_stats` → `climate__dry_spells(threshold=1 mm, min_len=10 d)` → `climate__onset_dates(method=agronomic)` | deterministic | 0.96 | 40 s | $0 |
| B (independent source) | `geo__admin_to_bbox` → `climate__daily_series(source=NASA POWER)` → same indices | deterministic | 0.97 | 25 s | $0 |
| C (fallback) | ERA5-Land via Copernicus CDS: a long job, handled with the Tasks extension | deterministic | 0.90 | 10 min | $0 |

These steps use **no LLM tokens**. Plans A and B both run, and the Data Quality Validator compares them.

- **RQ2: agentic steps** with plan-scoped toolsets:
  - `scholarly__search_works` (queries in English and Thai);
  - `regional_scholarly__search_regional` (a Thai journal platform);
  - `scholarly__find_reviews`;
  - `scholarly__get_oa_fulltext`, then `docs_ingest__get_passages`.
- **RQ3:**
  - **Soils.** `geo__soil_properties` at sampled points (sand and clay fractions) runs deterministically.
  - **Irrigation.** There is **no typed path** to provincial irrigated-area statistics, so the planner emits a `CapabilityGap`. The RQ falls back to an agentic `opendata_ckan__search_datasets` on the national portal, and the resulting data product is flagged `data_gap`, which caps its base score at 0.5. The gap cluster `gc_00731` gains demand, and Capability Expansion later drafts the `th-agri-stats` proposal shown in §3.4.2 for maintainers to review.

### Step 5: Execution and automatic validation (T+10 → T+45)

- **RQ1.**
  - Onset date varies by about ±18 days (1 SD).
  - Dry spells of ≥ 10 days occurred in July–August in most years.
  - Plans A and B agree (monthly totals correlate at r ≈ 0.9).

  This produces 7 descriptive claims with q = 0.80 (instrumented data). They are not debated unless a Contention appears.
- **RQ2–RQ6:**
  - 212 works screened; 41 open-access full texts read (14 of them in Thai, from regional sources); 9 systematic reviews.
  - 86 `EvidenceItem`s extracted with spans; 58 claims proposed.
- **Citation Verifier:** 79 verified, 5 partial, 2 unsupported. The 2 unsupported items' claims are dropped, and the authoring agent's calibration log records the penalty.
- **Contradiction scan against the base world:** 2 Contentions. One concerns whether dry direct seeding stabilizes yields on sandy soils.

### Step 6: Debate (T+45 → T+60)

22 claims are material (they feed a draft recommendation or a Contention), and they are debated six at a time.

**Worked example: C-17, on-farm ponds** (the final version is the resource shown in §5.3):

| Node | Kind | Content (abridged) | τ | Edge w | σ (final) |
|---|---|---|---|---|---|
| C-17 | claim | Ponds sized at ~5–10% of farm area reduce dry-season income shortfalls for rainfed rice smallholders | 0.62 | — | **0.685** |
| S1 | support | Quasi-experimental regional study: lower income variance among pond adopters | 0.55 | 1 | 0.55 |
| S2 | support | Programme evaluation in Northeast Thailand (Thai-language report) | 0.40 | 1 | 0.40 |
| A1 | attack: `external_validity` | Sandy soils lose stored water through seepage, so the benefit may not transfer | 0.50 | 1 | 0.20 |
| R1 | rebuttal → A1 | Regional evidence that lined ponds and clay-rich sites retain water | 0.60 | 1 | 0.60 |
| A2 | attack: `evidence_quality` | Adopters were better-off, so selection bias may inflate the effect | 0.45 | 1 | 0.45 *(unanswered)* |
| A3 | attack: `harm_equity` | Households with small plots cannot spare land; the landless are excluded | 0.40 | 0 on v3 | — *(addressed by refinement)* |
| A5 | attack (round 2) | A second selection-bias argument | — | 0 (judge: redundant with A2) | — |

**Round by round:**

| Round | What happens | v_s | v_a | σ(C-17) | Band |
|---|---|---|---|---|---|
| 0 | Supports S1 and S2; attacks A1, A2 and A3 all unanswered | 1−(0.45)(0.60) = 0.73 | 1−(0.50)(0.55)(0.60) = 0.835 | 0.62 − 0.62·0.105 = **0.555** | Contested |
| 1 | R1 rebuts A1, so σ(A1) = 0.50 − 0.50·0.60 = 0.20. The proponent *refines* the claim to v3, adding conditions for soil and spare land/labor, so the judge sets w(A3→v3) = 0. A2 stays open: "no free concessions". | 0.73 | 1−(0.80)(0.55) = 0.56 | 0.62 + 0.38·0.17 = **0.685** | Accepted, with conditions adopted |
| 2 | A5 is judged redundant (w = 0); novelty rate 0/1 = 0 | 0.73 | 0.56 | 0.685 | unchanged |

**Termination:** after round 2, by exhaustion (novelty < 0.25) and convergence (Δσ = 0).
- **Verdict:** **Accepted with conditions**, σ = 0.68.
- **Conditions:** the soil retains water or the pond is lined; the household can spare land and labor.
- **Minority report:** *"Selection bias (A2) unresolved: effect sizes may be overstated."*

**Second example: C-29, weather-index insurance.** Most of the evidence comes from other regions. The Context-Validity critic argues that basis risk and take-up depend on product design and subsidies, and the Thailand-specific evidence is thin. σ = 0.52, so the verdict is **Contested**. The brief reports it as *"promising but uncertain here: pilot with monitoring"* and keeps the minority report.

**Debate totals:**

| Verdict | Claims |
|---|---|
| Accepted (strong) | 6 |
| Accepted, or accepted with conditions | 9 |
| Contested | 4 |
| Not supported | 2 |
| Insufficient evidence | 1 |

- Mean rounds: 1.8.
- Debates stopped early by convergence or exhaustion: 41%.
- Debate cost: about US$4.80 (§10.3).

### Step 7: Synthesis (T+60 → T+66)

The Synthesizer builds an Evidence-to-Decision frame across seven options. Every sentence of the `SynthesisDoc` (64 sentences) is bound to claim references; the few framing sentences are marked as such and checked to contain no factual assertions.

| Option | Certainty | Cost / labor | Key conditions | Equity note |
|---|---|---|---|---|
| Flexible planting using onset information (nursery flexibility, staggered planting) | Accepted | Low | Timely onset information reaches farmers | Needs an information channel that reaches women-headed households |
| Drought- and submergence-tolerant varieties, with seed access | Accepted (strong) | Low–medium | Seed system availability | Seed credit for poorer households |
| On-farm ponds (lined where soils are sandy) | Accepted with conditions | Medium–high | Soil, land and labor (C-17) | Excludes the landless; consider shared ponds |
| Diversification / integrated farming | Accepted | Medium | Market access, water | Labor burden on women |
| Soil organic matter on sandy soils | Accepted | Low | Biomass availability | — |
| Climate information via extension volunteers | Accepted | Low | Volunteer training | Accessible formats (low literacy) |
| Weather-index insurance | **Contested** | Low (if subsidized) | Product design, basis risk | Pilot only; monitor take-up by group |

### Step 8: Localization (T+66 → T+80)

**d1: Thai field guide** (`th-TH`, A5, 8 pages):
- **Structure.** Case-first presentation, per the partner style guide, opening with a nearby village's story drawn from the regional evidence.
- **Dates and units.** Buddhist Era dates, and areas in rai with hectares alongside.
- **Calendar.** A seasonal calendar aligned to the local wet season.
- **Accessibility aids.** Pictograms, three-level uncertainty icons, and a glossary box of local Isan terms.
- **Contacts.** Local extension offices, drawn from world-model entities and flagged *"verify before printing"*, because contact details go stale.

Sample line (English gloss underneath):

> ขุดบ่อในไร่นาประมาณ 5–10% ของพื้นที่ (เช่น นา 15 ไร่ ใช้พื้นที่ 0.75–1.5 ไร่)
> *Dig a farm pond on about 5–10% of the land (e.g. a 15-rai paddy uses 0.75–1.5 rai).*

**Invariant check:** 47 invariants. One violation was caught: a first draft rendered "5–10% of farm area" as "5–10 rai". The segment was regenerated, and the final count is 0 violations.

**d2: English donor brief** (4 pages):
- principle-first structure;
- an EtD summary table, with σ bands rendered as calibrated certainty language;
- contested items, with their minority reports;
- an **evidence-geography panel**: 38% of the evidence comes from Thailand or Lao PDR, 22% from elsewhere in Southeast Asia, 40% from other regions;
- proposed monitoring indicators for the insurance pilot.

**Review routing:**
- d1 involves money (insurance) and construction (ponds), so policy makes review **required**.
- A partner reviewer, a native-speaking Thai agronomist, makes 12 edits in the review app.
- 3 of those edits become glossary PRs.
- d2 gets a spot check.

### Step 9: Delivery (T+80 → T+82, plus reviewer time)

The user receives:
- both deliverables (PDF and HTML), with a **"Why?"** link on every sentence;
- the debate viewer;
- an **RO-Crate** bundle;
- a cost and provenance summary:

| Item | Value |
|---|---|
| Model spend | **US$16.80** of the US$20 cap, `claude-quality` profile, 41% of input tokens served from cache (breakdown in §10.3) |
| Tool calls | 1,140, of which 73% were deterministic |
| Wall clock | 82 min, plus review |
| Pinned to | World commit `a71e…` and run `r_01JG…` |

### Step 10: Merge into the shared world (days later)

- **The merge request** from `runs/r_01JG…` to `sea-agri-climate/main` contains 61 new claims, 3 supersessions, and 2 Contentions resolved conditionally.
- **Review.** The world's policy requires two maintainers. They approve after three days and send 2 claims back for scope clarification.
- **Payoff.** The next inquiry in Isan, or in neighboring Lao provinces with similar agro-ecology, starts from these verified claims instead of from zero.

### Step 11: Learning loop

- Reliability posteriors are updated, and the RQ1 hazard plan is memoized as a template reusable across Southeast Asia.
- Reviewer edits feed glossary PRs and calibration data.
- Demand for `gc_00731` (Thai provincial agricultural statistics) rises past the threshold. The `th-agri-stats` HCP is drafted, verified in the sandbox, and queued for two maintainers to review.

---

## 8. Project Structure & Implementation Outline

### 8.1 Monorepo layout

```
helios-collective/
├── README.md  LICENSE (Apache-2.0)  NOTICE  CITATION.cff
├── GOVERNANCE.md  CONTRIBUTING.md  CODE_OF_CONDUCT.md  SECURITY.md  MAINTAINERS.md
├── pyproject.toml                     # uv workspace root
├── docs/                              # Diátaxis: tutorials/ how-to/ reference/ explanation/
│   ├── adr/                           # ADR-001 durable runtime, ADR-002 Postgres-first, …
│   └── hep/                           # Helios Enhancement Proposals (RFC process)
├── schemas/                           # JSON Schemas generated from Pydantic models (versioned, CC0)
├── ontology/
│   ├── types/                         # semantic type lattice (YAML)
│   └── skills/                        # skill taxonomy used by the Team Composer
├── packages/
│   ├── helios-core/                   # ids (ULID), JCS canonicalization, hashing, config, data classes
│   ├── helios-prov/                   # ledger, hash chain, signing, lineage, RO-Crate/PROV export, replay
│   ├── helios-models/                 # Model Router, adapters, Budget Ledger, price tables
│   ├── helios-gateway/                # MCP gateway: grants, Cedar policy, validation, cache, MRTR, Tasks
│   ├── helios-registry/               # aggregation, descriptors, enrichment, probes, ranking, health, gaps
│   ├── helios-planner/                # capability graph + Knuth–Dijkstra planner; HTN research planner
│   ├── helios-world/                  # event store, projector, merge, contradiction detection, MCP server
│   ├── helios-debate/                 # EGAP moderator, judge prompts, DF-QuAD, termination policy
│   ├── helios-agents/                 # agent runtime (DBOS), context assembly, role-template loader
│   ├── helios-orchestrator/           # run_inquiry workflow, Team Composer, Merge Coordinator
│   ├── helios-l10n/                   # locale profiles, generation, invariant checker, renderers
│   ├── helios-expansion/              # gap clustering, HCP drafting, scaffolding, sandbox verification
│   ├── helios-api/                    # FastAPI user gateway, SSE, review queues, MCP facade
│   └── helios-cli/                    # helios up | run | replay | prov verify | registry … | world …
├── servers/                           # first-party MCP servers (package + Dockerfile + probes + fixtures)
│   ├── scholarly/  regional-scholarly/  opendata-ckan/  stats/  climate/
│   └── geo/  kg/  translate/  docs-ingest/  compute/
├── domain-packs/
│   └── agri-climate/                  # roles/ methods/ playbooks/ critique-library/ templates/
│                                      # evidence-tiers.yaml  verdict-bands.yaml  merge-policy.yaml  eval/
├── locales/                           # per locale: profile, style guide, glossaries, uncertainty lexicon,
│   └── en/ th-TH/ vi-VN/ id-ID/ es/   # output templates, golden render samples
├── registry/
│   ├── overlays/                      # semantic overlays for third-party servers
│   └── policies/                      # default Cedar policies, trust-tier rules
├── templates/
│   ├── mcp-server-python/             # copier template (official SDK 2.x)
│   └── mcp-server-typescript/
├── web/                               # React + Vite SPA (TypeScript, ICU MessageFormat, RTL-ready)
├── eval/
│   ├── heliosbench/                   # tasks, gold sets, rubrics (Inspect tasks)
│   ├── baselines/                     # B0–B6
│   └── human-eval/                    # protocols, rater guides, pre-registration, analysis
├── deploy/
│   ├── compose/                       # docker-compose.yml + profiles (core, local-models, observability, sso)
│   ├── helm/                          # Milestone 2
│   └── images/                        # Dockerfiles, SBOM, signing config
└── tools/                             # fixture recorder, load tests, dev scripts
```

**Satellite repositories:**
- `helios-community-servers`: community MCP servers, and where HCP pull requests land.
- `helios-worlds`: signed exports of public worlds.
- `helios-site`: the documentation site and its translations (Weblate).

### 8.2 Key modules and signatures

The signatures are abbreviated; the schemas are in §3–§5.

```python
# ── helios-core ────────────────────────────────────────────────────────────────────────────
def canonical_json(obj: Any) -> bytes: ...                       # RFC 8785 (JCS)
def content_hash(obj: Any | bytes) -> str: ...                   # "sha256:<hex>"
def new_id(prefix: str) -> str: ...                              # "clm_01JF…" (ULID)
class DataClass(StrEnum): PUBLIC = "public"; TENANT = "tenant"; PRIVATE = "private"; PERSONAL = "personal"

# ── helios-prov ────────────────────────────────────────────────────────────────────────────
class ProvenanceLedger(Protocol):
    async def append(self, draft: ProvEventDraft) -> ProvEvent: ...            # seq, hash chain
    async def put_payload(self, data: bytes, cls: DataClass, tenant: str) -> str: ...
    async def lineage(self, entity_ref: str, max_depth: int = 12) -> ProvGraph: ...
    async def verify_run(self, run_id: str) -> ChainReport: ...
    async def seal_day(self, tenant: str, day: date) -> SignedRoot: ...        # Merkle root + Ed25519
    async def export_ro_crate(self, run_id: str, dest: str) -> str: ...
    async def crypto_shred(self, subject_key_id: str) -> None: ...

# ── helios-models ──────────────────────────────────────────────────────────────────────────
class ModelRouter:
    async def call(self, b: ModelBinding, req: ModelRequest, budget: BudgetNodeId) -> ModelResponse: ...
    async def submit_batch(self, b: ModelBinding, reqs: list[ModelRequest],
                           budget: BudgetNodeId) -> BatchHandle: ...            # offline jobs
class BudgetLedger:
    def allocate(self, parent: BudgetNodeId, name: str, usd: Decimal, tokens: int) -> BudgetNodeId: ...
    def reserve(self, node: BudgetNodeId, estimate: Cost) -> Reservation: ...  # before every call
    def settle(self, r: Reservation, actual: Cost) -> BudgetStatus: ...        # after every call
    def remaining(self, node: BudgetNodeId) -> Cost: ...

# ── helios-registry ────────────────────────────────────────────────────────────────────────
class CapabilityRegistry:
    async def sync(self, source: RegistrySource) -> SyncReport: ...             # official / sub / private
    async def introspect(self, server: ServerRecord) -> list[CapabilityDescriptor]: ...
    async def enrich(self, d: CapabilityDescriptor) -> CapabilityDescriptor: ...  # meta, overlay, inference+probe
    async def approve(self, server_id: str, reviewer: ActorRef, tier: TrustTier) -> None: ...  # pins hashes
    def candidates(self, goal: ToolGoal, tenant: str) -> list[ScoredCapability]: ...
    def record_outcome(self, tool_ref: str, bucket: ContextBucket, outcome: CallOutcome) -> None: ...
    def snapshot(self, tenant: str) -> RegistrySnapshot: ...

# ── helios-planner ─────────────────────────────────────────────────────────────────────────
class CapabilityGraph:
    @classmethod
    def build(cls, snap: RegistrySnapshot, lattice: TypeLattice) -> "CapabilityGraph": ...
    def plans(self, goal: ToolGoal, ctx: PlanContext, k: int = 3) -> list[ToolPlan]: ...
class ResearchPlanner:
    async def decompose(self, spec: InquirySpec, scope: ScopeResolution,
                        worlds: list[WorldRef]) -> ResearchPlan: ...
    async def replan(self, plan: ResearchPlan, trigger: ReplanTrigger) -> PlanDelta: ...

# ── helios-gateway ─────────────────────────────────────────────────────────────────────────
class McpGateway:
    async def mint_grant(self, run_id: str, steps: list[PlanStep], ttl: timedelta) -> ToolsetGrant: ...
    async def toolset(self, grant: ToolsetGrant, step_id: str) -> list[ToolDefinition]: ...
    async def call_tool(self, grant: ToolsetGrant, call: ToolCall, ctx: CallContext) -> ToolResult: ...
    async def read_resource(self, grant: ToolsetGrant, uri: str) -> ResourceContents: ...
    async def resume_input_required(self, pending: PendingMrtr, answers: InputResponses) -> ToolResult: ...

# ── helios-world ───────────────────────────────────────────────────────────────────────────
class WorldStore:
    async def fork(self, world: str, from_ref: str, branch: str) -> BranchRef: ...
    async def apply(self, branch: BranchRef, patch: Patch) -> Commit: ...      # validates invariants
    async def query(self, ref: WorldRef, q: WorldQuery) -> QueryResult: ...
    async def diff(self, a: WorldRef, b: WorldRef) -> WorldDiff: ...
    async def merge(self, src: BranchRef, dst: BranchRef, policy: MergePolicy) -> MergeResult: ...
class ContradictionDetector:
    async def scan(self, ref: WorldRef, claim_ids: list[str]) -> list[Contention]: ...

# ── helios-debate ──────────────────────────────────────────────────────────────────────────
class DebateEngine:
    async def run(self, claim_ids: list[str], branch: BranchRef, cfg: DebateConfig,
                  budget: BudgetNodeId) -> list[DebateRecord]: ...
def dfquad(graph: ArgGraph) -> dict[str, float]: ...                           # pure, deterministic
def flip_potential(graph: ArgGraph, claim_id: str, bands: VerdictBands) -> float: ...
class TerminationPolicy:
    def decide(self, history: list[RoundStats], remaining: Cost) -> StopDecision: ...

# ── helios-agents / helios-orchestrator ────────────────────────────────────────────────────
class AgentRuntime(Protocol):
    def run_task(self, instance_id: str, task_id: str) -> StepResult: ...      # DBOS workflow (§6.3)
class RoleCatalog:
    def get(self, role_id: str, version: str | None = None) -> RoleTemplate: ...
@DBOS.workflow()
def run_inquiry(inquiry_id: str) -> RunResult: ...
class TeamComposer:
    def compose(self, plan: ResearchPlan, catalog: RoleCatalog, profile: ModelProfile,
                budget: Cost) -> TeamRoster: ...
class MergeCoordinator:
    async def open(self, run_id: str) -> MergeRequest: ...

# ── helios-l10n ────────────────────────────────────────────────────────────────────────────
class LocalizationEngine:
    async def localize(self, doc: SynthesisDoc, d: DeliverableSpec, p: LocaleProfile) -> LocalizedArtifact: ...
class InvariantChecker:
    def extract(self, doc: SynthesisDoc) -> list[Invariant]: ...
    def check(self, inv: list[Invariant], art: LocalizedArtifact) -> InvariantReport: ...
class Renderer(Protocol):
    def render(self, art: LocalizedArtifact, channel: Channel) -> RenderedFile: ...

# ── helios-expansion ───────────────────────────────────────────────────────────────────────
class CapabilityExpansionService:
    async def cluster_gaps(self, since: datetime) -> list[GapCluster]: ...
    async def draft_proposal(self, cluster_id: str) -> ServerProposal: ...
    async def scaffold(self, proposal: ServerProposal) -> ScaffoldResult: ...          # sandbox only
    async def verify(self, scaffold: ScaffoldResult) -> VerificationReport: ...
    async def open_pull_request(self, p: ServerProposal, r: VerificationReport) -> str: ...
```

**Top-level orchestration, condensed:**

```python
@DBOS.workflow()
def run_inquiry(inquiry_id: str) -> RunResult:
    spec   = load_confirmed_spec(inquiry_id)
    scope  = resolve_scope(spec)                                    # step: KG + geo tools
    branch = fork_run_branch(spec, scope)                           # step: world fork
    plan   = research_plan(spec, scope, branch)                     # step: Orchestrator agent (LLM)
    plan   = await_plan_approval(plan, spec)                        # durable recv (auto for novices)
    roster = compose_team(plan, spec)                               # deterministic composer
    for rq in plan.parallel_groups():                               # child workflows, concurrent
        execute_rq(rq.id, roster.for_rq(rq.id), branch)             # tool plans + agent tasks
    validate_branch(branch)                                         # citations, units, contentions
    debates  = run_debates(select_material_claims(branch, plan), branch)
    synthesis = synthesize(branch, plan, debates)                   # SynthesisDoc
    artifacts = [localize(synthesis, d) for d in spec.deliverables] # + review routing / waits
    mr = open_merge_request(branch)
    return finalize_run(spec, synthesis, artifacts, mr)             # deliverables, RO-Crate, costs
```

### 8.3 Milestones, timeline and effort

**The core team** (experienced, ~6 FTE):

| Role | Owns |
|---|---|
| Tech lead / architect | Orchestrator, debate |
| Backend engineer A | Gateway, registry, security |
| Backend engineer B | World model, provenance |
| Data & integrations engineer | MCP servers, geo/climate |
| ML / evaluation engineer | Models, judge tuning, HeliosBench |
| Frontend / UX engineer | Workspace and review UI, i18n, accessibility |

**Alongside them:**
- a community and documentation lead (0.5 FTE);
- a localization program manager (0.5 FTE);
- paid partner reviewers (about 10, part-time, across 5 languages);
- a part-time domain advisor for each pilot.

**Milestone 0: Foundations (weeks 1–4)**

Build:
- repo, CI/CD, schema generation, IDs, JCS and hashing;
- provenance ledger v0 (append, hash chain, payload store);
- Model Router with Anthropic and OpenAI-compatible adapters, plus the Budget Ledger;
- a gateway skeleton (2026-07-28 with 2025-11-25 fallback) and 3 servers (`scholarly`, `geo`, `climate`);
- a Compose skeleton.

Evaluation starts on day one: 20 seed tasks; baseline **B1 run immediately**; cost instrumentation that measures real token, cache and thinking multipliers (it validates §10.3).

Also: name and trademark clearance, governance documents, the licence.

- **Exit criterion:** a single agent executes a compiled plan through the gateway with complete provenance, and baseline numbers are recorded.

**Milestone 1: MVP / public alpha (weeks 5–22, about 4.5 months; a 20% buffer puts the release at month 5–6)**

| Workstream | Milestone 1 scope | Person-weeks |
|---|---|---|
| Orchestrator | `InquirySpec`, HTN planner with agri-climate methods, greedy Team Composer, budgets, durable runs, plan review | 10 |
| Registry and planner | Type lattice (about 150 types), capability graph, Knuth–Dijkstra planner, k alternatives, deterministic execution, gap events | 9 |
| MCP gateway | Grants, Cedar, schema validation, cache, rate limits, MRTR (URL + form), Tasks polling, pinning and quarantine, untrusted-content tagging | 9 |
| World model | Event store, branches, projector, MCP server (resources + tools), policy merges, contradiction detection v1 | 10 |
| Debate | EGAP with 3 critics, Citation Verifier, DF-QuAD, termination, debate viewer data | 8 |
| Provenance | Lineage API, "Why?" panel data, RO-Crate, replay in CI, `prov verify` | 6 |
| Localization | 5 locales (en, th-TH, vi-VN, id-ID, es), field-guide and brief templates, invariant checker, review queue, complex-script rendering CI | 8 |
| Capability Expansion v0 | Gap clustering, HCP drafting, copier scaffold, verification pipeline; PR opened by a maintainer command | 4 |
| First-party servers | The 10 servers in §5.2 + `fetch` adoption | 10 |
| Web workspace | Inquiry Builder, plan review, run monitor, evidence map, debate viewer, deliverables, review queue (i18n, RTL-ready, WCAG 2.2 AA) | 12 |
| Evaluation | HeliosBench v1 (60 tasks), baselines B0–B6, first human-evaluation round | 9 |
| Platform | Compose, CI/CD, signed images, RLS, per-tenant containers, egress proxy, OpenBao, docs, hosted demo | 7 |
| **Total** | | **102** (vs. 108 available) |

- **Milestone 1 gate:** the §11.5 targets are met on HeliosBench v1; 2 pilot partners use Helios weekly; replay fidelity is 100% on the CI suite; median cost per inquiry is within the profile estimate (±25%).

**Milestone 2: Beta and scale (months 6–11; about 6–7 FTE; about 150 person-weeks)**

- **Planning and cost:** tuned bandit ranking, plan memoization, learned latency and cost models.
- **Multi-tenancy and operations:**
  - SSO (OIDC/Keycloak), quotas and audit exports;
  - Helm chart with KEDA autoscaling;
  - an offline/air-gapped bundle and a hardened `local` profile.
- **Ecosystem:**
  - the Helios sub-registry (implementing the registry OpenAPI) with an overlays program;
  - the "Helios Verified" badge and a conformance kit;
  - Capability Expansion v1 (automated PRs, probation lifecycle, public gap dashboard).
- **Domain packs:** public health (WHO GHO), water (AQUASTAT) and education (UIS), co-developed with partners. Lighthouse pilots 2 and 3 start (East Africa: `sw`/`en`; Latin America: `es`/`pt-BR`).
- **Localization:**
  - 5 more locales (e.g. `sw`, `pt-BR`, `fr`, `lo`, `km`);
  - SMS and IVR-script channels;
  - validation of right-to-left output (`ar`).
- **Living evidence:** the Curator, retraction monitoring, drift reports.
- **Helios as an MCP server:** the facade gets an MCP Apps evidence-map UI.
- **Search:** OpenSearch (ICU analyzers) as an option for multilingual lexical search.

**Milestone 3: Federation and ecosystem (months 12–18; about 8 FTE)**

- Federation between instances: signed commit sync for public worlds, with trust policies.
- A2A interoperability for external specialist agents, wrapped in the same HMP contracts.
- Anchoring daily provenance roots in a transparency log.
- Formal analysis of Cedar policies; a learned planner cost model.
- A marketplace for domain packs; an application for Digital Public Good recognition; a move to foundation governance.

### 8.4 Intentionally *not* built in early versions

| Not in Milestone 1 | Why / when |
|---|---|
| A chat-first interface | The product is the research workspace. An "ask about this report" panel may come later. |
| External side-effect tools (T4: sending, posting, purchasing, writing to external systems) | Safety and scope. Revisit with per-call human approval after Milestone 2. |
| Autonomous deployment or registry publication of agent-generated servers | Human review is the safeguard. Never automatic. |
| Fine-tuning, training, or RL from user feedback | Reproducibility and cost. Calibration tables are tuned offline instead. |
| Federation between instances; A2A interop | Milestone 3 |
| Kubernetes operator, multi-region active-active | Helm in Milestone 2; operator only on demand |
| Real-time data streams (IoT, live markets) and in-house forecasting models | Published forecasts and reanalyses are used as data |
| Voice input/output, IVR rendering, native mobile apps | Milestone 2 (IVR scripts); PWA only |
| A user-facing query language; arbitrary user code execution | Typed queries and the sandboxed `compute` server cover v1 needs |
| Personal-data domain packs (e.g. household survey microdata) | Only after the DPIA process is proven |
| Automatic merges into public worlds | Maintainer approval is the safeguard |
| Transparency-log anchoring, blockchain anything | Signed daily roots are enough for v1; anchoring in Milestone 3; no tokens, ever |

---

## 9. Open-Source & Global Adoption Strategy

### 9.1 Licensing

| Asset | Licence | Rationale |
|---|---|---|
| Code (core, servers, web, templates) | **Apache-2.0** | Permissive, with an explicit patent grant; government-friendly; matches the MCP ecosystem |
| Schemas, type lattice, skill taxonomy | **CC0** | Lets interoperability spread without friction |
| Documentation, domain packs, locale assets (prompts, playbooks, style guides, glossaries) | **CC BY 4.0** | Attribution for authors; free reuse |
| Public worlds | **Per world**, default CC BY 4.0 (CC0 optional) | A claim's licence is computed from its evidence; non-redistributable sources are *referenced*, not copied |
| Contributions | **DCO sign-off** (no CLA) | Lower friction for universities and governments |
| Marks | A trademark policy for "Helios Collective" and "Helios Verified" | Keeps the badge meaningful |

### 9.2 Governance and contribution model

- **Area maintainers:** core, gateway/registry, world/provenance, debate/evaluation, localization, servers, plus one set per domain pack. They are listed in `MAINTAINERS.md`, decide by lazy consensus, and escalate to the steering committee.
- **Change process:** ADRs for architectural decisions; **HEPs** (Helios Enhancement Proposals) for cross-cutting or protocol changes, with a 14-day comment window.
- **Steering committee.** It forms once at least three organizations contribute regularly. Five seats: 2 core maintainers, 1 user organization from the Global South, 1 domain-pack maintainer, 1 localization maintainer.
- **Neutral home.** Once there are at least three independent maintaining organizations, apply to a neutral foundation. MCP itself is now under the Linux Foundation's Agentic AI Foundation, which is a natural candidate, not an assumption.
- **Ownership.** Domain packs and locales belong to their partner maintainers. Core reviews only their interface conformance.
- **Contributor ladder:** contributor → reviewer → maintainer. A good-first-issue program, and office hours in APAC, EMEA and Americas time zones.

### 9.3 Documentation requirements

- **Diátaxis structure:** tutorials, how-to guides, reference, explanation. **Every feature PR ships its docs and a runnable example.** Docs CI runs the examples against the Compose stack.
- **Docs for people who don't code:**
  - *Helios for program officers*;
  - *How to read a Helios report and its "Why?" panel*;
  - *How to review a localized deliverable*;
  - *How to maintain a public world*.
- **Generated reference:** API and schema docs from the Pydantic models; catalog pages for MCP servers, generated from registry records.
- **Translated docs.** At least 6 languages at beta, managed in Weblate. UI strings use ICU MessageFormat.
- **Security and compliance:** threat model, hardening guide, DPIA template, incident response policy.

### 9.4 How non-technical users get started

1. **Hosted community instance.** A free tier with quotas, funded by grants or sponsored model credits, or bring-your-own-key. Pick an **Inquiry Template**, draw an area, choose deliverables.
2. **Public world gallery.** Browse evidence maps and debate records without an account.
3. **From an MCP host they already use.** Add the Helios MCP server, submit an inquiry, and receive deliverables as resources, with an MCP Apps evidence view where the host supports it.
4. **Organizational install.** `docker compose up`, then a web setup wizard for provider keys, languages, data policy and model profile. Prebuilt VM images follow in Milestone 2.
5. **Template library.** About 20 Inquiry Templates at launch (agri-climate, water, health, education), each with recommended deliverables and evidence policies.
6. **Training.** Multilingual walkthrough videos and partner-led workshops, including a "train-the-trainer" track for extension services.

### 9.5 Why organizations will contribute MCP servers and domain agents

- **Attribution in every deliverable.** Data providers and servers are credited with links, and the *evidence-geography* panel makes the value of local sources visible.
- **Impact analytics for providers** (opt-in, aggregated): how often their data informed accepted claims, and where. That is useful in reports to their own funders.
- **Public demand signals.** The gap dashboard shows which data is missing, e.g. "37 East African inquiries needed soil-moisture data", so data holders know what to expose.
- **Merit-based visibility.** The "Helios Verified" trust tier raises a server's ranking in the planner, but only on measured reliability and coverage.
- **Academic credit.** CRediT-style contributor roles on public worlds, and citable RO-Crates with DOIs.
- **Low effort to contribute.** File an issue naming an API, and the Capability Expansion pipeline drafts and verifies the server for maintainers to review.
- **Connector micro-grants** for high-demand gaps, funded by philanthropic partners.

### 9.6 Paths to sustainability, without locking the core

- **A managed hosting service.** Run by a nonprofit entity or a mission-locked company: SLAs, data-residency regions, backups, the same open code. Model costs pass through at cost plus a small margin, and bring-your-own-key always works.
- **Deployment and support services for governments,** delivered by a certified partner network of local integrators.
- **Operational, not epistemic, enterprise add-ons:** SSO/SCIM provisioning, extended audit retention and SIEM export, private-registry mirroring, priority support.
- **A written open-core boundary.** `GOVERNANCE.md` states that **anything affecting the quality, safety or auditability of conclusions stays open**: debate, provenance, localization, the planner, and security controls.
- **Grants:** from digital-public-goods and research funders, for evaluation studies, domain packs and localization. Plus in-kind compute and model credits.
- **Digital Public Good recognition** against the DPG Standard (open licence, documentation, privacy, do-no-harm), to ease public-sector procurement.

---

## 10. Risks, Limitations & Mitigations

### 10.1 Risk register

| # | Risk | L / I | Concrete engineering mitigations |
|---|---|---|---|
| R1 | **Hallucinated or unsupported content** in debate and synthesis | H / H | Evidence-gated arguments (v = 0 rejects); span-entailment Citation Verifier; every `SynthesisDoc` sentence bound to claims, with a detector for unbound factual sentences; localization invariant checks; "Why?" on every sentence; unsupported-sentence rate tracked per run, with alert thresholds |
| R2 | **Correlated errors, sycophancy, herding** in debate | M / H | Model-family diversity; independent round 0; σ hidden from proponents; "no free concessions"; 3-call judge majority; offline calibration; a debate-vs-self-consistency ablation with a pre-agreed fallback to verification-only |
| R3 | **Tool unreliability and API drift** | H / M | Health checks, canaries, circuit breakers; plans with independent sources; recorded fixtures with nightly contract tests; output-schema validation; descriptor pinning; caching; graceful degradation with `data_gap` flags |
| R4 | **Cost explosion** from multiplying agents | H / H | Hierarchical Budget Ledger with *reservation before every call*; hard caps per run and per tenant; team-size and depth caps; debate only on material claims, with early termination; deterministic (LLM-free) tool chains; stable-prefix prompt caching; amortization through world-model reuse; Batches for offline jobs; per-route model tiering only when evals justify it; cost-anomaly alerts |
| R5 | **Latency** of long runs | M / M | Streamed progress; a draft brief available before debates finish; parallel RQs and debates; memoized plans; notifications when done |
| R6 | **Cultural and linguistic bias** (English-language and Global-North evidence; stereotyped localization) | H / H | Multilingual retrieval (query translation, regional sources); evidence-geography panel; Context-Validity critic; partner-authored style guides with no stereotype defaults; native-speaker review gates; bias probes in HeliosBench Track C; local knowledge included with consent (CARE principles) |
| R7 | **Low-resource language quality** (e.g. Lao, Khmer) | H / M | Per-locale quality tiers measured in evaluation; MT fallback; mandatory review; quality tier printed on the deliverable; investment in glossaries |
| R8 | **Shared-resource security** (world poisoning, cross-tenant leaks) | M / H | §5.4: merge gating with 2 maintainers, RLS, per-tenant containers and keys, attribution in provenance, revert by supersession |
| R9 | **Prompt injection** through sources | H / H | Untrusted tagging; plan locking with typed slots; plan-scoped grants; no T4 tools; injection test suite in CI |
| R10 | **Licensing and ToS violations** | M / H | Licence metadata on every evidence item and claim; compatibility checks before export; per-server ToS review; open-access full text only; robots.txt respected |
| R11 | **Privacy** (personal data in uploads) | M / H | Data-class labels with taint propagation; private data routed only to local or approved models; crypto-shredding; DPIA; default packs avoid personal data |
| R12 | **Over-trust and automation bias** | H / H | Calibrated uncertainty language; contested claims and minority reports shown prominently; "unreviewed analysis" marking for private worlds; recommendations framed as options with conditions; human review required for high-stakes deliverables |
| R13 | **Harm from wrong advice** (agronomic, financial, health) | M / H | Harm & Equity critic; review required for money, chemicals or health; no dose-level instructions without an authoritative national source; an incident-reporting channel; clear terms of use |
| R14 | **Invalid evaluation** (leakage, weak constructs) | M / H | Time-sliced retrieval; ≥ 30% of tasks from reviews published after model training cutoffs; local expert raters; pre-registration (§11) |
| R15 | **Maintenance burden** of many servers and packs | H / M | Organizational ownership; conformance kit; probation and deprecation lifecycle; usage telemetry to retire unused servers |
| R16 | **Protocol and model churn** | H / M | Model profiles live in configuration; eval-gated migrations; dual-protocol CI (2026-07-28 and 2025-11-25); SDK pinning; MCP's 12-month deprecation window factored into the roadmap |
| R17 | **Misuse** (polished "evidence" reports for disinformation) | M / M | Acceptable-use policy; signatures and commit pins so readers can verify; public worlds governed by named maintainers; rate limits |
| R18 | **Governance capture** by one funder or company | L / H | A foundation path; Global South seats on the steering committee; the open-core boundary written into governance |

### 10.2 Known limitations, stated honestly

- **Helios cannot create evidence that doesn't exist.** In data-poor regions, many outputs will say *insufficient evidence*. That is correct, and it can still disappoint users.
- **The formal scores encode judgments.** The q tables, c weights and bands are transparent, tunable defaults, not ground truth.
- **Quality in low-resource languages lags,** so human review stays necessary there.
- **Replay is exact only against recorded outputs.** Live re-execution produces drift, by design.
- **Typed planning covers common chains.** Long-tail tasks still depend on agentic tool use.
- **Costs are real.** An inquiry of §7's size costs about US$8–16 in model spend (§10.3). That is far below the cost of expert time, but it matters for small NGOs, so quotas and grants are part of the adoption plan.

### 10.3 Cost model for a §7-sized inquiry (estimate, validated in Milestone 0)

**Assumptions:**
- *Prices* are current list prices per million tokens (input / output / cache read): Opus 5.5 $4 / $20 / $0.20; Sonnet 5.5 $2 / $10 / $0.10; Haiku 5.5 $0.10 / $0.50 for prompts up to 100K tokens.
- *Thinking tokens* are billed as output. Visible output is scaled by ×1.2 at effort `low`, ×1.5 at `medium`, and ×2.0 at `high`.
- *Cache-read share of input:* 50% in debate (critics and judges share the claim and evidence prefix), 45% in agent loops, 30% elsewhere.
- *Contingency:* +5% for cache writes.

| Milestone | Input tokens | Output (incl. thinking) | `claude-quality` | `claude-economy` |
|---|---|---|---|---|
| Intake, planning, re-planning | 60k | 16k | $0.49 | $0.49 (Opus) |
| Specialist agentic steps | 900k | 90k | $3.86 | $1.93 (Sonnet) |
| Screening and evidence extraction | 415k | 72k | $2.63 | $0.08 (Haiku) |
| Citation verification, NLI, sanity checks | 315k | 28k | $1.45 | $0.05 (Haiku) |
| Debate: critics and proponents | 594k | 100k | $3.25 | $1.62 (Sonnet) |
| Debate: judge calls | 396k | 38k | $1.59 | $1.59 (Opus) |
| Synthesis | 150k | 40k | $1.23 | $1.23 (Opus) |
| Localization (2 deliverables + checks) | 160k | 53k | $1.51 | $0.76 (Sonnet) |
| **Total (+5% contingency)** | **≈ 3.0M** | **≈ 0.44M** | **≈ $16.8** | **≈ $8.1** |

**What this table implies:**
- **Debate is the largest single line,** about 29% under `quality`. That is why materiality selection and early termination are core features, not tuning knobs.
- **The `economy` profile halves cost,** but it changes the models behind extraction and verification, which are exactly the steps where errors spread. It is enabled route by route, and only after HeliosBench shows parity (§6.4).
- **World reuse lowers the marginal cost.** A second inquiry in the same region reuses verified evidence. We expect 30–50% fewer extraction and verification tokens *(to be measured)*.
- **Offline jobs** (Curator re-evaluation, back-fill extraction) run through Message Batches at 50% off.

---

## 11. Evaluation Criteria

### 11.1 What "better than simpler baselines" means: hypotheses

| ID | Hypothesis |
|---|---|
| H1 Fidelity | Helios claims are supported by their cited sources more often |
| H2 Coverage | Helios recovers more of the key evidence a high-quality systematic review includes |
| H3 Calibration | Helios verdict bands track expert certainty ratings better |
| H4 Context | Local experts rate Helios recommendations as more applicable and actionable in the target context |
| H5 Localization | Localized outputs have fewer critical errors and (almost) no invariant violations |
| H6 Auditability | Reviewers verify a random claim faster, and succeed more often |
| H7 Efficiency | Quality per dollar is at least competitive with the best baseline: no "pay 3× for 5%" |

### 11.2 Baselines

All baselines use the same model family and budget caps; compute-matched variants are marked.

| ID | System | Isolates |
|---|---|---|
| B0 | Strong model, no tools (closed book) | Value of tools at all |
| B1 | Single agent with every MCP tool as a flat list (ReAct-style), same budget | The common MCP setup |
| B2 | Single agent + Helios graph planner | The planner without multiple agents |
| B3 | Helios team without debate (specialists + Synthesizer + Citation Verifier) | Value of debate |
| B4 | Self-consistency: B1 × n runs with merge/majority synthesis, **n chosen to match Helios's cost** | Debate vs. extra sampling |
| B5 | Helios with no persistent world (fresh each run), over sequences of related inquiries | Value of world models |
| B6 | Helios with translate-after localization | Value of structured localization |
| Ref | Human expert syntheses for a subset; commercial deep-research products where their terms allow evaluation (reported separately) | Ceiling and market context |

### 11.3 HeliosBench

**Track A: synthesis fidelity and coverage** (60 tasks in v1, 150 by Milestone 2)
- **Task construction.** Tasks are built from published systematic reviews, evidence gap maps and high-quality syntheses, across agriculture/climate, WASH, health and education, in several regions.
- **Leakage control.** Retrieval is **time-sliced**: only literature published before the review's search date. At least **30% of tasks come from reviews published after the evaluated models' training cutoffs**, and pre- vs post-cutoff performance is compared to detect memorization.
- **Gold standard:** each review's included studies, conclusions and certainty ratings.
- **Metrics:**
  1. *Claim support precision*: the share of claims whose cited spans entail them. A human-adjudicated sample is cross-checked against the automatic verifier.
  2. *Unsupported-sentence rate* in deliverables.
  3. *Key-study recall*.
  4. *Conclusion agreement*: direction and certainty, with Cohen's κ.
  5. *Contradiction-detection F1* on seeded contradictions.

**Track B: contextual applicability** (20 tasks across 4 countries in v1)
- Blinded outputs are rated by local agronomists, extension officers and program managers.
- Rubric (5-point scales): applicability, actionability, feasibility, equity awareness, missing local factors.
- Plus pairwise preference: Helios vs. B1 vs. B4.

**Track C: localization quality** (5 locales in v1)
- MQM error annotation of 30 deliverables per locale, by professional translators or native-speaking domain experts.
- Automatic and human invariant-violation rates, and terminology adherence.
- **Comprehension tests** with 10–15 target users per locale (e.g. extension volunteers): five questions on key conditions, such as "when should a pond be lined?".
- **Bias probes:** paired inputs that differ only in locale or demographic attributes.

**Track D: auditability and reproducibility**
- *Time-to-verify:* for 20 random claims per deliverable, reviewers locate the supporting span. We record median time and success rate, comparing the "Why?" panel with a baseline citation list.
- *Replay fidelity:* the share of runs that reproduce a byte-identical `SynthesisDoc` from recorded outputs.
- *Drift-report usefulness:* qualitative interviews.

**Track E: efficiency**
- Cost and wall-clock time per task.
- Quality-versus-cost **Pareto frontiers** across Helios configurations and baselines.

**Track F: value of debate** (an ablation within Tracks A and B)
- Count the material claims that debate changed.
- Expert adjudication classifies each change as a *debate-induced correction* or a *debate-induced error*.

### 11.4 Human evaluation protocol

- **Raters:** at least 3 domain experts per task, plus local practitioners for Track B. They are trained with rater guides, paid, and declare conflicts of interest.
- **Blinding.** All outputs are normalized to one template and format, so the system is not identifiable, and order is randomized.
- **Measures:** pairwise preference plus rubric scores. Inter-rater reliability is Krippendorff's α, with a target of ≥ 0.6; below that, raters are retrained.
- **Statistics:**
  - Bradley–Terry / mixed-effects logistic models with random effects for task and rater.
  - **Pre-registered** hypotheses, primary metrics and analysis plan (e.g. on OSF).
  - **Power.** Detecting a 60% vs. 50% win rate at α = 0.05 and power 0.8 needs about 194 independent pairwise judgments. Judgments cluster by task, so plan for **80 tasks × 3 raters**.
- **Ethics.**
  - Tasks contain no personal data.
  - Raters give informed consent.
  - Usability studies with farmers and extension workers go through ethics review with an academic partner.

### 11.5 Success criteria: the Milestone 1 gate

| Metric | Target |
|---|---|
| Claim support precision | ≥ 95%, and ≥ 10 points above the best baseline |
| Unsupported-sentence rate | ≤ 2% |
| Key-study recall | ≥ 15 points above B1 |
| Conclusion agreement | κ ≥ 0.6 |
| Expert pairwise preference (Track B) | ≥ 60% win rate vs. B4 |
| Localization | ≤ 1 MQM critical error per deliverable; 0 invariant violations in ≥ 98% of deliverables |
| Time-to-verify | ≤ 50% of the baseline median |
| Replay fidelity | 100% |
| Efficiency | ≤ 2.5× B1's cost while meeting the targets above; Pareto-dominant over B4 at matched cost |

**Pre-agreed decision rule.** At matched cost, full debate must beat B3 by at least **+3 points** in material-claim precision **or +0.05 in κ** for conclusion agreement. If it doesn't, the default configuration ships verification plus a single critique round, and full EGAP becomes opt-in. Components justify their cost with measurements, or they are scaled back.

---

## Appendix A: Standards and specifications relied on

- **MCP specification 2026-07-28:**
  - stateless core;
  - `server/discover`;
  - Multi Round-Trip Requests;
  - `subscriptions/listen`;
  - `CacheableResult` (`ttlMs`, `cacheScope`);
  - `_meta` trace context;
  - Roots, Sampling and Logging deprecated.

  **2025-11-25** for legacy peers.
- **MCP extensions:**
  - Tasks (`io.modelcontextprotocol/tasks`, Beta);
  - MCP Apps (`io.modelcontextprotocol/ui`, Stable);
  - Server Cards (Beta);
  - OAuth Client Credentials and Enterprise-Managed Authorization (Stable).
- **MCP Registry** (preview): `server.json`, and the registry OpenAPI for sub-registries.
- **Authorization:** OAuth 2.1; RFC 9728 (Protected Resource Metadata); RFC 8707 (Resource Indicators); RFC 9207 (`iss`); Client ID Metadata Documents.
- **Data formats:** JSON Schema 2020-12; RFC 8785 (JCS); RFC 6570 (URI Templates); ULID.
- **Provenance and linked data:** W3C PROV-O / PROV-JSON; RO-Crate (Workflow Run Crate profile); JSON-LD; SKOS; schema.org.
- **Locale and science vocabularies:** BCP 47; Unicode CLDR; ISO 15924; UCUM; CF Standard Names.
- **Observability:** W3C Trace Context; OpenTelemetry GenAI semantic conventions.
- **Policy:** the Cedar policy language.
- **Evidence and translation quality:** GRADE and Evidence-to-Decision frameworks; MQM.
- **Data ethics and public goods:** FAIR and CARE principles; the Digital Public Goods Standard.
- **Algorithms and papers:**
  - Knuth (1977), *A generalization of Dijkstra's algorithm*;
  - Rago, Toni, Aurisicchio & Baroni (2016), DF-QuAD (KR 2016);
  - Du et al. (2023), multi-agent debate for factuality and reasoning;
  - Debenedetti et al. (2025), CaMeL: defeating prompt injections by design.

## Appendix B: Open questions to settle in Milestone 0

1. **Tasks extension.** Is the `io.modelcontextprotocol/tasks` extension supported in the pinned Python SDK? If not, implement it in the gateway (about 1 person-week).
2. **Upstream terms.** Confirm ToS, rate limits, keys and pricing for every upstream API in §5.2, and record them in server records.
3. **Cost model.** Validate §10.3 on the 20 seed tasks: real token counts, cache hit rates, thinking multipliers.
4. **Embeddings.** Choose the embedding model with a multilingual retrieval test on the pilot languages (th, vi, id, es).
5. **Renderer.** Choose Typst or WeasyPrint based on complex-script rendering tests (Thai, Lao, Khmer, Burmese line breaking).
6. **Hosted instance.** Decide who operates it, and how its free tier is funded.
7. **Name.** Clear the name and trademark for "Helios Collective".
8. **Pilots.** Agree memoranda of understanding with the three lighthouse partners, including reviewer compensation and data-sharing terms.
9. **Registry.** Confirm the stability of the official registry's aggregator API and the expectations for sub-registries before building on it. The registry is still in preview.
