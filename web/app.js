/* global OCCURRENCE_CONFIG */

const CONFIG = window.OCCURRENCE_CONFIG || {};
const API_BASE = String(CONFIG.apiBase || "").replace(/\/+$/, "");
const GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta";
const SETTINGS_KEY = "occurrence.settings.v1";

const COMMON_MODELS = [
  { id: "gemini-2.5-flash", label: "Gemini 2.5 Flash · cepat & seimbang" },
  { id: "gemini-2.5-flash-lite", label: "Gemini 2.5 Flash Lite · paling hemat" },
  { id: "gemini-2.5-pro", label: "Gemini 2.5 Pro · paling teliti" },
  { id: "gemini-2.0-flash", label: "Gemini 2.0 Flash · generasi sebelumnya" },
];
const DEFAULT_MODEL = COMMON_MODELS[0].id;

const $ = (id) => document.getElementById(id);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

const state = {
  spec: null,
  health: null,
  serverMode: false,
  samples: [],
  source: { kind: "sample", id: null, name: "paper.md", text: "", expected: null, adapter: "auto", variant: null },
  rows: [],
  result: null,
  page: 0,
  expected: null,
  llm: { running: false, cancel: false, controller: null, cache: new Map(), log: [] },
};

/* --------------------------------------------------------------- utilities */

function splitFlags(value) {
  return String(value || "")
    .split(";")
    .map((item) => item.trim())
    .filter(Boolean);
}

