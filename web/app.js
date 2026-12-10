// Helios web UI: submits an inquiry to the API, polls it, and shows the brief and key metadata. No dependencies.
"use strict";

const $ = (id) => document.getElementById(id);
const form = $("ask");
const statusEl = $("status");
const submitBtn = $("submit");
const RUN_ID = /^run_[0-9A-HJKMNP-TV-Z]{26}$/;
const THAI_SCRIPT = /[\u0E00-\u0E7F]/;
const HEALTH_EVERY_MS = 15000;
let pollTimer = null;
let health = null; // the last /health answer: known places, offline coverage
let healthOk = null; // null until the first check, then true or false
let pageLang = "en";
let lastJob = null;
let statusRender = () => "";
let statusIsError = false;

// Readable names for the "Not covered" topics. The brief keeps the full detail for each.
const GAP_LABELS = {
  en: {
    "tool:monthly_climatology": "Climate normals",
    "tool:rainfall_seasonality": "Rainfall seasonality",
    "tool:get_indicator": "Population",
    "tool:search_works": "Literature search",
    "tool:get_work": "Literature lookup",
    "tool:resolve_place": "Place lookup",
    "tool:find_places": "Place lookup",
    "tool:admin_to_bbox": "Place boundaries",
    literature: "Literature",
    population: "Population",
    flooding: "Flood hazard",
    crop_yields: "Crop yields",
    markets: "Market prices",
    soils: "Soils",
  },
  th: {
    "tool:monthly_climatology": "ค่าภูมิอากาศเฉลี่ย",
    "tool:rainfall_seasonality": "ฤดูกาลของฝน",
    "tool:get_indicator": "ประชากร",
    "tool:search_works": "ค้นหางานวิจัย",
    "tool:get_work": "เปิดงานวิจัย",
    "tool:resolve_place": "ค้นหาพื้นที่",
    "tool:find_places": "ค้นหาพื้นที่",
    "tool:admin_to_bbox": "ขอบเขตพื้นที่",
    literature: "งานวิจัย",
    population: "ประชากร",
    flooding: "ภัยน้ำท่วม",
    crop_yields: "ผลผลิตพืช",
    markets: "ราคาตลาด",
    soils: "ดิน",
  },
};

