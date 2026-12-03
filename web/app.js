// Helios web UI: submits an inquiry to the API, polls it, and shows the brief and key metadata. No dependencies.
"use strict";

const $ = (id) => document.getElementById(id);
const form = $("ask");
const statusEl = $("status");
const submitBtn = $("submit");
const RUN_ID = /^run_[0-9A-HJKMNP-TV-Z]{26}$/;
let pollTimer = null;

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// Inline markdown for the subset the briefs use: `code`, **bold**, and a segment wrapped in _…_.
function inline(text) {
  let s = text;
  let italic = false;
  if (s.length > 2 && s.startsWith("_") && s.endsWith("_")) {
    s = s.slice(1, -1);
    italic = true;
  }
  const html = s.split(/(`[^`]+`)/).map((part) => {
    if (part.startsWith("`") && part.endsWith("`") && part.length > 1) {
      return `<code>${escapeHtml(part.slice(1, -1))}</code>`;
    }
    return escapeHtml(part).replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  }).join("");
  return italic ? `<em>${html}</em>` : html;
}

// Block markdown: #/##/### headings, "- " lists and paragraphs. Everything is escaped before it becomes HTML.
function renderMarkdown(md) {
  const out = [];
  let inList = false;
  const closeList = () => { if (inList) { out.push("</ul>"); inList = false; } };
  for (const raw of String(md || "").split("\n")) {
    const line = raw.trimEnd();
    const heading = /^(#{1,3})\s+(.*)$/.exec(line);
    if (heading) {
      closeList();
      const level = heading[1].length;
      out.push(`<h${level}>${inline(heading[2])}</h${level}>`);
    } else if (/^\s*-\s+/.test(line)) {
      if (!inList) { out.push("<ul>"); inList = true; }
      out.push(`<li>${inline(line.replace(/^\s*-\s+/, ""))}</li>`);
    } else if (line.trim() === "") {
      closeList();
    } else {
      closeList();
      out.push(`<p>${inline(line.trim())}</p>`);
    }
  }
  closeList();
  return out.join("\n");
}

function setStatus(text, isError = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle("error", isError);
}

function pill(text, kind) {
  const span = document.createElement("span");
  span.className = `pill ${kind || ""}`.trim();
  span.textContent = text;
  return span;
}

function counts(obj, skipZero = true) {
  return Object.entries(obj || {})
    .filter(([, n]) => !skipZero || n > 0)
    .map(([k, n]) => `${n} ${k.replace(/_/g, " ")}`)
    .join(" · ");
}

function addMeta(dl, label, value) {
  const div = document.createElement("div");
  const dt = document.createElement("dt");
  const dd = document.createElement("dd");
  dt.textContent = label;
  if (value instanceof Node) dd.append(value); else dd.textContent = value;
  div.append(dt, dd);
  dl.append(div);
}

function code(text) {
  const el = document.createElement("code");
  el.textContent = text;
  return el;
}

function showBrief(text) {
  $("brief").innerHTML = renderMarkdown(text || "_No brief was produced._");
}

function renderResult(job) {
  const r = job.result;
  const meta = $("meta");
  meta.replaceChildren();
  $("result").hidden = false;

  // Green only when the run finished, its records verify and every research question was answered.
  const q = r.questions || { total: 0, answered: 0, items: [] };
  let outcome = [r.outcome.replace(/_/g, " "), "bad"];
  if (r.outcome === "completed" && r.ok) {
    if (r.complete) outcome = ["answered", "ok"];
    else if (q.answered > 0) outcome = ["partly answered", "warn"];
    else outcome = ["not answered", "bad"];
  }
  addMeta(meta, "Outcome", pill(outcome[0], outcome[1]));
  if (q.total) {
    const open = q.items.filter((i) => i.status !== "answered").map((i) => `${i.id} ${i.status}`);
    addMeta(meta, "Research questions", `${q.answered} of ${q.total} answered${open.length ? ` (${open.join(", ")})` : ""}`);
  }
  addMeta(meta, "Run", code(job.run_id));
  addMeta(meta, "Places", r.places.length
    ? r.places.map((p) => (p.local_name ? `${p.name} (${p.local_name})` : p.name) + `, ${p.country}`).join("; ")
    : `none resolved${r.unresolved.length ? ` (${r.unresolved.join(", ")})` : ""}`);
  addMeta(meta, "Claims", `${r.claims.total}${r.claims.total ? ` · ${counts(r.claims.verification) || "none checked"}` : ""}`);
  const verdicts = { ...r.debate.verdicts };
  delete verdicts.refined;
  addMeta(meta, "Debate", r.debate.mode === "off"
    ? "off"
    : `${r.debate.mode} · ${counts(verdicts) || "no claims debated"}${r.debate.verdicts.refined ? ` · ${r.debate.verdicts.refined} refined` : ""}`);
  const prov = r.provenance;
  addMeta(meta, "Provenance", pill(prov.verified
    ? `verified · ${prov.events} events`
    : `not verified (chain ${prov.chain_ok ? "ok" : "broken"}, world ${prov.world_ok ? "ok" : "broken"})`,
  prov.verified ? "ok" : "bad"));
  addMeta(meta, "Tool calls · cost", `${r.cost.tool_calls} · $${r.cost.total_usd} of $${r.cost.budget_usd}`);
  if (r.gaps.length) addMeta(meta, "Not covered", r.gaps.map((g) => g.topic).join(", "));
  if (r.errors.length) addMeta(meta, "Errors", r.errors.join("; "));

  const tabs = $("tabs");
  tabs.replaceChildren();
  const views = [{ label: "English", text: r.brief }];
  if (r.localized_brief) {
    const name = r.localized_brief.locale === "th-TH" ? "ภาษาไทย (th-TH)" : r.localized_brief.locale;
    views.push({ label: name, text: r.localized_brief.text, lang: r.localized_brief.locale });
  }
  tabs.hidden = views.length < 2;
  const select = (i) => {
    [...tabs.children].forEach((b, j) => b.setAttribute("aria-selected", String(i === j)));
    $("brief").lang = views[i].lang || "en";
    showBrief(views[i].text);
  };
  views.forEach((v, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "tab";
    b.setAttribute("role", "tab");
    b.textContent = v.label;
    b.addEventListener("click", () => select(i));
    tabs.append(b);
  });
  select(views.length - 1);

  const list = $("claims");
  list.replaceChildren();
  $("claims-box").hidden = r.claims.items.length === 0;
  $("claims-box").querySelector("summary").textContent = `Claims (${r.claims.items.length})`;
  for (const c of r.claims.items) {
    const li = document.createElement("li");
    const text = document.createElement("div");
    text.textContent = c.statement;
    const tags = document.createElement("div");
    tags.className = "tags";
    tags.append(code(c.id));
    if (c.rq_id) tags.append(pill(c.rq_id));
    if (c.verification) tags.append(pill(c.verification, c.verification === "verified" ? "ok" : "warn"));
    if (c.debate) tags.append(pill(c.debate.replace(/_/g, " "), c.debate === "accepted" ? "ok" : "warn"));
    li.append(text, tags);
    list.append(li);
  }
}

function errorText(body, fallback) {
  if (!body) return fallback;
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail)) return body.detail.map((d) => d.msg).join("; ");
  return fallback;
}

// Show the question and options of the run in the form, so a run opened from a link matches what is on screen.
function fillForm(job) {
  $("question").value = job.question;
  $("debate").checked = job.options.debate !== "off";
  $("thai").checked = job.options.locale === "th-TH";
}

async function poll(runId, startedAt, fromLink = false) {
  clearTimeout(pollTimer);
  let job;
  try {
    const res = await fetch(`inquiry/${encodeURIComponent(runId)}`);
    const body = await res.json().catch(() => null);
    if (!res.ok) throw new Error(errorText(body, `HTTP ${res.status}`));
    job = body;
  } catch (err) {
    setStatus(`Could not read run ${runId}: ${err.message}`, true);
    submitBtn.disabled = false;
    return;
  }
  if (fromLink) fillForm(job);
  const seconds = Math.round((Date.now() - startedAt) / 1000);
  if (job.status === "queued" || job.status === "running") {
    setStatus(`${job.status === "queued" ? "Queued" : "Running"} · ${runId} · ${seconds}s`);
    pollTimer = setTimeout(() => poll(runId, startedAt), 800);
    return;
  }
  submitBtn.disabled = false;
  if (job.status === "failed") {
    setStatus(`The inquiry failed: ${job.error || "unknown error"}`, true);
    return;
  }
  setStatus(`Finished ${runId}${job.finished_at ? ` at ${new Date(job.finished_at).toLocaleTimeString()}` : ""}.`);
  renderResult(job);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = $("question").value.trim();
  const payload = { question, debate: $("debate").checked, locale: $("thai").checked ? "th-TH" : null };
  submitBtn.disabled = true;
  setStatus("Submitting…");
  try {
    const res = await fetch("inquiry", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const body = await res.json().catch(() => null);
    if (!res.ok) throw new Error(errorText(body, `HTTP ${res.status}`));
    history.replaceState(null, "", `#${body.run_id}`);
    poll(body.run_id, Date.now());
  } catch (err) {
    setStatus(`Could not submit: ${err.message}`, true);
    submitBtn.disabled = false;
  }
});

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => { $("question").value = chip.dataset.q; $("question").focus(); });
});

async function checkHealth() {
  const el = $("health");
  try {
    const res = await fetch("health");
    const h = await res.json();
    const offline = h.offline_fixtures.climate && h.offline_fixtures.scholarly;
    el.textContent = `API ${h.status} · ${offline ? "offline fixtures" : "live or mixed data"}`;
    el.className = "pill ok";
  } catch {
    el.textContent = "API unreachable";
    el.className = "pill bad";
  }
}

checkHealth();
const fromHash = location.hash.slice(1);
if (RUN_ID.test(fromHash)) {
  submitBtn.disabled = true;
  poll(fromHash, Date.now(), true);
}