function formatNumber(value) {
  return Number(value || 0).toLocaleString("id-ID");
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function safeFilename(value, maxLength = 60) {
  const stem = String(value || "occurrences")
    .replace(/[^A-Za-z0-9._-]+/g, "_")
    .replace(/^[._-]+|[._-]+$/g, "");
  return (stem || "occurrences").slice(0, maxLength);
}

function csvCell(value) {
  const text = String(value ?? "");
  return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

function download(filename, content, type) {
  const blob = content instanceof Blob ? content : new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

function showError(message) {
  const banner = $("errorBanner");
  banner.className = "banner banner-error";
  banner.textContent = message;
  banner.hidden = false;
  banner.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function showInfo(message) {
  const banner = $("errorBanner");
  banner.className = "banner banner-info";
  banner.textContent = message;
  banner.hidden = false;
}

function clearBanner() {
  $("errorBanner").hidden = true;
}

function setProgress(fraction, text) {
  const box = $("progress");
  if (fraction === null) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  $("progressFill").style.width = `${Math.max(2, Math.min(100, Math.round(fraction * 100)))}%`;
  $("progressText").textContent = text || "";
}

/* ------------------------------------------------------------------- setup */

async function init() {
  bindEvents();
  try {
    await Promise.all([loadSpec(), loadSamples()]);
  } catch (error) {
    showError(`Gagal memuat aset aplikasi: ${error.message}. Jalankan lewat server (bukan file://).`);
    return;
  }
  await checkServer();
  setupAdapterOptions();
  restoreSettings();
  if (state.samples.length) {
    $("sampleSelect").value = state.samples[0].id;
    await selectSample(state.samples[0].id);
  }
  updateLlmUi();
}

async function loadSpec() {
  const response = await fetch(new URL("spec.json", document.baseURI));
  if (!response.ok) throw new Error(`spec.json HTTP ${response.status}`);
  state.spec = await response.json();
  fillModelOptions([], state.spec.defaultModel || DEFAULT_MODEL);
}

async function loadSamples() {
  const response = await fetch(new URL("samples/index.json", document.baseURI));
  if (!response.ok) throw new Error(`samples/index.json HTTP ${response.status}`);
  state.samples = await response.json();
  const select = $("sampleSelect");
  select.replaceChildren();
  for (const sample of state.samples) {
    const option = document.createElement("option");
    option.value = sample.id;
    option.textContent = sample.expected
      ? `${sample.title} — ${sample.expected} baris`
      : sample.title;
    select.appendChild(option);
  }
}

async function checkServer() {
  const badge = $("serverBadge");
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 6000);
    const response = await fetch(`${API_BASE}/api/health`, { signal: controller.signal });
    clearTimeout(timer);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.health = await response.json();
    state.serverMode = true;
    badge.className = "badge badge-ok";
    badge.textContent = "Parser Python aktif";
    badge.title = `API v${state.health.version} · Python ${state.health.python}`;
  } catch {
    state.serverMode = false;
    badge.className = "badge badge-warn";
    badge.textContent = "Mode statis";
    badge.title = "API tidak tersedia; parsing hanya lewat Gemini di browser.";
    showInfo(
      "Mode statis: parser Python tidak tersedia di hosting ini. Aktifkan mode AI " +
        "(Gemini) untuk memparsing. Untuk parser deterministik, deploy ke Vercel atau " +
        "isi apiBase di web/config.js."
    );
  }
}

function setupAdapterOptions() {
  const select = $("adapterSelect");
  select.replaceChildren();
  const auto = document.createElement("option");
  auto.value = "auto";
  auto.textContent = "Auto-detect (disarankan)";
  select.appendChild(auto);

  const adapters = state.health?.adapters || [];
  if (adapters.length) {
    for (const adapter of adapters) {
      const option = document.createElement("option");
      option.value = adapter.id;
      option.textContent = adapter.name;
      select.appendChild(option);
    }
  } else {
    for (const [id, label] of [
      ["hulcr", "Taxonomic treatments (Hulcr)"],
      ["pfeiffer", "Appendix checklist (Pfeiffer)"],
      ["proszynski", "Species descriptions (Prószyński)"],
      ["manual", "Manual review"],
    ]) {
      const option = document.createElement("option");
      option.value = id;
      option.textContent = label;
      select.appendChild(option);
    }
  }
  updateVariantOptions();
}

function currentAdapter() {
  const id = $("adapterSelect").value;
  return (state.health?.adapters || []).find((adapter) => adapter.id === id) || null;
}

function updateVariantOptions() {
  const adapter = currentAdapter();
  const field = $("variantField");
  const select = $("variantSelect");
  select.replaceChildren();
  if (!adapter || !adapter.variants || !adapter.variants.length) {
    field.hidden = true;
    return;
  }
  for (const variant of adapter.variants) {
    const option = document.createElement("option");
    option.value = variant.id;
    option.textContent = variant.label;
    option.title = variant.description || "";
    select.appendChild(option);
  }
  field.hidden = false;
}

/* ---------------------------------------------------------------- settings */

function saveSettings() {
  const remember = $("rememberKey").checked;
  const settings = {
    adapter: $("adapterSelect").value,
    variant: $("variantSelect").value,
    clean: $("cleanToggle").checked,
    llmMode: $("llmMode").value,
    model: $("modelSelect").value,
    remember,
    apiKey: remember ? $("apiKey").value.trim() : "",
  };
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
  } catch {
    /* private mode: settings are simply not persisted */
  }
}

function restoreSettings() {
  let settings = null;
  try {
    settings = JSON.parse(localStorage.getItem(SETTINGS_KEY) || "null");
  } catch {
    settings = null;
  }
  if (!settings) return;

  if (settings.adapter && Array.from($("adapterSelect").options).some((option) => option.value === settings.adapter)) {
    $("adapterSelect").value = settings.adapter;
  }
  updateVariantOptions();
  if (settings.variant && Array.from($("variantSelect").options).some((option) => option.value === settings.variant)) {
    $("variantSelect").value = settings.variant;
  }
  if (typeof settings.clean === "boolean") $("cleanToggle").checked = settings.clean;
  if (settings.llmMode) $("llmMode").value = settings.llmMode;
  if (settings.model) {
    const select = $("modelSelect");
    if (!Array.from(select.options).some((option) => option.value === settings.model)) {
      const option = document.createElement("option");
      option.value = settings.model;
      option.textContent = settings.model;
      select.appendChild(option);
    }
    select.value = settings.model;
  }
  $("rememberKey").checked = Boolean(settings.remember);
  if (settings.remember && settings.apiKey) $("apiKey").value = settings.apiKey;
}

/* ------------------------------------------------------------------ source */

function setSourceKind(kind) {
  for (const button of $$("[data-source]")) {
    button.setAttribute("aria-selected", String(button.dataset.source === kind));
  }
  $("panel-sample").hidden = kind !== "sample";
  $("panel-file").hidden = kind !== "file";
  $("panel-text").hidden = kind !== "text";
  state.source.kind = kind;
  // A pasted/uploaded paper is not one of the bundled baselines.
  if (kind !== "sample") state.expected = null;
}

function sourceName() {
  if (state.source.kind === "text") return "tempel.md";
  return state.source.name || "paper.md";
}

async function selectSample(id) {
  const sample = state.samples.find((item) => item.id === id);
  if (!sample) return;
  state.source = {
    kind: "sample",
    id: sample.id,
    name: sample.file,
    text: "",
    expected: sample.expected ?? null,
    adapter: sample.adapter,
    variant: sample.variant,
  };
  state.expected = sample.expected ?? null;
  const bits = [sample.subtitle];
  if (sample.expected) bits.push(`diharapkan ${sample.expected} baris`);
  bits.push(`${sample.kb} KB`);
  $("sampleInfo").textContent = bits.filter(Boolean).join(" · ");
}

async function fetchSampleText() {
  if (state.source.text) return state.source.text;
  const response = await fetch(new URL(`samples/${state.source.name}`, document.baseURI));
  if (!response.ok) throw new Error(`Gagal memuat contoh: HTTP ${response.status}`);
  state.source.text = await response.text();
  return state.source.text;
}

async function handleFiles(files) {
  const file = files && files[0];
  if (!file) return;
  clearBanner();
  const name = file.name;
  const lower = name.toLowerCase();

  try {
    let text = "";
    if (lower.endsWith(".pdf")) {
      setProgress(0, "Mengekstrak PDF di browser…");
      text = await extractPdfText(file);
    } else if (/\.(md|markdown|txt)$/.test(lower)) {
      text = await file.text();
    } else {
      throw new Error("Format tidak didukung. Gunakan PDF, .md, atau .txt.");
    }
    state.source = {
      kind: "file",
      id: null,
      name,
      text,
      expected: null,
      adapter: "auto",
      variant: null,
    };
    state.expected = null;
    $("fileMeta").textContent = `${name} · ${formatNumber(text.length)} karakter`;
    setProgress(null);
  } catch (error) {
    setProgress(null);
    $("fileMeta").textContent = "";
    showError(error.message);
  }
}

async function extractPdfText(file) {
  const pdfjs = await import("https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.min.mjs");
  pdfjs.GlobalWorkerOptions.workerSrc =
    "https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build/pdf.worker.min.mjs";

  const data = new Uint8Array(await file.arrayBuffer());
  const document_ = await pdfjs.getDocument({ data }).promise;
  const pages = [];

  for (let index = 1; index <= document_.numPages; index += 1) {
    setProgress((index - 1) / document_.numPages, `Mengekstrak halaman ${index} dari ${document_.numPages}…`);
    const page = await document_.getPage(index);
    const content = await page.getTextContent();
    pages.push(itemsToText(content.items));
    page.cleanup();
  }
  setProgress(1, `PDF selesai: ${document_.numPages} halaman.`);
  return pages.join("\n\n");
}

function itemsToText(items) {
  const lines = [];
  for (const item of items) {
    const text = String(item.str || "");
    if (!text.trim()) continue;
    const x = Number(item.transform?.[4] ?? 0);
    const y = Number(item.transform?.[5] ?? 0);
    const height = Math.abs(Number(item.height ?? item.transform?.[3] ?? 10)) || 10;
    let line = lines.find((candidate) => Math.abs(candidate.y - y) <= 2.6);
    if (!line) {
      line = { y, height, parts: [] };
      lines.push(line);
    }
    line.parts.push({ x, text, height });
  }

  lines.sort((a, b) => b.y - a.y);
  const output = [];
  let previousY = null;
  let previousHeight = 10;

  for (const line of lines) {
    line.parts.sort((a, b) => a.x - b.x);
    let text = "";
    let previousEnd = null;
    for (const part of line.parts) {
      if (previousEnd !== null && part.x - previousEnd > part.height * 1.1 && !text.endsWith(" ")) {
        text += " ";
      }
      text += part.text;
      previousEnd = part.x + part.text.length * part.height * 0.48;
    }
    text = text.replace(/\s+/g, " ").trim();
    if (!text) continue;

    if (previousY !== null && previousY - line.y > Math.max(previousHeight, line.height) * 1.75) {
      output.push("");
    }
    output.push(text);
    previousY = line.y;
    previousHeight = line.height;
  }

  // Join words hyphenated across a line break, then restore paragraph breaks.
  let joined = output.join("\n");
  joined = joined.replace(/([a-z])-\n([a-z])/g, "$1$2");
  return joined;
}

async function getSourceText() {
  if (state.source.kind === "sample") return fetchSampleText();
  if (state.source.kind === "file") return state.source.text;
  return $("sourceText").value;
}

/* ------------------------------------------------------------------ gemini */

function geminiErrorMessage(payload, status) {
  const message = payload?.error?.message || `HTTP ${status}`;
  if (status === 400 || status === 403) {
    return `${message}. Periksa API key dan pastikan Gemini API aktif.`;
  }
  if (status === 429) {
    return `${message}. Kuota gratis habis atau terlalu banyak permintaan; tunggu sebentar.`;
  }
  if (status === 404) {
    return `${message}. Model tidak tersedia untuk key ini.`;
  }
  return message;
}

function responseSchema() {
  const properties = {};
  for (const column of state.spec.columns) properties[column] = { type: "STRING" };
  return {
    type: "ARRAY",
    items: { type: "OBJECT", properties, propertyOrdering: state.spec.columns },
  };
}

async function geminiGenerate({ key, model, prompt, signal }) {
  const url = `${GEMINI_BASE}/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(key)}`;
  const body = {
    systemInstruction: { parts: [{ text: state.spec.systemPrompt }] },
    contents: [{ role: "user", parts: [{ text: prompt }] }],
    generationConfig: {
      temperature: 0,
      responseMimeType: "application/json",
      responseSchema: responseSchema(),
      maxOutputTokens: 8192,
    },
  };

  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw new Error(geminiErrorMessage(payload, response.status));

  const blocked = payload?.promptFeedback?.blockReason;
  if (blocked) throw new Error(`Gemini memblokir permintaan (${blocked}).`);

  const candidate = payload?.candidates?.[0];
  const parts = candidate?.content?.parts || [];
  const text = parts.map((part) => part.text || "").join("");
  if (text) return text;

  const reason = candidate?.finishReason;
  if (reason === "MAX_TOKENS") {
    throw new Error("Jawaban Gemini terpotong (MAX_TOKENS). Perkecil chunk.");
  }
  if (reason && reason !== "STOP") {
    throw new Error(`Gemini berhenti tanpa jawaban (${reason}).`);
  }
  throw new Error("Respons Gemini tidak memuat teks.");
}

async function geminiWithRetry(args, attempts = 3) {
  let lastError = null;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    try {
      return await geminiGenerate(args);
    } catch (error) {
      if (error.name === "AbortError") throw error;
      lastError = error;
      const retriable = /429|500|503|overloaded|timeout|fetch|network/i.test(error.message);
      if (!retriable || attempt === attempts - 1) throw error;
      await sleep(1500 * 2 ** attempt);
    }
  }
  throw lastError || new Error("Permintaan Gemini gagal.");
}