// Page chrome. The inquiry brief has its own Thai pipeline; these strings are only the page around it.
// They have not been reviewed by a native speaker, same as the rest of the Thai wording.
const STRINGS = {
  en: {
    title: "Helios Collective · Inquiry",
    pageLanguage: "Page language",
    healthTitle: "API status",
    healthChecking: "checking API…",
    healthOk: "API {status} · {mode}",
    healthDown: "API unreachable",
    modeOffline: "offline fixtures",
    modeLive: "live or mixed data",
    askTitle: "Ask a question",
    askHint: "Ask about a place: its rainy season, rainfall and temperature normals, its country's population or cereal yield, or research on a topic there. Every step is recorded in the provenance ledger.",
    questionLabel: "Question",
    questionPlaceholder: "When is the rainy season in Khon Kaen?",
    examples: "Example questions",
    chipRain: "Rainy season in Khon Kaen",
    chipCompare: "Khon Kaen vs Vientiane",
    chipResearch: "Research on drought adaptation",
    chipPopulation: "Population of Khon Kaen",
    chipYield: "Cereal yield in Khon Kaen",
    chipThai: "Ask in Thai",
    debate: "Enable debate",
    thaiOption: "Thai locale (th-TH)",
    submit: "Run inquiry",
    orPress: "or press",
    resultTitle: "Result",
    claims: "Claims",
    footerBefore: "Runs",
    footerAfter: "through the Helios API.",
    submitting: "Submitting…",
    queued: "Queued · {run} · {seconds}s",
    running: "Running · {run} · {seconds}s",
    finished: "Finished {run}{when}.",
    finishedNoPlace: "Finished {run}{when}. {why}",
    atTime: " at {time}",
    failed: "The inquiry failed: {error}",
    readFailed: "Could not read run {run}: {error}",
    submitFailed: "Could not submit: {error}",
    unreachable: "Could not reach the Helios API. Check that the server is still running (make web).",
    outcome: "Outcome",
    researchQuestions: "Research questions",
    ofAnswered: "{answered} of {total} answered",
    openNotes: " ({notes})",
    run: "Run",
    places: "Places",
    noneResolved: "none resolved",
    claimsMeta: "Claims",
    noneChecked: "none checked",
    debateMeta: "Debate",
    off: "off",
    noClaimsDebated: "no claims debated",
    refined: " · {n} refined",
    provenance: "Provenance",
    verified: "verified · {n} events",
    notVerified: "not verified (chain {chain}, world {world})",
    chainOk: "ok",
    chainBroken: "broken",
    cost: "Tool calls · cost",
    toolCost: "{calls} · ${spent} of ${budget}",
    notCovered: "Not covered",
    why: "Why",
    errors: "Errors",
    answered: "answered",
    partly: "partly answered",
    notAnswered: "not answered",
    noPlace: "Helios did not recognise a place in the question. Name a place it knows",
    noPlaceSuch: "Helios did not recognise a place in the question. Name a place it knows, such as {places}.",
    noPlaceEnd: ".",
    serverDown: "{name} server unavailable",
    claimsCount: "Claims ({n})",
    noBriefMd: "_No brief was produced._",
    english: "English",
    thaiTab: "ภาษาไทย (th-TH)",
    copy: "Copy",
    copied: "Copied",
    copyFailed: "Copy failed",
    copyRun: "Copy run id",
    copyAudit: "Copy audit command",
    audit: "Audit",
    coverageAll: "Offline mode: recorded climate data covers every known place: {names}.",
    coverageSome: "Offline mode: recorded climate data covers only {names}.",
    coverageOthersOne: " For the 1 other known place, Helios finds the place but cannot answer climate questions.",
    coverageOthersMany: " For the {n} other known places, Helios finds the place but cannot answer climate questions.",
    coverageNone: "Offline mode: no recorded climate data was found.",
    coverageKnown: "Known places: {names}.",
    otherPlaces: "Other known places: {names}",
    listTwo: "{a} and {b}",
    listMany: "{rest} and {last}",
    mode_off: "off",
    mode_material: "material",
    mode_all: "all",
    word_verified: "verified",
    word_partial: "partial",
    word_unsupported: "unsupported",
    word_unverifiable: "unverifiable",
    word_unchecked: "unchecked",
    word_accepted: "accepted",
    word_contested: "contested",
    word_needs_review: "needs review",
    word_not_debated: "not debated",
    word_refined: "refined",
    word_answered: "answered",
    word_failed: "failed",
    word_completed: "completed",
    word_no_places: "no places",
  },
  th: {
    title: "Helios Collective · การสอบถาม",
    pageLanguage: "ภาษาของหน้า",
    healthTitle: "สถานะ API",
    healthChecking: "กำลังตรวจสอบ API…",
    healthOk: "API {status} · {mode}",
    healthDown: "ติดต่อ API ไม่ได้",
    modeOffline: "ข้อมูลที่บันทึกไว้",
    modeLive: "ข้อมูลสดหรือผสม",
    askTitle: "ถามคำถาม",
    askHint: "ถามเกี่ยวกับพื้นที่ เช่น ฤดูฝน ปริมาณฝนและอุณหภูมิเฉลี่ย ประชากรหรือผลผลิตธัญพืชของประเทศนั้น หรืองานวิจัยในหัวข้อนั้น ทุกขั้นตอนถูกบันทึกในบัญชีที่มา",
    questionLabel: "คำถาม",
    questionPlaceholder: "ฤดูฝนของขอนแก่นอยู่ช่วงใด",
    examples: "คำถามตัวอย่าง",
    chipRain: "ฤดูฝนที่ขอนแก่น",
    chipCompare: "ขอนแก่นเทียบกับเวียงจันทน์",
    chipResearch: "งานวิจัยเรื่องการปรับตัวต่อภัยแล้ง",
    chipPopulation: "ประชากรของขอนแก่น",
    chipYield: "ผลผลิตธัญพืชที่ขอนแก่น",
    chipThai: "ถามเป็นภาษาไทย",
    debate: "เปิดการโต้แย้ง",
    thaiOption: "ภาษาไทย (th-TH)",
    submit: "เริ่มการสอบถาม",
    orPress: "หรือกด",
    resultTitle: "ผลลัพธ์",
    claims: "ข้ออ้าง",
    footerBefore: "เรียก",
    footerAfter: "ผ่าน API ของ Helios",
    submitting: "กำลังส่ง…",
    queued: "อยู่ในคิว · {run} · {seconds} วินาที",
    running: "กำลังทำงาน · {run} · {seconds} วินาที",
    finished: "เสร็จแล้ว {run}{when}",
    finishedNoPlace: "เสร็จแล้ว {run}{when} {why}",
    atTime: " เวลา {time}",
    failed: "การสอบถามล้มเหลว: {error}",
    readFailed: "อ่านการรัน {run} ไม่ได้: {error}",
    submitFailed: "ส่งคำถามไม่ได้: {error}",
    unreachable: "ติดต่อ API ของ Helios ไม่ได้ ตรวจว่าเซิร์ฟเวอร์ยังทำงานอยู่ (make web)",
    outcome: "ผลลัพธ์",
    researchQuestions: "คำถามวิจัย",
    ofAnswered: "ตอบแล้ว {answered} จาก {total}",
    openNotes: " ({notes})",
    run: "รหัสการรัน",
    places: "พื้นที่",
    noneResolved: "ไม่พบพื้นที่",
    claimsMeta: "ข้ออ้าง",
    noneChecked: "ยังไม่ตรวจ",
    debateMeta: "การโต้แย้ง",
    off: "ปิด",
    noClaimsDebated: "ไม่มีข้ออ้างที่ถูกโต้แย้ง",
    refined: " · ปรับถ้อยคำ {n} รายการ",
    provenance: "ที่มา",
    verified: "ตรวจสอบแล้ว · {n} เหตุการณ์",
    notVerified: "ตรวจสอบไม่ผ่าน (chain {chain}, world {world})",
    chainOk: "สมบูรณ์",
    chainBroken: "ขาด",
    cost: "การเรียกเครื่องมือ · ค่าใช้จ่าย",
    toolCost: "{calls} ครั้ง · ${spent} จาก ${budget}",
    notCovered: "ยังไม่ครอบคลุม",
    why: "สาเหตุ",
    errors: "ข้อผิดพลาด",
    answered: "ตอบแล้ว",
    partly: "ตอบบางส่วน",
    notAnswered: "ยังไม่ได้คำตอบ",
    noPlace: "Helios ไม่รู้จักพื้นที่ในคำถาม ระบุพื้นที่ที่รู้จัก",
    noPlaceSuch: "Helios ไม่รู้จักพื้นที่ในคำถาม ระบุพื้นที่ที่รู้จัก เช่น {places}.",
    noPlaceEnd: ".",
    serverDown: "เซิร์ฟเวอร์ {name} ใช้ไม่ได้",
    claimsCount: "ข้ออ้าง ({n})",
    noBriefMd: "_ไม่มีบทสรุป_",
    english: "English",
    thaiTab: "ภาษาไทย (th-TH)",
    copy: "คัดลอก",
    copied: "คัดลอกแล้ว",
    copyFailed: "คัดลอกไม่สำเร็จ",
    copyRun: "คัดลอกรหัสการรัน",
    copyAudit: "คัดลอกคำสั่งตรวจสอบ",
    audit: "ตรวจสอบย้อนหลัง",
    coverageAll: "โหมดออฟไลน์: มีข้อมูลภูมิอากาศที่บันทึกไว้ครบทุกพื้นที่ที่รู้จัก คือ {names}",
    coverageSome: "โหมดออฟไลน์: ข้อมูลภูมิอากาศที่บันทึกไว้มีเฉพาะ {names}",
    coverageOthersOne: " อีก 1 พื้นที่ที่รู้จัก Helios หาพื้นที่เจอ แต่ตอบคำถามภูมิอากาศไม่ได้",
    coverageOthersMany: " อีก {n} พื้นที่ที่รู้จัก Helios หาพื้นที่เจอ แต่ตอบคำถามภูมิอากาศไม่ได้",
    coverageNone: "โหมดออฟไลน์: ไม่พบข้อมูลภูมิอากาศที่บันทึกไว้",
    coverageKnown: "พื้นที่ที่รู้จัก: {names}",
    otherPlaces: "พื้นที่อื่นที่รู้จัก: {names}",
    listTwo: "{a} และ {b}",
    listMany: "{rest} และ {last}",
    mode_off: "ปิด",
    mode_material: "ข้อที่สำคัญ",
    mode_all: "ทั้งหมด",
    word_verified: "ตรวจแล้ว",
    word_partial: "บางส่วน",
    word_unsupported: "ไม่มีหลักฐานรองรับ",
    word_unverifiable: "ตรวจไม่ได้",
    word_unchecked: "ยังไม่ตรวจ",
    word_accepted: "ยอมรับ",
    word_contested: "ยังมีข้อโต้แย้ง",
    word_needs_review: "ต้องทบทวน",
    word_not_debated: "ไม่ได้โต้แย้ง",
    word_refined: "ปรับถ้อยคำ",
    word_answered: "ตอบแล้ว",
    word_failed: "ล้มเหลว",
    word_completed: "เสร็จสิ้น",
    word_no_places: "ไม่พบพื้นที่",
  },
};

