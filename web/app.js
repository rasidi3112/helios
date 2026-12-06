// Helios web UI: submits an inquiry to the API, polls it, and shows the brief and key metadata. No dependencies.
"use strict";

const $ = (id) => document.getElementById(id);
const form = $("ask");
const statusEl = $("status");
const submitBtn = $("submit");
const RUN_ID = /^run_[0-9A-HJKMNP-TV-Z]{26}$/;
const HEALTH_EVERY_MS = 15000;
let pollTimer = null;
let health = null; // the last /health answer: known places, offline coverage

// Readable names for the "Not covered" topics. The brief keeps the full detail for each.
const GAP_LABELS = {
  "tool:monthly_climatology": "Climate normals",
  "tool:rainfall_seasonality": "Rainfall seasonality",
  "tool:search_works": "Literature search",
  "tool:get_work": "Literature lookup",
  "tool:resolve_place": "Place lookup",
  "tool:find_places": "Place lookup",
  "tool:admin_to_bbox": "Place boundaries",
  literature: "Literature",
  flooding: "Flood hazard",
  crop_yields: "Crop yields",
  markets: "Market prices",
  soils: "Soils",
};

function gapLabel(topic) {
  if (GAP_LABELS[topic]) return GAP_LABELS[topic];
  if (topic.startsWith("server:")) return `${topic.slice(7)} server unavailable`;
  const words = topic.replace(/^tool:/, "").replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function listNames(names) {
  if (names.length < 2) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// Web addresses and DOIs (written doi:10.…) become links. Trailing punctuation stays outside the link.
const LINK = /(https?:\/\/[^\s<>"'`]+|doi:10\.\d{4,9}\/[^\s<>"'`]+)/;

function link(target) {
  const trimmed = target.replace(/[.,;:!?)\]]+$/, "");
  const rest = target.slice(trimmed.length);
  const href = trimmed.startsWith("doi:") ? `https://doi.org/${trimmed.slice(4)}` : trimmed;
  return `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer">${escapeHtml(trimmed)}</a>`
    + escapeHtml(rest);
}

function prose(text) {
  return text.split(LINK).map((part, i) => (i % 2 === 1
    ? link(part)
    : escapeHtml(part).replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>"))).join("");
}

// Inline markdown for the subset the briefs use: `code`, **bold**, links, and a segment wrapped in _…_.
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
    return prose(part);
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

function clearResult() {
  $("result").hidden = true;
  $("meta").replaceChildren();
  $("brief").replaceChildren();
  $("claims").replaceChildren();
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
  if (r.gaps.length) {
    const labels = [...new Set(r.gaps.map((g) => gapLabel(g.topic)))];
    const dd = document.createElement("span");
    dd.textContent = labels.join(", ");
    dd.title = r.gaps.map((g) => `${gapLabel(g.topic)}: ${g.detail}`).join("\n");
    addMeta(meta, "Not covered", dd);
  }
  if (r.outcome === "no_places") addMeta(meta, "Why", noPlaceText());
  else if (r.errors.length) addMeta(meta, "Errors", r.errors.join("; "));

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
    text.innerHTML = prose(c.statement);
    const tags = document.createElement("div");
    tags.className = "tags";
    tags.append(code(c.id));
    if (c.rq_id) tags.append(pill(c.rq_id));
    if (c.verification) tags.append(pill(c.verification, c.verification === "verified" ? "ok" : "warn"));
    if (c.debate) tags.append(pill(c.debate.replace(/_/g, " "), c.debate === "accepted" ? "ok" : "warn"));
    li.append(text, tags);
    list.append(li);
  }
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  $("result").scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
}

function noPlaceText() {
  const places = health && health.places && health.places.length ? health.places : null;
  return "Helios did not recognise a place in the question. Name a place it knows"
    + (places ? `, such as ${listNames(places)}.` : ".");
}

// fetch() rejects with a TypeError when the server cannot be reached at all.
function reachText(err) {
  return err instanceof TypeError
    ? "Could not reach the Helios API. Check that the server is still running (make web)."
    : err.message;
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
    setStatus(`Could not read run ${runId}: ${reachText(err)}`, true);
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
  const when = job.finished_at ? ` at ${new Date(job.finished_at).toLocaleTimeString()}` : "";
  if (job.result.outcome === "no_places") setStatus(`Finished ${runId}${when}. ${noPlaceText()}`, true);
  else setStatus(`Finished ${runId}${when}.`);
  renderResult(job);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = $("question").value.trim();
  const payload = { question, debate: $("debate").checked, locale: $("thai").checked ? "th-TH" : null };
  submitBtn.disabled = true;
  clearResult();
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
    setStatus(`Could not submit: ${reachText(err)}`, true);
    submitBtn.disabled = false;
  }
});

// Ctrl+Enter or Cmd+Enter in the question box submits the form.
$("question").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !submitBtn.disabled) {
    event.preventDefault();
    form.requestSubmit();
  }
});

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => { $("question").value = chip.dataset.q; $("question").focus(); });
});

// Names the places the data covers, so the hint matches the server's mode.
function showCoverage(h) {
  const el = $("coverage");
  const climate = h.offline_climate_places;
  if (Array.isArray(climate)) {
    const others = (h.places || []).filter((p) => !climate.includes(p));
    const n = others.length;
    el.textContent = climate.length
      ? `Offline mode: recorded climate data covers only ${listNames(climate)}.`
        + (n ? ` For the ${n} other known place${n === 1 ? "" : "s"}, Helios finds the place but cannot answer climate questions.` : "")
      : "Offline mode: no recorded climate data was found.";
    el.title = n ? `Other known places: ${listNames(others)}` : "";
  } else if (h.places && h.places.length) {
    el.textContent = `Known places: ${listNames(h.places)}.`;
  } else {
    el.textContent = "";
  }
}

// Checked at load and then every 15 s, so the badge turns red when the server stops.
async function checkHealth() {
  const el = $("health");
  try {
    const res = await fetch("health", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const h = await res.json();
    health = h;
    const offline = h.offline_fixtures.climate && h.offline_fixtures.scholarly;
    el.textContent = `API ${h.status} · ${offline ? "offline fixtures" : "live or mixed data"}`;
    el.className = "pill ok";
    showCoverage(h);
  } catch {
    el.textContent = "API unreachable";
    el.className = "pill bad";
  }
}

checkHealth();
setInterval(checkHealth, HEALTH_EVERY_MS);
// Open the run named in the address (#run_…), at load and when a pasted link changes only the hash.
function openFromHash() {
  const fromHash = location.hash.slice(1);
  if (!RUN_ID.test(fromHash)) return;
  submitBtn.disabled = true;
  clearResult();
  poll(fromHash, Date.now(), true);
}

openFromHash();
window.addEventListener("hashchange", openFromHash);