async function listModels() {
  const key = $("apiKey").value.trim();
  if (!key) throw new Error("Isi API key Gemini terlebih dahulu.");
  const response = await fetch(`${GEMINI_BASE}/models?key=${encodeURIComponent(key)}&pageSize=200`);
  const payload = await response.json().catch(() => null);
  if (!response.ok) throw new Error(geminiErrorMessage(payload, response.status));
  const models = (payload?.models || [])
    .filter((model) => (model.supportedGenerationMethods || []).includes("generateContent"))
    .map((model) => String(model.name || "").replace(/^models\//, ""))
    .filter(Boolean);
  return models;
}

function fillModelOptions(models = [], selected = null) {
  const select = $("modelSelect");
  const current = selected || select.value || state.spec?.defaultModel || DEFAULT_MODEL;
  const extra = Array.from(new Set(models.filter(Boolean))).filter(
    (id) => !COMMON_MODELS.some((model) => model.id === id)
  );

  select.replaceChildren();

  for (const model of COMMON_MODELS) {
    const option = document.createElement("option");
    option.value = model.id;
    option.textContent = model.label;
    select.appendChild(option);
  }

  if (extra.length) {
    const group = document.createElement("optgroup");
    group.label = "Dari akun Google Anda";
    for (const id of extra) {
      const option = document.createElement("option");
      option.value = id;
      option.textContent = id;
      group.appendChild(option);
    }
    select.appendChild(group);
  }

  if (current && !Array.from(select.options).some((option) => option.value === current)) {
    const option = document.createElement("option");
    option.value = current;
    option.textContent = current;
    select.appendChild(option);
  }
  if (current) select.value = current;
  return select.value;
}

function parseJsonArray(text) {
  if (typeof text !== "string") return null;
  const raw = text.trim().replace(/^```(?:json)?\s*|\s*```$/gi, "").trim();
  const candidates = [raw];

  const arrayStart = raw.indexOf("[");
  const arrayEnd = raw.lastIndexOf("]");
  if (arrayStart !== -1 && arrayEnd > arrayStart) {
    candidates.push(raw.slice(arrayStart, arrayEnd + 1));
  }
  const objectStart = raw.indexOf("{");
  const objectEnd = raw.lastIndexOf("}");
  if (objectStart !== -1 && objectEnd > objectStart) {
    candidates.push(`[${raw.slice(objectStart, objectEnd + 1)}]`);
  }

  for (const candidate of candidates) {
    try {
      const payload = JSON.parse(candidate);
      if (Array.isArray(payload)) return payload.filter((item) => item && typeof item === "object");
      if (payload && typeof payload === "object") {
        for (const key of ["records", "occurrences", "data", "results"]) {
          if (Array.isArray(payload[key])) {
            return payload[key].filter((item) => item && typeof item === "object");
          }
        }
        return [payload];
      }
    } catch {
      /* try the next candidate */
    }
  }
  return null;
}

/* ------------------------------------------------------------------ chunker */

function chunkLocal(text, maxChars) {
  const limit = Math.max(2000, Number(maxChars) || 12000);
  const backmatter = /^\s*(?:references|literature cited|bibliography|acknowledge?ments?|funding|conflict of interest|data availability|author contributions)\b/i;
  const blocks = String(text || "")
    .split(/\n\s*\n/)
    .map((block) => block.trim())
    .filter(Boolean);

  const chunks = [];
  let buffer = [];
  let size = 0;
  const flush = () => {
    if (buffer.length) {
      chunks.push(buffer.join("\n\n").trim());
      buffer = [];
      size = 0;
    }
  };

  for (const block of blocks) {
    for (const piece of splitLarge(block, limit)) {
      if (backmatter.test(piece)) continue;
      if (buffer.length && size + piece.length + 2 > limit) flush();
      buffer.push(piece);
      size += piece.length + 2;
    }
  }
  flush();
  return chunks.filter(Boolean);
}

function splitLarge(block, limit) {
  if (block.length <= limit) return [block];
  const pieces = [];
  let current = [];
  let size = 0;
  for (const line of block.split("\n")) {
    if (size + line.length + 1 > limit && current.length) {
      pieces.push(current.join("\n").trim());
      current = [];
      size = 0;
    }
    current.push(line);
    size += line.length + 1;
  }
  if (current.length) pieces.push(current.join("\n").trim());
  return pieces.filter(Boolean);
}

async function chunkText(text) {
  if (state.serverMode) {
    const data = await apiPost("/api/chunks", { markdown: text });
    return data.chunks || [];
  }
  return chunkLocal(text, state.spec.maxChunkChars);
}

/* --------------------------------------------------------------- local rules */

const MONTH_NAMES = {
  january: 1, february: 2, march: 3, april: 4, may: 5, june: 6,
  july: 7, august: 8, september: 9, october: 10, november: 11, december: 12,
  jan: 1, feb: 2, mar: 3, apr: 4, jun: 6, jul: 7, aug: 8, sep: 9, sept: 9, oct: 10, nov: 11, dec: 12,
};
const ROMAN_MONTHS = {
  i: 1, ii: 2, iii: 3, iv: 4, v: 5, vi: 6,
  vii: 7, viii: 8, ix: 9, x: 10, xi: 11, xii: 12,
};

function isoDate(year, month, day) {
  const date = new Date(Date.UTC(year, month - 1, day));
  if (
    date.getUTCFullYear() !== year ||
    date.getUTCMonth() !== month - 1 ||
    date.getUTCDate() !== day
  ) {
    return null;
  }
  return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

function parseDateText(value) {
  const text = String(value || "").trim();
  if (!text) return null;

  let match = text.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (match) return isoDate(Number(match[1]), Number(match[2]), Number(match[3]));

  match = text.match(/^(\d{1,2})[.\-\s/]+([ivxlcdm]+)\.?[.\-\s/]+(\d{4})$/i);
  if (match) {
    const month = ROMAN_MONTHS[match[2].toLowerCase()];
    if (month) return isoDate(Number(match[3]), month, Number(match[1]));
  }

  match = text.match(/^(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})$/);
  if (match) {
    return isoDate(Number(match[3]), Number(match[2]), Number(match[1]));
  }

  match = text.match(/^(\d{1,2})\s+([A-Za-z]+)\.?,?\s+(\d{4})$/);
  if (match) {
    const month = MONTH_NAMES[match[2].toLowerCase()];
    if (month) return isoDate(Number(match[3]), month, Number(match[1]));
  }

  return null;
}

function toFloat(value) {
  const text = String(value || "").trim().replace(",", ".");
  if (!text) return null;
  const number = Number(text);
  return Number.isFinite(number) ? number : null;
}

function formatDecimal(value) {
  const text = value.toFixed(6).replace(/0+$/, "").replace(/\.$/, "");
  return text === "" || text === "-0" ? "0" : text;
}

function cleanName(value) {
  return String(value || "")
    .replace(/\u00a0/g, " ")
    .replace(/[*_`]/g, "")
    .replace(/\s+/g, " ")
    .replace(/^[ ,;.:]+|[ ,;.:]+$/g, "");
}

function validateLocal(rawRecords) {
  const columns = state.spec.columns;
  const genusStop = new Set((state.spec.genusStoplist || []).map((item) => item.toLowerCase()));
  const speciesStop = new Set((state.spec.speciesStoplist || []).map((item) => item.toLowerCase()));
  const binomial = /^([A-Z][a-z]{2,}\s+(?:sp\.|spp\.|[a-z][a-z-]{2,})(?:\s+(?:subsp\.|var\.|f\.)\s+[a-z][a-z-]+)?)/;
  const isoPattern = /^(\d{4})-(\d{2})-(\d{2})$/;

  const rows = [];
  const issues = [];
  let dropped = 0;

  for (const raw of rawRecords) {
    if (!raw || typeof raw !== "object") {
      dropped += 1;
      continue;
    }
    const record = {};
    for (const column of columns) {
      const value = raw[column];
      record[column] = value === null || value === undefined ? "" : String(value).trim();
    }

    const name = cleanName(record.scientificName);
    const match = name.match(binomial);
    if (!match) {
      dropped += 1;
      continue;
    }
    const binomialName = match[1];
    const parts = binomialName.toLowerCase().split(/\s+/);
    if (genusStop.has(parts[0]) || speciesStop.has(parts[1] || "")) {
      dropped += 1;
      continue;
    }

    record.scientificName = binomialName;
    const remainder = name.slice(match[0].length).replace(/^[ ,;.]+|[ ,;.]+$/g, "");
    if (!record.scientificNameAuthorship && remainder && /^[A-Z]/.test(remainder) && remainder.split(/\s+/).length <= 8) {
      record.scientificNameAuthorship = remainder;
    }
    if (!record.taxonRank) record.taxonRank = "species";
    if (!record.basisOfRecord) record.basisOfRecord = "PreservedSpecimen";

    let latitude = toFloat(record.decimalLatitude);
    let longitude = toFloat(record.decimalLongitude);
    if (latitude !== null && (latitude < -90 || latitude > 90)) latitude = null;
    if (longitude !== null && (longitude < -180 || longitude > 180)) longitude = null;

    if (latitude === null || longitude === null) {
      if (record.decimalLatitude || record.decimalLongitude) {
        issues.push("Koordinat di luar rentang; dikosongkan.");
      }
      record.decimalLatitude = "";
      record.decimalLongitude = "";
    } else {
      record.decimalLatitude = formatDecimal(latitude);
      record.decimalLongitude = formatDecimal(longitude);
      if (!record.verbatimCoordinates) {
        record.verbatimCoordinates = `${record.decimalLatitude}, ${record.decimalLongitude}`;
      }
    }

    const rawDate = record.date;
    let iso = null;
    const isoMatch = rawDate.match(isoPattern);
    if (isoMatch) {
      iso = isoDate(Number(isoMatch[1]), Number(isoMatch[2]), Number(isoMatch[3]));
    } else if (rawDate) {
      iso = parseDateText(rawDate);
      if (!iso) issues.push("Tanggal tidak dikenali; dikosongkan.");
    }
    if (iso) {
      record.date = iso;
      if (!record.verbatimDate) record.verbatimDate = rawDate;
      record.year = iso.slice(0, 4);
    } else {
      record.date = "";
      if (record.year && !/^(18|19|20|21)\d{2}$/.test(record.year)) record.year = "";
    }

    if (record.individualCount) {
      const count = record.individualCount.match(/\d{1,5}/);
      if (count) record.individualCount = count[0];
      else {
        issues.push("individualCount bukan angka; dikosongkan.");
        record.individualCount = "";
      }
    }

    const flags = new Set(splitFlags(record.qc_flags));
    if (!record.decimalLatitude || !record.decimalLongitude) flags.add("missing_coordinates");
    if (!record.date) flags.add("missing_date");
    for (const column of ["locality", "recordedBy", "country", "institutionCode"]) {
      if (!record[column]) flags.add(`missing_${column}`);
    }
    const filled = columns.filter((column) => column !== "qc_flags" && record[column]).length;
    flags.add("llm_fallback");
    flags.add("llm_unverified");
    flags.add(`completeness:${filled}/28`);
    if (filled < 20) flags.add("partial_row");
    record.qc_flags = Array.from(flags).sort().join("; ");

    rows.push(record);
  }

  const seen = new Set();
  const unique = [];
  let duplicates = 0;
  for (const record of rows) {
    const key = [
      record.scientificName.toLowerCase(),
      record.locality.toLowerCase(),
      record.verbatimLocality.toLowerCase(),
      record.date,
      record.recordedBy.toLowerCase(),
      record.typeStatus.toLowerCase(),
      record.individualCount,
    ].join("\u0000");
    if (seen.has(key)) {
      duplicates += 1;
      continue;
    }
    seen.add(key);
    unique.push(record);
  }
  unique.forEach((record, index) => {
    record.occurrenceID = `LLM-${String(index + 1).padStart(4, "0")}`;
  });

  return { rows: unique, dropped, duplicates, issues: Array.from(new Set(issues)) };
}

/* -------------------------------------------------------------------- stats */

function computeStats(rows) {
  const counter = new Map();
  let flagged = 0;
  for (const record of rows) {
    const flags = splitFlags(record.qc_flags);
    if (flags.length) flagged += 1;
    for (const flag of flags) counter.set(flag, (counter.get(flag) || 0) + 1);
  }
  const flags = Array.from(counter.entries())
    .sort((a, b) => b[1] - a[1])
    .map(([flag, count]) => ({ flag, count }));
  return { rows: rows.length, flagged, flags };
}

/* ---------------------------------------------------------------------- run */

async function run() {
  if (state.llm.running) return;
  clearBanner();

  const text = await getSourceText();
  if (!text || !text.trim()) {
    showError("Sumber teks kosong. Pilih paper contoh, unggah file, atau tempel teks.");
    return;
  }

  const llmMode = $("llmMode").value;
  const apiKey = $("apiKey").value.trim();
  const model = $("modelSelect").value || state.spec.defaultModel || DEFAULT_MODEL;
  if (llmMode !== "off" && !apiKey) {
    showError("Isi API key Gemini, atau ubah mode AI menjadi “Mati”.");
    return;
  }
  if (!state.serverMode && llmMode === "off") {
    showError(
      "Parser Python tidak tersedia di hosting statis ini. Pilih mode AI " +
        "(Fallback atau AI saja) dan isi API key Gemini."
    );
    return;
  }

  setBusy(true);
  state.llm.cancel = false;
  state.llm.controller = new AbortController();
  state.llm.log = [];
  const started = performance.now();

  try {
    let base = null;
    if (state.serverMode) {
      setProgress(0.15, "Menjalankan parser Python…");
      base = await apiPost("/api/parse", {
        markdown: text,
        source_name: sourceName(),
        adapter: $("adapterSelect").value,
        variant: $("variantSelect").value || null,
        clean: $("cleanToggle").checked,
      });
      base.elapsed_ms = Math.round(performance.now() - started);
      renderResult(base);
    }

    const needLlm =
      llmMode === "only" || (llmMode === "fallback" && (!base || base.rows.length === 0));

    if (needLlm) {
      const llmResult = await runLlm(text, { mode: llmMode, key: apiKey, model });
      if (llmResult.rows.length) {
        llmResult.detection = base?.detection || [];
        llmResult.elapsed_ms = Math.round(performance.now() - started);
        llmResult.chars = text.length;
        renderResult(llmResult);
      } else if (base) {
        base.warnings = [...base.warnings, ...llmResult.warnings];
        renderResult(base);
      } else {
        renderResult(llmResult);
      }
    }

    if (!state.serverMode && !needLlm) {
      showError("Mode statis membutuhkan opsi AI. Aktifkan mode AI untuk memparsing.");
    }
    setProgress(null);
  } catch (error) {
    setProgress(null);
    if (error.name === "AbortError" || /dibatalkan/i.test(error.message)) {
      showInfo("Parsing dibatalkan.");
    } else {
      showError(error.message);
    }
  } finally {
    state.llm.running = false;
    state.llm.controller = null;
    setBusy(false);
  }
}

async function runLlm(text, { mode, key, model }) {
  state.llm.running = true;
  const chunks = await chunkText(text);
  if (!chunks.length) throw new Error("Tidak ada teks yang bisa dikirim ke Gemini.");

  const rawRecords = [];
  const warnings = [];
  let failed = 0;
  let cached = 0;

  for (let index = 0; index < chunks.length; index += 1) {
    if (state.llm.cancel) throw new Error("Dibatalkan.");
    const chunk = chunks[index];
    const started = performance.now();
    setProgress(
      index / chunks.length,
      `AI ${index + 1}/${chunks.length} · ${formatNumber(chunk.length)} karakter`
    );

    try {
      const cacheKey = await hashKey(`${model}|${state.spec.promptVersion}|${chunk}`);
      let parsed = state.llm.cache.get(cacheKey);
      let fromCache = Boolean(parsed);
      if (fromCache) {
        cached += 1;
      } else {
        const prompt = `Source file: ${sourceName()}\nExtract every occurrence record from the document chunk between the markers. Return only the JSON array.\n\n<<<DOCUMENT\n${chunk}\nDOCUMENT>>>`;
        let answer = await geminiWithRetry({
          key,
          model,
          prompt,
          signal: state.llm.controller.signal,
        });
        parsed = parseJsonArray(answer);
        if (!parsed) {
          const repaired = await geminiWithRetry({
            key,
            model,
            prompt:
              "The following answer should be a JSON array of occurrence objects but is not valid JSON. " +
              "Return the same records as a valid JSON array only. Do not explain.\n\n" +
              answer.slice(0, 16000),
            signal: state.llm.controller.signal,
          });
          parsed = parseJsonArray(repaired);
        }
        if (!parsed) throw new Error("Jawaban bukan JSON yang bisa dibaca.");
        state.llm.cache.set(cacheKey, parsed);
      }

      rawRecords.push(...parsed);
      state.llm.log.push({
        index: index + 1,
        total: chunks.length,
        status: "ok",
        chars: chunk.length,
        records: parsed.length,
        ms: Math.round(performance.now() - started),
        cached: fromCache,
      });
    } catch (error) {
      if (error.name === "AbortError") throw error;
      failed += 1;
      state.llm.log.push({
        index: index + 1,
        total: chunks.length,
        status: "error",
        chars: chunk.length,
        error: error.message,
        ms: Math.round(performance.now() - started),
      });
      warnings.push(`Chunk ${index + 1}/${chunks.length} gagal: ${error.message}`);
    }
  }

  setProgress(0.9, "Memvalidasi baris hasil AI…");

  let validated;
  if (state.serverMode) {
    validated = await apiPost("/api/validate", { records: rawRecords });
  } else {
    validated = validateLocal(rawRecords);
  }

  if (validated.dropped) {
    warnings.push(`${validated.dropped} baris dibuang karena bukan nama binomial.`);
  }
  if (validated.duplicates) {
    warnings.push(`${validated.duplicates} baris duplikat digabung.`);
  }
  for (const issue of validated.issues || []) warnings.push(issue);

  if (validated.rows.length) {
    warnings.unshift(
      `Gemini (${model}) menghasilkan ${validated.rows.length} baris dari ${chunks.length} chunk` +
        (cached ? ` (${cached} dari cache sesi)` : "") +
        ". Semua baris ber-flag llm_unverified dan wajib direview."
    );
  } else if (failed < chunks.length) {
    warnings.push(
      "Model tidak mengembalikan baris occurrence. Ini bisa benar untuk paper " +
        "tanpa data spesimen."
    );
  }

  return {
    ok: true,
    source_name: sourceName(),
    adapter_id: "llm",
    adapter_name: "AI parser (Gemini)",
    variant: model,
    rows: validated.rows,
    warnings,
    detection: [],
    stats: computeStats(validated.rows),
    elapsed_ms: 0,
    chars: text.length,
  };
}

async function hashKey(value) {
  try {
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
    return Array.from(new Uint8Array(digest))
      .map((byte) => byte.toString(16).padStart(2, "0"))
      .join("");
  } catch {
    return `plain:${value.length}:${value.slice(0, 64)}`;
  }
}

async function apiPost(path, payload) {
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok || !data || data.ok === false) {
    throw new Error(data?.error || `API ${path} gagal (HTTP ${response.status}).`);
  }
  return data;
}

function setBusy(busy) {
  $("btnRun").disabled = busy;
  $("btnCancel").hidden = !busy;
  for (const id of ["adapterSelect", "variantSelect", "sampleSelect", "fileInput"]) {
    $(id).disabled = busy;
  }
}

/* ------------------------------------------------------------------- render */

function renderResult(result) {
  state.result = result;
  state.rows = (result.rows || []).map((row) => ({ ...row }));
  state.page = 0;

  $("emptyState").hidden = true;
  $("resultArea").hidden = false;
  $("resultTitle").textContent = result.source_name || "Hasil";
  $("resultMeta").textContent = [
    result.adapter_name || result.adapter_id,
    result.variant ? `varian ${result.variant}` : null,
    `${formatNumber(result.chars || 0)} karakter`,
    result.elapsed_ms ? `${(result.elapsed_ms / 1000).toFixed(1)} detik` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  renderExpected(result);
  updateStats();
  buildFlagFilter();
  renderTable();
  renderWarnings(result.warnings || []);
  renderSource(result);
  renderDiagnostics(result);
  updateLlmUi();
}

function renderExpected(result) {
  const badge = $("expectedBadge");
  if (state.expected === null || state.expected === undefined) {
    badge.hidden = true;
    return;
  }
  if (result.adapter_id === "llm") {
    badge.hidden = false;
    badge.className = "badge badge-ai";
    badge.textContent = "Hasil AI · bukan baseline";
    return;
  }
  const actual = state.rows.length;
  const pass = actual === Number(state.expected);
  badge.hidden = false;
  badge.className = `badge ${pass ? "badge-ok" : "badge-warn"}`;
  badge.textContent = pass
    ? `PASS · ${actual} / ${state.expected} baris`
    : `FAIL · ${actual} / ${state.expected} baris`;
}

function updateStats() {
  const stats = computeStats(state.rows);
  $("statRows").textContent = formatNumber(stats.rows);
  $("statFlagged").textContent = formatNumber(stats.flagged);
  $("statFlags").textContent = formatNumber(stats.flags.length);
  $("statAdapter").textContent = state.result?.adapter_id === "llm" ? "Gemini" : state.result?.adapter_id || "—";
  $("statAdapter").title = state.result?.adapter_name || "";
  $("statTime").textContent = state.result?.elapsed_ms
    ? `${(state.result.elapsed_ms / 1000).toFixed(1)}s`
    : "—";
  $("warnCount").textContent = String((state.result?.warnings || []).length);
}

function buildFlagFilter() {
  const select = $("flagFilter");
  const current = select.value;
  select.replaceChildren();
  const all = document.createElement("option");
  all.value = "";
  all.textContent = "Semua flag";
  select.appendChild(all);

  const stats = computeStats(state.rows);
  for (const item of stats.flags) {
    const option = document.createElement("option");
    option.value = item.flag;
    option.textContent = `${item.flag} (${item.count})`;
    select.appendChild(option);
  }
  if (Array.from(select.options).some((option) => option.value === current)) {
    select.value = current;
  }
}

function filteredRows() {
  const query = $("searchInput").value.trim().toLowerCase();
  const flag = $("flagFilter").value;
  const onlyFlagged = $("flaggedOnly").checked;

  return state.rows
    .map((row, index) => ({ row, index }))
    .filter(({ row }) => {
      if (onlyFlagged && !String(row.qc_flags || "").trim()) return false;
      if (flag && !splitFlags(row.qc_flags).includes(flag)) return false;
      if (query) {
        const haystack = [
          row.scientificName,
          row.locality,
          row.verbatimLocality,
          row.recordedBy,
          row.institutionCode,
          row.stateProvince,
          row.country,
        ]
          .join(" ")
          .toLowerCase();
        if (!haystack.includes(query)) return false;
      }
      return true;
    });
}

function renderTable() {
  const columns = state.spec.columns;
  const thead = $("dataTable").querySelector("thead");
  const tbody = $("dataTable").querySelector("tbody");

  if (!thead.children.length) {
    const tr = document.createElement("tr");
    for (const column of columns) {
      const th = document.createElement("th");
      th.textContent = column;
      th.title = state.spec.columnGuide?.[column] || column;
      tr.appendChild(th);
    }
    thead.appendChild(tr);
  }

  const rows = filteredRows();
  const pageSize = Number($("pageSize").value) || 100;
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  state.page = Math.min(state.page, pages - 1);
  const start = state.page * pageSize;
  const slice = rows.slice(start, start + pageSize);

  const fragment = document.createDocumentFragment();
  for (const { row, index } of slice) {
    const tr = document.createElement("tr");
    if (String(row.qc_flags || "").trim()) tr.classList.add("flagged");
    for (const column of columns) {
      const td = document.createElement("td");
      td.textContent = row[column] ?? "";
      td.dataset.row = String(index);
      td.dataset.col = column;
      if (column === "qc_flags") td.title = row[column] || "";
      tr.appendChild(td);
    }
    fragment.appendChild(tr);
  }
  tbody.replaceChildren(fragment);

  $("pageInfo").textContent = rows.length
    ? `${formatNumber(start + 1)}–${formatNumber(start + slice.length)} dari ${formatNumber(rows.length)} baris`
    : "Tidak ada baris yang cocok";
  $("prevPage").disabled = state.page <= 0;
  $("nextPage").disabled = state.page >= pages - 1;
}

function makeEditable(cell) {
  if (cell.isContentEditable) return;
  const rowIndex = Number(cell.dataset.row);
  const column = cell.dataset.col;
  const record = state.rows[rowIndex];
  if (!record) return;

  cell.contentEditable = "true";
  cell.classList.add("editing");
  cell.focus();

  const range = document.createRange();
  range.selectNodeContents(cell);
  const selection = window.getSelection();
  selection.removeAllRanges();
  selection.addRange(range);

  const commit = () => {
    cell.contentEditable = "false";
    cell.classList.remove("editing");
    cell.removeEventListener("keydown", onKey);
    record[column] = cell.textContent.trim();
    cell.textContent = record[column];
    updateStats();
  };

  const onKey = (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      cell.blur();
    } else if (event.key === "Escape") {
      cell.textContent = record[column];
      cell.blur();
    }
  };

  cell.addEventListener("blur", commit, { once: true });
  cell.addEventListener("keydown", onKey);
}

function renderWarnings(warnings) {
  const list = $("warningsList");
  list.replaceChildren();
  if (!warnings.length) {
    const item = document.createElement("li");
    item.textContent = "Tidak ada peringatan.";
    list.appendChild(item);
    return;
  }
  for (const warning of warnings) {
    const item = document.createElement("li");
    item.textContent = warning;
    list.appendChild(item);
  }
  $("warnCount").textContent = String(warnings.length);
}

function renderSource(result) {
  const text = state.source.kind === "text" ? $("sourceText").value : state.source.text;
  const preview = String(text || "").slice(0, 200000);
  $("sourcePreview").textContent = preview || "(teks tidak tersedia)";
}

function renderDiagnostics(result) {
  const container = $("detectionList");
  container.replaceChildren();
  const detection = result.detection || [];
  if (!detection.length) {
    const p = document.createElement("p");
    p.className = "hint";
    p.textContent = state.serverMode
      ? "Deteksi tidak tersedia."
      : "Deteksi adapter hanya tersedia saat API Python aktif.";
    container.appendChild(p);
  }
  for (const item of detection) {
    const row = document.createElement("div");
    row.className = "detection-row";
    if (item.id === result.adapter_id) row.classList.add("chosen");

    const label = document.createElement("span");
    label.textContent = item.name || item.id;

    const bar = document.createElement("div");
    bar.className = "detection-bar";
    const fill = document.createElement("span");
    fill.style.width = `${Math.round((item.score || 0) * 100)}%`;
    bar.appendChild(fill);

    const score = document.createElement("code");
    score.textContent = Number(item.score || 0).toFixed(2);

    row.append(label, bar, score);
    container.appendChild(row);
  }

  const log = $("llmLog");
  log.replaceChildren();
  if (!state.llm.log.length) {
    const p = document.createElement("p");
    p.className = "hint";
    p.textContent = "Tidak ada panggilan AI pada proses ini.";
    log.appendChild(p);
  }
  for (const entry of state.llm.log) {
    const row = document.createElement("div");
    row.className = `llm-entry${entry.status === "error" ? " error" : ""}`;
    const index = document.createElement("span");
    index.textContent = `${entry.index}/${entry.total}`;
    const status = document.createElement("span");
    status.textContent =
      entry.status === "ok"
        ? `${entry.records} baris · ${(entry.ms / 1000).toFixed(1)}s`
        : "gagal";
    const detail = document.createElement("span");
    detail.textContent =
      entry.status === "ok"
        ? `${formatNumber(entry.chars)} karakter${entry.cached ? " · cache" : ""}`
        : entry.error;
    row.append(index, status, detail);
    log.appendChild(row);
  }

  const meta = $("metaList");
  meta.replaceChildren();
  const pairs = [
    ["Sumber", result.source_name],
    ["Adapter", `${result.adapter_id} — ${result.adapter_name || ""}`],
    ["Varian", result.variant || "default"],
    ["Baris", formatNumber(state.rows.length)],
    ["Karakter", formatNumber(result.chars || 0)],
    ["Waktu", result.elapsed_ms ? `${(result.elapsed_ms / 1000).toFixed(2)} detik` : "—"],
    ["Mode", state.serverMode ? "Vercel API + browser" : "statis (browser)"],
    ["Prompt", state.spec.promptVersion],
  ];
  for (const [key, value] of pairs) {
    const dt = document.createElement("dt");
    dt.textContent = key;
    const dd = document.createElement("dd");
    dd.textContent = String(value ?? "");
    meta.append(dt, dd);
  }
}

/* ------------------------------------------------------------------- export */

function exportRows() {
  return state.rows;
}

function exportBaseName() {
  const stem = safeFilename(String(sourceName() || "occurrences").replace(/\.[^.]+$/, ""));
  const suffix = safeFilename(`${state.result?.adapter_id || "parse"}_${state.result?.variant || "default"}`, 40);
  return `${stem}_${suffix}`;
}

function exportCsv() {
  if (!state.rows.length) return;
  const columns = state.spec.columns;
  const lines = [columns.map(csvCell).join(",")];
  for (const row of exportRows()) {
    lines.push(columns.map((column) => csvCell(row[column] ?? "")).join(","));
  }
  download(`${exportBaseName()}.csv`, `\ufeff${lines.join("\n")}\n`, "text/csv;charset=utf-8");
}

function exportJson() {
  if (!state.rows.length) return;
  const payload = {
    source: sourceName(),
    adapter: state.result?.adapter_id,
    variant: state.result?.variant,
    columns: state.spec.columns,
    rows: exportRows(),
  };
  download(
    `${exportBaseName()}.json`,
    JSON.stringify(payload, null, 2),
    "application/json;charset=utf-8"
  );
}

function exportMarkdown() {
  if (!state.rows.length) return;
  const columns = state.spec.columns;
  const lines = [
    `| ${columns.join(" | ")} |`,
    `| ${columns.map(() => "---").join(" | ")} |`,
  ];
  for (const row of exportRows()) {
    lines.push(`| ${columns.map((column) => String(row[column] ?? "").replace(/\|/g, "/")).join(" | ")} |`);
  }
  download(`${exportBaseName()}.md`, `${lines.join("\n")}\n`, "text/markdown;charset=utf-8");
}

async function copyTsv() {
  if (!state.rows.length) return;
  const columns = state.spec.columns;
  const lines = [columns.join("\t")];
  for (const row of exportRows()) {
    lines.push(columns.map((column) => String(row[column] ?? "").replace(/\t/g, " ")).join("\t"));
  }
  try {
    await navigator.clipboard.writeText(lines.join("\n"));
    const button = $("copyTsv");
    const original = button.textContent;
    button.textContent = "Tersalin";
    setTimeout(() => {
      button.textContent = original;
    }, 1500);
  } catch (error) {
    showError(`Gagal menyalin: ${error.message}`);
  }
}

/* --------------------------------------------------------------------- tabs */

function selectTab(name) {
  for (const button of $$("[data-tab]")) {
    button.setAttribute("aria-selected", String(button.dataset.tab === name));
  }
  for (const panel of ["table", "warnings", "source", "diagnostics"]) {
    $(`tab-${panel}`).hidden = panel !== name;
  }
}

/* ------------------------------------------------------------------- events */

function updateLlmUi() {
  const mode = $("llmMode").value;
  const enabled = mode !== "off";
  $("apiKey").disabled = !enabled;
  $("rememberKey").disabled = !enabled;
  $("modelSelect").disabled = !enabled;
  $("btnTestKey").disabled = !enabled;
  $("btnRefreshModels").disabled = !enabled;

  if (!enabled) {
    $("llmStatus").textContent = state.serverMode
      ? "Parser Python akan dipakai. Tidak ada teks yang dikirim ke Google."
      : "Mode statis tanpa AI tidak bisa memparsing. Pilih mode AI.";
    return;
  }
  $("llmStatus").textContent = state.serverMode
    ? "Key dikirim langsung dari browser ke Google; server hanya memvalidasi hasil."
    : "Mode statis: Gemini memparsing langsung di browser.";
}

function bindEvents() {
  for (const button of $$("[data-source]")) {
    button.addEventListener("click", () => setSourceKind(button.dataset.source));
  }
  for (const button of $$("[data-tab]")) {
    button.addEventListener("click", () => selectTab(button.dataset.tab));
  }

  $("sampleSelect").addEventListener("change", (event) => selectSample(event.target.value));
  $("adapterSelect").addEventListener("change", () => {
    updateVariantOptions();
    saveSettings();
  });
  $("variantSelect").addEventListener("change", saveSettings);
  $("cleanToggle").addEventListener("change", saveSettings);
  $("llmMode").addEventListener("change", () => {
    updateLlmUi();
    saveSettings();
  });
  $("modelSelect").addEventListener("change", saveSettings);
  $("rememberKey").addEventListener("change", saveSettings);
  $("apiKey").addEventListener("change", saveSettings);

  $("dropZone").addEventListener("click", () => $("fileInput").click());
  $("dropZone").addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      $("fileInput").click();
    }
  });
  $("fileInput").addEventListener("change", (event) => handleFiles(event.target.files));
  for (const type of ["dragenter", "dragover"]) {
    $("dropZone").addEventListener(type, (event) => {
      event.preventDefault();
      $("dropZone").classList.add("dragover");
    });
  }
  for (const type of ["dragleave", "drop"]) {
    $("dropZone").addEventListener(type, (event) => {
      event.preventDefault();
      $("dropZone").classList.remove("dragover");
    });
  }
  $("dropZone").addEventListener("drop", (event) => handleFiles(event.dataTransfer.files));

  $("btnRun").addEventListener("click", run);
  $("btnCancel").addEventListener("click", () => {
    state.llm.cancel = true;
    state.llm.controller?.abort();
  });

  $("btnTestKey").addEventListener("click", async () => {
    $("llmStatus").textContent = "Menghubungi Gemini…";
    try {
      const models = await listModels();
      fillModelOptions(models);
      $("llmStatus").textContent = `Terhubung. ${models.length} model mendukung generateContent.`;
      saveSettings();
    } catch (error) {
      $("llmStatus").textContent = `Gagal: ${error.message}`;
    }
  });

  $("btnRefreshModels").addEventListener("click", async () => {
    $("llmStatus").textContent = "Memuat daftar model…";
    try {
      const models = await listModels();
      fillModelOptions(models);
      $("llmStatus").textContent = `${models.length} model dimuat. Pilih dari daftar.`;
      saveSettings();
    } catch (error) {
      $("llmStatus").textContent = `Gagal: ${error.message}`;
    }
  });

  $("searchInput").addEventListener("input", () => {
    state.page = 0;
    renderTable();
  });
  $("flaggedOnly").addEventListener("change", () => {
    state.page = 0;
    renderTable();
  });
  $("flagFilter").addEventListener("change", () => {
    state.page = 0;
    renderTable();
  });
  $("pageSize").addEventListener("change", () => {
    state.page = 0;
    renderTable();
  });
  $("prevPage").addEventListener("click", () => {
    state.page = Math.max(0, state.page - 1);
    renderTable();
  });
  $("nextPage").addEventListener("click", () => {
    state.page += 1;
    renderTable();
  });

  $("dataTable").addEventListener("dblclick", (event) => {
    const cell = event.target.closest("td[data-row][data-col]");
    if (cell) makeEditable(cell);
  });

  $("exportCsv").addEventListener("click", exportCsv);
  $("exportJson").addEventListener("click", exportJson);
  $("exportMd").addEventListener("click", exportMarkdown);
  $("copyTsv").addEventListener("click", copyTsv);

  $("btnHelp").addEventListener("click", () => $("helpDialog").showModal());
}

init();