function t(key) {
  const pack = STRINGS[pageLang] || STRINGS.en;
  if (Object.prototype.hasOwnProperty.call(pack, key)) return pack[key];
  return STRINGS.en[key] ?? key;
}

function fill(template, vars) {
  return String(template).replace(/\{(\w+)\}/g, (_, key) => (vars[key] == null ? "" : String(vars[key])));
}

function word(key) {
  const label = t(`word_${key}`);
  return label === `word_${key}` ? String(key).replace(/_/g, " ") : label;
}

function modeLabel(mode) {
  const label = t(`mode_${mode}`);
  return label === `mode_${mode}` ? mode : label;
}

function hasThai(text) {
  return THAI_SCRIPT.test(text || "");
}

function gapLabel(topic) {
  const labels = GAP_LABELS[pageLang] || GAP_LABELS.en;
  if (labels[topic]) return labels[topic];
  if (topic.startsWith("server:")) return fill(t("serverDown"), { name: topic.slice(7) });
  const words = topic.replace(/^tool:/, "").replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function listNames(names) {
  if (names.length < 2) return names.join("");
  if (names.length === 2) return fill(t("listTwo"), { a: names[0], b: names[1] });
  return fill(t("listMany"), { rest: names.slice(0, -1).join(", "), last: names[names.length - 1] });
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

function applyLabels() {
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    el.textContent = t(el.getAttribute("data-i18n"));
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    el.setAttribute("placeholder", t(el.getAttribute("data-i18n-placeholder")));
  });
  document.querySelectorAll("[data-i18n-aria]").forEach((el) => {
    el.setAttribute("aria-label", t(el.getAttribute("data-i18n-aria")));
  });
  $("health").title = t("healthTitle");
}

function paintStatus() {
  statusEl.textContent = statusRender();
  statusEl.classList.toggle("error", statusIsError);
}

function setStatus(render, isError = false) {
  statusRender = typeof render === "function" ? render : () => render;
  statusIsError = isError;
  paintStatus();
}

function setPageLang(lang) {
  pageLang = lang === "th" ? "th" : "en";
  document.documentElement.lang = pageLang === "th" ? "th" : "en";
  document.title = t("title");
  applyLabels();
  $("lang-en").setAttribute("aria-pressed", String(pageLang === "en"));
  $("lang-th").setAttribute("aria-pressed", String(pageLang === "th"));
  if (health) showCoverage(health);
  paintHealth();
  paintStatus();
  if (lastJob && !$("result").hidden) renderResult(lastJob, { scroll: false });
}

function tickThaiIfWritten(text) {
  if (!hasThai(text)) return;
  $("thai").checked = true;
  if (pageLang !== "th") setPageLang("th");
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
    .map(([k, n]) => `${n} ${word(k)}`)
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
  return div;
}

function code(text) {
  const el = document.createElement("code");
  el.textContent = text;
  return el;
}

function copyWithFallback(text) {
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.left = "-999px";
  document.body.append(area);
  area.select();
  const ok = document.execCommand("copy");
  area.remove();
  if (!ok) throw new Error("copy failed");
}

async function copyText(text, button) {
  try {
    if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
    else copyWithFallback(text);
  } catch {
    try {
      copyWithFallback(text);
    } catch {
      button.textContent = t("copyFailed");
      return;
    }
  }
  button.textContent = t("copied");
  setTimeout(() => { button.textContent = t("copy"); }, 1500);
}

function copyButton(text, labelKey) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "copy";
  button.textContent = t("copy");
  button.setAttribute("aria-label", t(labelKey));
  button.addEventListener("click", () => { copyText(text, button); });
  return button;
}

function auditCommands(job) {
  const given = job.result && job.result.audit;
  if (Array.isArray(given) && given.length) return given;
  const prov = (job.result && job.result.provenance) || {};
  const commands = [`python -m helios_prov verify ${job.run_id}`];
  if (prov.world && prov.branch) commands.push(`python -m helios_world verify ${prov.world} --ref ${prov.branch}`);
  if (prov.world && prov.head_commit) {
    const hex12 = String(prov.head_commit).split(":").pop().slice(0, 12);
    commands.push(`python -m helios_world show ${prov.world} --ref ${hex12}`);
  }
  return commands;
}

function showBrief(text) {
  $("brief").innerHTML = renderMarkdown(text || t("noBriefMd"));
}

function clearResult() {
  lastJob = null;
  $("result").hidden = true;
  $("meta").replaceChildren();
  $("brief").replaceChildren();
  $("claims").replaceChildren();
}

function renderResult(job, options = {}) {
  const scroll = options.scroll !== false;
  const r = job.result;
  lastJob = job;
  const meta = $("meta");
  meta.replaceChildren();
  $("result").hidden = false;

  // Green only when the run finished, its records verify and every research question was answered.
  const q = r.questions || { total: 0, answered: 0, items: [] };
  let outcome = [word(r.outcome), "bad"];
  if (r.outcome === "completed" && r.ok) {
    if (r.complete) outcome = [t("answered"), "ok"];
    else if (q.answered > 0) outcome = [t("partly"), "warn"];
    else outcome = [t("notAnswered"), "bad"];
  }
  addMeta(meta, t("outcome"), pill(outcome[0], outcome[1]));
  if (q.total) {
    const open = q.items.filter((i) => i.status !== "answered").map((i) => `${i.id} ${word(i.status)}`);
    const summary = fill(t("ofAnswered"), q) + (open.length ? fill(t("openNotes"), { notes: open.join(", ") }) : "");
    addMeta(meta, t("researchQuestions"), summary);
  }
  const run = document.createElement("span");
  run.className = "with-copy";
  run.append(code(job.run_id), copyButton(job.run_id, "copyRun"));
  addMeta(meta, t("run"), run);
  addMeta(meta, t("places"), r.places.length
    ? r.places.map((p) => (p.local_name ? `${p.name} (${p.local_name})` : p.name) + `, ${p.country}`).join("; ")
    : t("noneResolved") + (r.unresolved.length ? ` (${r.unresolved.join(", ")})` : ""));
  const checked = counts(r.claims.verification) || t("noneChecked");
  addMeta(meta, t("claimsMeta"), r.claims.total ? `${r.claims.total} · ${checked}` : String(r.claims.total));
  const verdicts = { ...r.debate.verdicts };
  delete verdicts.refined;
  const refined = r.debate.verdicts.refined ? fill(t("refined"), { n: r.debate.verdicts.refined }) : "";
  addMeta(meta, t("debateMeta"), r.debate.mode === "off"
    ? t("off")
    : `${modeLabel(r.debate.mode)} · ${counts(verdicts) || t("noClaimsDebated")}${refined}`);
  const prov = r.provenance;
  addMeta(meta, t("provenance"), pill(prov.verified
    ? fill(t("verified"), { n: prov.events })
    : fill(t("notVerified"), {
      chain: prov.chain_ok ? t("chainOk") : t("chainBroken"),
      world: prov.world_ok ? t("chainOk") : t("chainBroken"),
    }),
  prov.verified ? "ok" : "bad"));
  addMeta(meta, t("cost"), fill(t("toolCost"), {
    calls: r.cost.tool_calls, spent: r.cost.total_usd, budget: r.cost.budget_usd,
  }));
  if (r.gaps.length) {
    const labels = [...new Set(r.gaps.map((g) => gapLabel(g.topic)))];
    const dd = document.createElement("span");
    dd.textContent = labels.join(", ");
    dd.title = r.gaps.map((g) => `${gapLabel(g.topic)}: ${g.detail}`).join("\n");
    addMeta(meta, t("notCovered"), dd);
  }
  const commands = auditCommands(job);
  if (commands.length) {
    const stack = document.createElement("div");
    stack.className = "commands";
    for (const command of commands) {
      const row = document.createElement("div");
      row.className = "command";
      row.append(code(command), copyButton(command, "copyAudit"));
      stack.append(row);
    }
    addMeta(meta, t("audit"), stack).classList.add("audit");
  }
  if (r.outcome === "no_places") addMeta(meta, t("why"), noPlaceText());
  else if (r.errors.length) addMeta(meta, t("errors"), r.errors.join("; "));

  const tabs = $("tabs");
  tabs.replaceChildren();
  const views = [{ label: t("english"), text: r.brief }];
  if (r.localized_brief) {
    const name = r.localized_brief.locale === "th-TH" ? t("thaiTab") : r.localized_brief.locale;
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
  $("claims-box").querySelector("summary").textContent = fill(t("claimsCount"), { n: r.claims.items.length });
  for (const c of r.claims.items) {
    const li = document.createElement("li");
    const text = document.createElement("div");
    text.innerHTML = prose(c.statement);
    const tags = document.createElement("div");
    tags.className = "tags";
    tags.append(code(c.id));
    if (c.rq_id) tags.append(pill(c.rq_id));
    if (c.verification) tags.append(pill(word(c.verification), c.verification === "verified" ? "ok" : "warn"));
    if (c.debate) tags.append(pill(word(c.debate), c.debate === "accepted" ? "ok" : "warn"));
    li.append(text, tags);
    list.append(li);
  }
  if (scroll) {
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    $("result").scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
  }
}

function noPlaceText() {
  const places = health && health.places && health.places.length ? health.places : null;
  if (!places) return t("noPlace") + t("noPlaceEnd");
  return fill(t("noPlaceSuch"), { places: listNames(places) });
}

// fetch() rejects with a TypeError when the server cannot be reached at all.
function reachText(err) {
  return err instanceof TypeError ? t("unreachable") : err.message;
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
  if ($("thai").checked || hasThai(job.question)) setPageLang("th");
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
    setStatus(() => fill(t("readFailed"), { run: runId, error: reachText(err) }), true);
    submitBtn.disabled = false;
    return;
  }
  if (fromLink) fillForm(job);
  const seconds = Math.round((Date.now() - startedAt) / 1000);
  if (job.status === "queued" || job.status === "running") {
    const key = job.status === "queued" ? "queued" : "running";
    setStatus(() => fill(t(key), { run: runId, seconds }));
    pollTimer = setTimeout(() => poll(runId, startedAt), 800);
    return;
  }
  submitBtn.disabled = false;
  if (job.status === "failed") {
    setStatus(() => fill(t("failed"), { error: job.error || "unknown error" }), true);
    return;
  }
  const when = () => (job.finished_at ? fill(t("atTime"), { time: new Date(job.finished_at).toLocaleTimeString() }) : "");
  if (job.result.outcome === "no_places") {
    setStatus(() => fill(t("finishedNoPlace"), { run: runId, when: when(), why: noPlaceText() }), true);
  } else {
    setStatus(() => fill(t("finished"), { run: runId, when: when() }));
  }
  renderResult(job);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = $("question").value.trim();
  const payload = { question, debate: $("debate").checked, locale: $("thai").checked ? "th-TH" : null };
  submitBtn.disabled = true;
  clearResult();
  setStatus(() => t("submitting"));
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
    setStatus(() => fill(t("submitFailed"), { error: reachText(err) }), true);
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

$("question").addEventListener("input", () => tickThaiIfWritten($("question").value));

$("thai").addEventListener("change", () => {
  if ($("thai").checked) setPageLang("th");
  else if (!hasThai($("question").value)) setPageLang("en");
});

$("lang-en").addEventListener("click", () => setPageLang("en"));
$("lang-th").addEventListener("click", () => setPageLang("th"));

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    $("question").value = chip.dataset.q;
    $("question").focus();
    tickThaiIfWritten(chip.dataset.q);
  });
});

// Names the places the data covers, so the hint matches the server's mode.
function showCoverage(h) {
  const el = $("coverage");
  const climate = h.offline_climate_places;
  if (Array.isArray(climate)) {
    const known = h.places || [];
    const others = known.filter((p) => !climate.includes(p));
    const n = others.length;
    if (!climate.length) el.textContent = t("coverageNone");
    else if (known.length && n === 0) el.textContent = fill(t("coverageAll"), { names: listNames(climate) });
    else {
      const extra = n === 1 ? t("coverageOthersOne") : (n ? fill(t("coverageOthersMany"), { n }) : "");
      el.textContent = fill(t("coverageSome"), { names: listNames(climate) }) + extra;
    }
    el.title = n ? fill(t("otherPlaces"), { names: listNames(others) }) : "";
  } else if (h.places && h.places.length) {
    el.textContent = fill(t("coverageKnown"), { names: listNames(h.places) });
    el.title = "";
  } else {
    el.textContent = "";
    el.title = "";
  }
}

// Checked at load and then every 15 s, so the badge turns red when the server stops.
function paintHealth() {
  const el = $("health");
  if (healthOk === null) {
    el.textContent = t("healthChecking");
    return;
  }
  if (!healthOk) {
    el.textContent = t("healthDown");
    el.className = "pill bad";
    return;
  }
  const offline = health.offline_fixtures.climate && health.offline_fixtures.scholarly && health.offline_fixtures.stats;
  el.textContent = fill(t("healthOk"), { status: health.status, mode: offline ? t("modeOffline") : t("modeLive") });
  el.className = "pill ok";
}

async function checkHealth() {
  const el = $("health");
  try {
    const res = await fetch("health", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    health = await res.json();
    healthOk = true;
    showCoverage(health);
  } catch {
    healthOk = false;
    el.className = "pill bad";
  }
  paintHealth();
}

setPageLang("en");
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
