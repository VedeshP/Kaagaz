// Kaagaz Studio: edit a department's rule file as code or as a flow, publish it, watch the MCP tools appear.
import * as YAML from "./vendor/yaml.js";
import { Canvas, SECTIONS } from "./canvas.js";
import { page } from "./pages.js";
import { $, ACTIONS, BASE, api, confirmBox, h, post, sleep, toast } from "./util.js";

const S = { services: [], samples: [], tools: new Map(), mcpServices: [], files: new Map(), active: null, panel: "files",
  view: "split", dock: "log", sel: null, log: [], run: null, fresh: new Set(), queue: Promise.resolve() };
let monaco, editor, canvas;
const file = () => S.files.get(S.active);

// ================= files =================
// file: {key, name, id, model, doc, spec, errors, status, version, saved}
function parse(f) {
  f.text = f.model.getValue();
  f.doc = YAML.parseDocument(f.text);
  let spec = null;
  try { spec = f.doc.toJS(); } catch {}
  if (spec && typeof spec === "object" && !Array.isArray(spec)) { f.spec = spec; f.id = typeof spec.id === "string" ? spec.id : f.id; }
  const svc = S.services.find((s) => s.id === f.id);
  f.status = svc?.status || null; f.version = svc?.version || null;
}
const dirty = (f) => f.text !== f.saved;

function openText(key, name, text, { saved = text } = {}) {
  let f = S.files.get(key);
  if (!f) {
    f = { key, name, model: monaco.editor.createModel(text, "yaml"), errors: [], saved };
    S.files.set(key, f);
    f.model.onDidChangeContent(() => { parse(f); clearTimeout(f.timer); f.timer = setTimeout(() => validate(f), 350); if (S.active === key) refreshFile(); renderTabs(); });
  } else if (f.text !== text) f.model.setValue(text);
  f.saved = saved;
  parse(f); validate(f); activate(key);
  return f;
}
async function openService(id) {
  const key = `svc:${id}`;
  if (S.files.has(key)) return activate(key);
  try { openText(key, `${id}.yaml`, await api(`services/${id}/yaml`)); } catch (e) { toast(`Could not open ${id}: ${e.message}`); }
}
function openSample(s) { const f = openText(`smp:${s.file}`, s.file, s.text); refreshFile(); return f; }
function activate(key) {
  S.active = key; S.page = null; S.sel = null; S.run = null; $("timer").hidden = true;
  const f = file();
  $("welcome").hidden = !!f; $("page").hidden = true;
  editor.setModel(f ? f.model : null);
  refreshFile(); renderTabs(); renderSide(); renderInspect(); renderDock();
  if (canvas) { canvas.auto = true; canvas.fit(); }
}
async function closeFile(key) {
  const f = S.files.get(key);
  if (dirty(f) && !(await confirmBox(`Close ${f.name}?`, "Your unsaved changes will be lost.", "Close file", { bad: true }))) return;
  f.model.dispose(); S.files.delete(key);
  if (S.active === key) activate([...S.files.keys()].pop() || null); else renderTabs();
}

async function validate(f) {
  const text = f.text;
  let res;
  try { res = await api("services/specs/validate", { method: "POST", body: text }); } catch { return; }
  if (f.text !== text) return;
  f.errors = res.errors.map((e) => ({ ...e, range: locate(f, e.loc) }));
  monaco.editor.setModelMarkers(f.model, "kaagaz", f.errors.map((e) => ({ severity: 8, message: `${e.loc.join(" › ")}: ${e.msg}`, ...e.range })));
  if (S.active === f.key) { refreshFile(); renderDock(); }
}
/** Error path (["checks","0","docs"]) -> editor range; walks up until something exists in the file. */
function locate(f, loc) {
  if (/^line /.test(loc[0] || "")) { const n = +loc[0].slice(5); return { startLineNumber: n, endLineNumber: n, startColumn: 1, endColumn: 200 }; }
  const path = loc.map((p) => (/^\d+$/.test(p) ? +p : p));
  for (; path.length; path.pop()) {
    let node = null;
    try { node = f.doc.getIn(path, true); } catch {}
    if (node?.range) {
      const a = f.model.getPositionAt(node.range[0]), b = f.model.getPositionAt(Math.max(node.range[0] + 1, node.range[1]));
      return { startLineNumber: a.lineNumber, startColumn: a.column, endLineNumber: a.lineNumber, endColumn: b.lineNumber === a.lineNumber ? b.column : 200 };
    }
  }
  return { startLineNumber: 1, startColumn: 1, endLineNumber: 1, endColumn: 2 };
}
/** Change the YAML from the canvas/inspector, keeping comments and undo history. */
function edit(fn) {
  const f = file();
  if (f.doc.errors.length) return toast("Fix the YAML syntax error first.");
  fn(f.doc);
  const text = f.doc.toString({ lineWidth: 0 });
  f.model.pushEditOperations([], [{ range: f.model.getFullModelRange(), text }], () => null);
}

// ================= publish =================
/** The demo moment: one file in, five live tools out, timed. */
async function publish(f, { open = true } = {}) {
  const before = performance.now();
  f.compiling = true; if (open) refreshFile();
  canvas.pulse((e) => e.a === "file" || SECTIONS.some((s) => s.key === e.a));
  S.run = { id: f.id, start: before, got: new Set(), done: false, key: f.key, name: f.name };
  const run = S.run;
  try {
    const res = await api("services/specs?publish=true", { method: "POST", body: f.text });
    f.saved = f.text; f.compiling = false;
    logLine("file", `published ${res.id} v${res.version} (${res.result})`);
    // Already live and identical: there is nothing new for the MCP server to build.
    if (res.result === "unchanged" && ACTIONS.every((a) => S.tools.has(`${res.id}__${a}`))) { run.done = true; toast(`${res.id} is already live and unchanged.`); }
    await loadServices();
    if (f.key.startsWith("smp:")) rekey(f, `svc:${res.id}`);
    S.files.forEach(parse); refreshFile(); renderTabs(); renderDock();
    setTimeout(() => { if (!run.done && run === S.run) { run.done = true; loadState(); } }, 8000);
    return true;
  } catch (e) {
    f.compiling = false; run.done = true;
    const errs = e.data?.detail?.errors;
    if (errs) {
      f.errors = errs.map((x) => ({ ...x, range: locate(f, x.loc) }));
      showTimer(`${errs.length} mistake${errs.length > 1 ? "s" : ""} found`, `${f.name} was not published`, "bad");
      logLine("err", `rejected ${f.name}: ${errs.length} error(s)`);
      S.dock = "problems"; renderDock(); refreshFile();
    } else if (e.status === 401) unlock();
    else toast(`Publish failed: ${e.message}`);
    return false;
  }
}
function rekey(f, key) {
  const old = S.files.get(key);
  if (old && old !== f) { old.model.dispose(); }
  S.files.delete(f.key); f.key = key; f.name = `${f.id}.yaml`; S.files.set(key, f);
  S.active = key;
}
/** Files from disk or samples, one after the other. */
function upload(name, text) {
  S.queue = S.queue.then(async () => {
    const f = openText(`smp:${name}`, name, text);
    if (S.view === "code") setView("split");
    await sleep(650);                                   // let the audience see the empty tools first
    const ok = await publish(f);
    await sleep(ok ? 1500 : 600);
  }).catch((e) => toast(e.message));
  return S.queue;
}
async function takeFiles(list) {
  for (const x of list) {
    if (!/\.(ya?ml|json)$/i.test(x.name)) { toast(`${x.name} is not a YAML or JSON rule file.`); continue; }
    if (x.size > 500_000) { toast(`${x.name} is too large for a rule file.`); continue; }
    upload(x.name, await x.text());
  }
}
async function saveDraft() {
  const f = file();
  if (!f) return;
  if (f.status === "published") return publish(f);
  try {
    const res = await api("services/specs?publish=false", { method: "POST", body: f.text });
    f.saved = f.text; await loadServices();
    if (f.key.startsWith("smp:")) rekey(f, `svc:${res.id}`);
    parse(f); refreshFile(); renderTabs(); toast("Draft saved.");
  } catch (e) { if (e.status === 401) unlock(); else { S.dock = "problems"; validate(f); renderDock(); toast("Fix the problems before saving."); } }
}
async function withdraw(id) {
  if (!(await confirmBox(`Withdraw ${id}?`, "Its five tools are removed from the MCP server. The rule file stays as a draft.", "Withdraw"))) return;
  try {
    await post(`services/${id}/unpublish`); showTimer("Withdrawn", `${id} tools removed`, "off");
    await loadServices(); S.files.forEach(parse); refreshFile();
  } catch (e) { if (e.status === 401) unlock(); else toast(e.message); }
}
async function resetDemo() {
  if (!(await confirmBox("Reset the demo?", "Every uploaded service is removed and the two starting services return to version 1. Open files are closed. Applications stay.", "Reset demo"))) return;
  try {
    await post("studio/reset");
    S.files.forEach((f) => f.model.dispose()); S.files.clear(); activate(null);
    await loadServices(); await sleep(500); await loadState(); toast("Ready for the next run.");
  } catch (e) { if (e.status === 401) unlock(); else toast(e.message); }
}

// ================= live MCP =================
let source;
async function loadState() {
  try {
    const st = await api("studio/live/state");
    S.tools = new Map(st.tools.map((t) => [t.name, t])); S.mcpServices = st.services;
    conn(true); refreshFile(); if (S.panel === "tools" || S.panel === "demo") renderSide(); status();
    return st;
  } catch (e) { if (e.status === 401) unlock(); conn(false); return null; }
}
async function connect() {
  const st = await loadState();
  if (!st) return setTimeout(connect, 2000);
  if (!S.log.length) st.events.slice(-40).forEach((e) => logEvent(e, true));
  renderDock();
  source?.close();
  source = new EventSource(`${BASE}studio/live/events?after=${st.seq}`);
  source.onmessage = ({ data }) => onEvent(JSON.parse(data));
  source.onopen = () => conn(true);
  source.onerror = () => {
    conn(false);
    if (source.readyState === 2) setTimeout(connect, 1500);          // the stream was refused: start over
    else { clearTimeout(S.resync); S.resync = setTimeout(loadState, 2500); }
  };
}
function conn(ok) { $("conn").className = ok ? "" : "off"; $("conn").lastElementChild.textContent = ok ? "MCP server live" : "Reconnecting to MCP"; }

let refreshSoon;
function onEvent(e) {
  logEvent(e);
  const f = file(), mine = f && e.service_id === f.id;
  if (e.type === "spec_detected" && mine) canvas.pulse((x) => x.b === "mcp");
  if (e.type === "tool_registered") {
    S.fresh.add(e.tool); setTimeout(() => S.fresh.delete(e.tool), 2500);
    if (!S.tools.has(e.tool)) S.tools.set(e.tool, { name: e.tool, service_id: e.service_id, description: "", input_schema: {} });
    if (S.run && !S.run.done && e.service_id === S.run.id) {
      S.run.got.add(e.tool);
      S.run.ms ||= performance.now() - S.run.start;
      if (S.run.got.size === 5) { S.run.ms = performance.now() - S.run.start; finishRun(S.run); }
    }
  }
  if (e.type === "tool_removed") S.tools.delete(e.tool);
  if (e.type === "tool_called" && f && e.tool.startsWith(`${f.id}__`)) {
    const a = e.tool.split("__")[1];
    canvas.flash(`tool:${a}`); canvas.pulse((x) => x.a === `tool:${a}`);
  }
  clearTimeout(refreshSoon);
  refreshSoon = setTimeout(() => { refreshFile(); if (S.panel !== "files") renderSide(); status(); }, 30);
  if (e.type === "clients_notified") { loadServices().then(() => { S.files.forEach(parse); refreshFile(); }); loadState(); }
  if (S.panel !== "tools" && e.type === "tool_registered") document.querySelector("[data-panel=tools]").classList.add("dot");
}
/** Reveal the five tools one by one so the eye can follow; the time shown is the real measured time. */
async function finishRun(run) {
  run.done = true;
  const names = ACTIONS.map((a) => `${run.id}__${a}`);
  if (file()?.id === run.id && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    run.hidden = new Set(names); refreshFile();
    for (const n of names) {
      await sleep(170);
      if (S.run !== run) return;
      run.hidden.delete(n); refreshFile();
      canvas.nodes.get(`tool:${n.split("__")[1]}`)?.classList.add("pop");
      canvas.pulse((x) => x.b === `tool:${n.split("__")[1]}`);
    }
    run.hidden = null; refreshFile();
    canvas.pulse((x) => x.b === "agent");
  }
  showTimer(run.ms < 1000 ? `${Math.round(run.ms)} ms` : `${(run.ms / 1000).toFixed(1)} s`, "file to 5 live tools, no restart");
}
function showTimer(big, small, cls = "") {
  const t = $("timer");
  t.hidden = true; t.className = cls; t.replaceChildren(h("b", {}, big), h("span", {}, small));
  void t.offsetWidth; t.hidden = false;
  clearTimeout(S.timerOff); S.timerOff = setTimeout(() => { t.hidden = true; }, 9000);
}

// ---------- log ----------
const LINES = {
  spec_detected: (e) => ["file", `spec ${e.is_new ? "detected" : "changed"}: ${e.service_id} v${e.version} (${e.questions} questions, ${e.docs} documents, ${e.checks} checks, ${e.rules} rules)`],
  spec_removed: (e) => ["del", `spec withdrawn: ${e.service_id}`],
  tool_registered: (e) => ["add", `+ tool ${e.tool}`],
  tool_removed: (e) => ["del", `- tool ${e.tool}`],
  clients_notified: (e) => ["ok", `notifications/tools/list_changed sent (${e.changes.join("; ")})`],
  tool_called: (e) => [e.ok ? "call" : "err", `call ${e.tool} ${e.ok ? "ok" : "failed"} ${e.ms} ms`],
};
function push(line) { S.log.push(line); if (S.log.length > 300) S.log.shift(); if (S.dock === "log") drawLine(line); }
function logEvent(e) { const [cls, text] = LINES[e.type]?.(e) || ["", e.type]; push({ cls, text, at: new Date(e.at * 1000) }); }
function logLine(cls, text) { push({ cls, text, at: new Date() }); }
const two = (n, w = 2) => String(n).padStart(w, "0");
const lineEl = (l) => h("div", { class: `ln ${l.cls}` }, h("time", {}, `${two(l.at.getHours())}:${two(l.at.getMinutes())}:${two(l.at.getSeconds())}.${two(l.at.getMilliseconds(), 3)}`), h("span", {}, l.text));
function drawLine(l) { const b = $("dock-body"); const stick = b.scrollHeight - b.scrollTop - b.clientHeight < 60; b.append(lineEl(l)); if (stick) b.scrollTop = 1e6; }

// ================= rendering =================
function refreshFile() {
  const f = file();
  $("crumb").textContent = f ? f.name : "No file open";
  const pub = $("publish");
  pub.disabled = !f || !!f.errors?.length || f.compiling;
  pub.lastElementChild.textContent = f?.status === "published" ? (dirty(f) ? `Publish v${f.version + 1}` : "Published") : "Publish";
  if (f?.status === "published" && !dirty(f)) pub.disabled = true;
  $("withdraw").hidden = f?.status !== "published";
  $("save").hidden = !f || f.status === "published" || !dirty(f) && f.status === "draft";
  $("file-state").textContent = !f ? "" : dirty(f) ? "Unsaved" : f.status === "published" ? "" : f.status === "draft" ? "Draft" : "Not uploaded";
  $("st-valid").textContent = !f ? "" : f.errors?.length ? `${f.errors.length} problem${f.errors.length > 1 ? "s" : ""}` : "Valid rule file";
  $("n-problems").textContent = f?.errors?.length || "";
  if (f && canvas) {
    const hidden = S.run?.hidden;
    canvas.render({ file: f.key.replace(/^(smp|svc):/, "").replace(/\.ya?ml$/, ""), id: f.id, title: f.spec?.name || f.name, status: f.status, version: f.version, spec: f.spec, compiling: f.compiling, sel: S.sel,
      live: new Set([...S.tools.keys()].filter((n) => !hidden?.has(n))),
      badPaths: new Set((f.errors || []).map((e) => e.loc.slice(0, 2).join("."))) });
  }
}
function renderTabs() {
  const tabs = [...S.files.values()].map((f) => h("div", { class: `tab ${!S.page && S.active === f.key ? "on" : ""} ${dirty(f) ? "dirty" : ""}`, icon: "file-code", role: "tab", tabindex: 0,
    onclick: () => activate(f.key), onkeydown: (e) => e.key === "Enter" && activate(f.key) }, f.name,
    h("i", { role: "button", "aria-label": `Close ${f.name}`, onclick: (e) => { e.stopPropagation(); closeFile(f.key); } }, h("span", {}, "×"))));
  if (S.page) tabs.push(h("div", { class: "tab on", icon: S.page === "apps" ? "inbox" : "chart-column" }, S.page === "apps" ? "Applications" : "Insights",
    h("i", { role: "button", "aria-label": "Close", onclick: () => activate(S.active) }, h("span", {}, "×"))));
  $("tabs").replaceChildren(...tabs);
}
function status() {
  $("st-tools").textContent = `${S.tools.size} tools`;
  $("st-svcs").textContent = `${S.mcpServices.length} service${S.mcpServices.length === 1 ? "" : "s"} published`;
}
const PANELS = {
  files: () => [
    h("h2", {}, "Explorer", h("button", { class: "ibtn", icon: "upload", title: "Upload a rule file", "aria-label": "Upload a rule file", onclick: pick })),
    h("h3", {}, "Services"),
    S.services.map((s) => h("button", { class: `tree ${S.active === `svc:${s.id}` ? "on" : ""}`, icon: ["file-code", "y"], onclick: () => openService(s.id) },
      h("span", {}, `${s.id}.yaml`), h("small", {}, `v${s.version}`), h("i", { class: s.status === "published" ? "live-dot" : "draft-dot", title: s.status === "published" ? "Live" : "Draft" }))),
    h("h3", {}, "Samples"),
    S.samples.map((s) => h("button", { class: `tree ${S.active === `smp:${s.file}` ? "on" : ""}`, icon: ["file-code", "y"], draggable: "true", ondragstart: (e) => dragSample(e, s), onclick: () => openSample(s) }, h("span", {}, s.file))),
  ],
  tools: () => {
    const groups = new Map();
    for (const t of [...S.tools.values()].sort((a, b) => a.name.localeCompare(b.name))) {
      const g = t.service_id || (t.name.startsWith("edistrictup") ? "e-District API" : "Platform");
      groups.set(g, [...(groups.get(g) || []), t]);
    }
    return [h("h2", {}, "MCP tools", h("small", { style: "color:var(--dim);font-weight:400" }, S.tools.size)),
      [...groups].sort(([a], [b]) => (a === "Platform" || a === "e-District API") - (b === "Platform" || b === "e-District API")).map(([g, ts]) => [h("h3", {}, g),
        ts.map((t) => h("button", { class: `tree ${S.sel?.name === t.name ? "on" : ""} ${S.fresh.has(t.name) ? "new" : ""}`, icon: t.service_id ? "zap" : "plug", title: t.name, onclick: () => select({ kind: "tool", name: t.name }) },
          h("span", { style: "font:13px var(--mono)" }, t.service_id ? t.name.replace(t.service_id, "") : t.name)))])];
  },
  demo: () => [h("h2", {}, "Demo"),
    h("p", { class: "hint" }, "Drag a file onto the canvas, or press Upload. Reset and repeat as often as you like."),
    S.samples.map((s) => { const live = ACTIONS.every((a) => S.tools.has(`${s.id}__${a}`)); return h("div", { class: `sample ${live ? "live" : ""}`, draggable: "true", ondragstart: (e) => dragSample(e, s) },
      h("div", {}, h("b", {}, s.name), h("br"), h("small", {}, s.file)),
      h("div", {}, live ? h("button", { class: "btn sm", onclick: () => openService(s.id) }, "Live, open") : h("button", { class: "btn sm go", onclick: () => upload(s.file, s.text) }, "Upload"),
        h("a", { class: "btn sm", style: "text-decoration:none;color:inherit", href: URL.createObjectURL(new Blob([s.text], { type: "application/yaml" })), download: s.file, icon: "download", title: "Download, to drag in from your desktop", "aria-label": `Download ${s.file}` }))); }),
    h("div", { class: "sample", style: "cursor:default;border:0;background:none" },
      h("button", { class: "btn go", icon: "play", onclick: () => S.samples.filter((s) => !s.file.startsWith("zz_") && !ACTIONS.every((a) => S.tools.has(`${s.id}__${a}`))).forEach((s) => upload(s.file, s.text)) }, "Upload all, one by one"),
      h("button", { class: "btn", icon: "rotate-ccw", onclick: resetDemo }, "Reset demo"))],
};
function renderSide() {
  $("side").replaceChildren(...PANELS[S.panel]().flat(3).filter(Boolean));
  document.querySelectorAll("#rail button").forEach((b) => b.classList.toggle("on", S.page ? b.dataset.page === S.page : b.dataset.panel === S.panel && !$("app").classList.contains("no-side")));
}
function dragSample(e, s) { e.dataTransfer.setData("application/x-kaagaz-sample", s.file); e.dataTransfer.effectAllowed = "copy"; }

function renderDock() {
  const f = file(), b = $("dock-body");
  document.querySelectorAll("[data-dock]").forEach((x) => x.classList.toggle("on", x.dataset.dock === S.dock));
  $("dock-note").textContent = "";
  if (S.dock === "log") { b.replaceChildren(...S.log.map(lineEl)); b.scrollTop = 1e6; if (!S.log.length) b.textContent = "Waiting for the MCP server."; return; }
  if (S.dock === "problems") {
    b.replaceChildren(...(f?.errors?.length ? f.errors.map((e) => h("button", { class: "prob", onclick: () => reveal(e.range) }, h("b", {}, e.loc.join(" › ") || f.name), h("span", {}, e.msg), h("span", {}, `line ${e.range.startLineNumber}`)))
      : [h("span", {}, f ? "No problems in this file." : "Open a file to see its problems.")]));
    return;
  }
  b.textContent = f?.status ? "" : "Versions appear once the file is saved.";
  if (f?.status) api(`services/${f.id}/versions`).then((vs) => { if (S.dock === "history") b.replaceChildren(...vs.reverse().map((v) => h("div", { class: "ln" }, h("time", {}, `v${v.version}`), h("span", {}, new Date(v.created_at).toLocaleString())))); }).catch(() => {});
}
function reveal(r) {
  if (S.view === "flow") setView("split");
  editor.revealRangeInCenter(r); editor.setSelection(r); editor.focus();
}

// ================= inspector =================
const F = {
  questions: [["key", "Key", "mono"], ["type", "Type", ["string", "number", "integer", "boolean", "date", "choice"]], ["ask_hi", "Question in Hindi", "area"], ["ask_en", "Question in English", "area"], ["options", "Options, comma separated", "list"], ["required", "Required", "bool", true]],
  required_docs: [["id", "ID", "mono"], ["name_hi", "Name in Hindi"], ["name_en", "Name in English"], ["fields", "Fields to read, comma separated", "list"], ["one_of", "Any one of, comma separated", "list"], ["optional", "Optional", "bool", false]],
  checks: [["type", "Check", ["name_match", "address_match", "field_present", "field_equals", "dob_match", "doc_recency", "value_range"]], ["docs", "Compare, comma separated", "list"], ["fields", "Fields, comma separated", "list"], ["field", "Field", "mono"], ["compare_to", "Compare to", "mono"], ["threshold", "Match needed (0 to 100)", "num"], ["severity", "When it fails", ["error", "warning"]], ["fix_hi", "Advice in Hindi", "area"], ["fix_en", "Advice in English", "area"]],
  eligibility: [["field", "Field", "mono"], ["op", "Must be", ["<=", "<", ">=", ">", "==", "!=", "in", "not_in"]], ["value", "Value", "auto"], ["severity", "When it fails", ["error", "warning"]], ["message_hi", "Message in Hindi", "area"], ["message_en", "Message in English", "area"]],
  form_fields: [["key", "Key", "mono"], ["label_hi", "Label in Hindi"], ["label_en", "Label in English"], ["source", "Source", "mono"]],
};
const TOP = [["name", "Name in English"], ["name_hi", "Name in Hindi"], ["authority", "Authority"], ["fee_inr", "Fee in rupees", "num"], ["sla_days", "Days to complete", "num"], ["prerequisites", "Needed first, comma separated", "list"], ["description", "Description", "area"]];
const BLANK = {
  questions: { key: "new_question", type: "string", ask_en: "", ask_hi: "" }, required_docs: { id: "new_document", name_en: "", name_hi: "", fields: ["name"] },
  checks: { type: "name_match", docs: ["answers.applicant_name", "aadhaar.name"], threshold: 90, severity: "error", fix_en: "", fix_hi: "" },
  eligibility: { field: "age", op: ">=", value: 18, message_en: "", message_hi: "" }, form_fields: { key: "new_field", label_en: "", label_hi: "", source: "answer" },
};
const isFlow = new Set(["options", "fields", "one_of", "docs", "prerequisites"]);
function field([key, label, kind = "text", def], value, path) {
  const set = (v) => edit((doc) => {
    if (v === "" || v === undefined || (Array.isArray(v) && !v.length)) return doc.deleteIn([...path, key]);
    const node = doc.createNode(v);
    if (isFlow.has(key) && node.items) node.flow = true;
    const old = doc.getIn([...path, key], true);
    if (old && "value" in old && !node.items) { if (String(old.value) !== String(v) || typeof old.value !== typeof v) old.value = v; }
    else doc.setIn([...path, key], node);
  });
  const id = `f-${key}`;
  if (kind === "bool") return h("div", { class: "f chk" }, (() => { const c = h("input", { type: "checkbox", id, onchange: (e) => set(e.target.checked) }); c.checked = value ?? def; return c; })(), h("label", { for: id }, label));
  let input;
  if (Array.isArray(kind)) { input = h("select", { id, onchange: (e) => set(e.target.value) }, (kind.includes(value) ? kind : [value ?? "", ...kind]).map((o) => h("option", { value: o }, o === "" ? "choose" : String(o)))); input.value = value ?? ""; }
  else {
    const list = kind === "list" || (kind === "auto" && Array.isArray(value));
    const read = (t) => list ? t.split(",").map((x) => x.trim()).filter(Boolean) : kind === "num" ? (t === "" ? "" : Number(t)) : kind === "auto" ? (t === "true" ? true : t === "false" ? false : t !== "" && !isNaN(t) ? Number(t) : t) : t;
    input = h(kind === "area" ? "textarea" : "input", { id, class: ["mono", "list", "auto"].includes(kind) ? "mono" : "", type: kind === "num" ? "number" : undefined, onchange: (e) => set(read(e.target.value)) });
    input.value = list ? (value || []).join(", ") : value ?? "";
  }
  return h("div", { class: "f" }, h("label", { for: id }, label), input);
}
function select(sel) {
  S.sel = sel;
  $("app").classList.toggle("inspecting", !!sel);
  renderInspect(); if (!S.page) refreshFile();
  if (sel?.kind === "item" || sel?.kind === "section") {
    const f = file(), node = f.doc.getIn(sel.kind === "item" ? [sel.section, sel.index] : [sel.section], true);
    if (node?.range && S.view !== "flow") { const p = f.model.getPositionAt(node.range[0]); editor.revealLineInCenter(p.lineNumber); editor.setPosition(p); }
  }
  if (S.panel === "tools") renderSide();
}
const closeBtn = () => h("button", { class: "ibtn", icon: "x", "aria-label": "Close", onclick: () => select(null) });
function renderInspect() {
  const box = $("inspect"), s = S.sel, f = file();
  if (!s) { $("app").classList.remove("inspecting"); return box.replaceChildren(); }
  if (s.kind === "tool") return inspectTool(box, s.name);
  if (s.kind === "pre") return openService(s.id);
  if (s.kind === "mcp") return box.replaceChildren(h("h2", {}, "MCP server", closeBtn()), h("p", {}, "Reads published rule files, builds five tools from each, and tells every connected AI client that the list changed. It never restarts."),
    h("pre", {}, `${S.mcpServices.length} published service(s)\n${S.tools.size} tools\n${S.mcpServices.map((x) => `\n${x.id}  v${x.version}`).join("")}`));
  if (s.kind === "agent") return box.replaceChildren(h("h2", {}, "Voice agent", closeBtn()), h("p", {}, "Lists the tools on every turn, so a service published here can be asked for by voice straight away."),
    h("div", { class: "row" }, h("a", { class: "btn go", href: `${S.appUrl}app/`, target: "_blank", style: "text-decoration:none" }, "Open the citizen app")));
  if (!f) return;
  if (s.kind === "file") return box.replaceChildren(h("h2", {}, f.spec?.name || f.name, closeBtn()), ...TOP.map((d) => field(d, f.spec?.[d[0]], [])));
  const sec = SECTIONS.find((x) => x.key === s.section);
  if (s.kind === "section") return box.replaceChildren(h("h2", {}, sec.title, closeBtn()), h("p", {}, `${(f.spec?.[s.section] || []).length} in this file. Click one to edit it.`),
    ...(f.spec?.[s.section] || []).map((x, i) => h("button", { class: "tree", icon: sec.icon, onclick: () => select({ kind: "item", section: s.section, index: i }) }, h("span", {}, String(sec.name(x) ?? "unnamed")))),
    h("div", { class: "row" }, h("button", { class: "btn", icon: "plus", onclick: () => addItem(s.section) }, "Add")));
  const item = f.spec?.[s.section]?.[s.index];
  if (!item) return select(null);
  const defs = F[s.section].filter(([k]) => s.section !== "checks" || item[k] !== undefined || ["type", "severity", "fix_hi", "fix_en"].includes(k));
  box.replaceChildren(h("h2", {}, String(sec.name(item) ?? sec.title), closeBtn()), ...defs.map((d) => field(d, item[d[0]], [s.section, s.index])),
    h("div", { class: "row" }, h("button", { class: "btn bad", icon: "trash-2", onclick: () => { edit((doc) => doc.deleteIn([s.section, s.index])); select({ kind: "section", section: s.section }); } }, "Delete")));
}
function addItem(section) {
  const n = (file().spec?.[section] || []).length;
  const item = structuredClone(BLANK[section]);
  const k = "key" in item ? "key" : "id" in item ? "id" : null;
  if (k) { const used = new Set((file().spec?.[section] || []).map((x) => x?.[k])); let i = 2; const base = item[k]; while (used.has(item[k])) item[k] = `${base}_${i++}`; }
  edit((doc) => {
    const node = doc.createNode(item);
    for (const p of node.items) if (isFlow.has(p.key.value)) p.value.flow = true;
    if (doc.getIn([section], true)?.items) doc.addIn([section], node); else doc.setIn([section], doc.createNode([item]));
  });
  if ((file().spec?.[section] || []).length > n) { canvas.expanded[section] = true; select({ kind: "item", section, index: n }); }
}
function exampleArgs(t) {
  if (t.name.endsWith("__questions")) return { answered_keys: [], limit: 2 };
  if (t.name.endsWith("__eligibility")) return { answers: { applicant_name: "रमेश कुमार वर्मा", age: 45, annual_income: 90000 } };
  if (t.name.endsWith("__precheck")) return { answers: { applicant_name: "रमेश कुमार वर्मा", age: 65 }, documents: { aadhaar: { name: "Ramesh Kumar Verma", state: "Uttar Pradesh" }, ration_card: { head_name: "Ramesh K. Verma" } } };
  if (t.name === "resolve_location") return { text: "हरिहरपुर, मोहनलालगंज, लखनऊ" };
  if (t.name === "validate_pincode") return { pincode: "226301", district: "लखनऊ" };
  if (t.name === "resolve_prerequisites") return { service_id: file()?.id || "income_certificate" };
  return {};
}
async function inspectTool(box, name) {
  const t = S.tools.get(name);
  if (!t) return box.replaceChildren(h("h2", {}, name, closeBtn()), h("p", {}, "This tool does not exist yet. Publish the file and the MCP server will build it from the rules."),
    h("div", { class: "row" }, h("button", { class: "btn go", onclick: () => publish(file()) }, "Publish")));
  const props = t.input_schema?.properties || {}, need = new Set(t.input_schema?.required || []);
  const typeOf = (p) => p.type || (p.$ref || p.anyOf?.some((x) => x.$ref) ? "object" : p.anyOf?.map((x) => x.type).filter((x) => x !== "null").join(" | ")) || "any";
  const args = h("textarea", { class: "mono", id: "t-args", rows: 8, spellcheck: "false" }), out = h("pre", { hidden: true });
  args.value = JSON.stringify(exampleArgs(t), null, 2);
  const run = h("button", { class: "btn go", icon: "play", onclick: async () => {
    let a;
    try { a = JSON.parse(args.value || "{}"); } catch { out.hidden = false; out.textContent = "The input is not valid JSON."; return; }
    run.disabled = true; out.hidden = false; out.textContent = "Running…";
    try { const r = await post("studio/live/call", { name, arguments: a }); out.textContent = `${r.ok ? "OK" : "Failed"}, ${r.ms} ms\n\n${typeof r.result === "string" ? r.result : JSON.stringify(r.result, null, 2)}`; }
    catch (e) { out.textContent = e.message; if (e.status === 401) unlock(); }
    run.disabled = false;
  } }, "Run tool");
  box.replaceChildren(h("h2", { style: "font:500 14px/1.5 var(--mono)" }, name, closeBtn()), h("p", {}, t.description),
    h("div", { class: "params" }, Object.entries(props).map(([k, p]) => h("div", {}, `${k}${need.has(k) ? "" : "?"}`, h("span", {}, typeOf(p))))),
    h("div", { class: "f" }, h("label", { for: "t-args" }, "Input"), args), h("div", { class: "row" }, run), out,
    h("details", { style: "margin-top:14px" }, h("summary", {}, "Full input schema"), h("pre", {}, JSON.stringify(t.input_schema, null, 2))));
}

// ================= shell =================
function setView(v) {
  S.view = v; $("work").dataset.view = v;
  document.querySelectorAll("[data-view]").forEach((b) => b.tagName === "BUTTON" && b.classList.toggle("on", b.dataset.view === v));
  if (S.page) activate(S.active);
  editor?.layout(); if (canvas) { canvas.auto = true; requestAnimationFrame(() => canvas.fit()); }
}
function openPage(p) { S.page = p; select(null); $("welcome").hidden = true; $("page").hidden = false; page(p, $("page"), { unlock, services: S.services }); renderTabs(); renderSide(); }
const pick = () => { $("file").value = ""; $("file").click(); };
async function loadServices() { try { S.services = await api("services?status=all"); if (S.panel === "files") renderSide(); } catch (e) { toast(`Cannot reach the platform: ${e.message}`); } }
let unlocking = false;
function unlock() {
  if (unlocking) return;
  unlocking = true;
  const d = $("dlg"), err = h("p", { style: "color:var(--red);min-height:1.4em" });
  const input = h("input", { type: "password", id: "key", autocomplete: "current-password" });
  const demo = S.demoLogin && h("button", { class: "btn go big", type: "button", icon: "play", onclick: async () => {
    try { await post("studio/demo"); location.reload(); } catch (e) { err.textContent = e.message; }
  } }, "Continue as demo user");
  d.replaceChildren(h("h2", {}, S.demoLogin ? "Welcome to Kaagaz Studio" : "Studio is locked"),
    demo ? h("p", {}, "The demo user can upload and publish rule files, run the tools, decide the sample applications and reset the demo.") : "", demo || "",
    h(demo ? "details" : "div", {}, demo ? h("summary", {}, "Sign in with the officer key") : "", h("form", { onsubmit: async (e) => { e.preventDefault(); try { await post("studio/session", { key: input.value }); location.reload(); } catch { err.textContent = "That key is not right."; input.select(); } } },
    h("p", {}, "Enter the officer key for this deployment."), h("label", { for: "key" }, "Officer key"), input, err, h("div", { class: "row" }, h("button", { class: demo ? "btn" : "btn go" }, "Unlock")))));
  d.oncancel = (e) => e.preventDefault();
  if (!d.open) d.showModal();
  (demo || input).focus();
}

document.querySelectorAll("[data-view]").forEach((b) => { if (b.tagName === "BUTTON") b.onclick = () => setView(b.dataset.view); });
document.querySelectorAll("[data-panel]").forEach((b) => { b.onclick = () => {
  const app = $("app"), same = S.panel === b.dataset.panel && !S.page;
  if (same && innerWidth > 760) app.classList.toggle("no-side"); else app.classList.remove("no-side");
  app.classList.toggle("side-open", same ? !app.classList.contains("side-open") : true);
  S.panel = b.dataset.panel; b.classList.remove("dot"); if (S.page) activate(S.active); renderSide();
}; });
document.querySelectorAll("[data-page]").forEach((b) => { b.onclick = () => openPage(b.dataset.page); });
document.querySelectorAll("[data-dock]").forEach((b) => { b.onclick = () => { if (S.dock === b.dataset.dock) $("dock").classList.toggle("min"); else $("dock").classList.remove("min"); S.dock = b.dataset.dock; renderDock(); }; });
$("publish").onclick = () => publish(file());
$("save").onclick = saveDraft;
$("withdraw").onclick = () => withdraw(file().id);
$("w-upload").onclick = pick;
$("w-demo").onclick = () => { S.panel = "demo"; $("app").classList.remove("no-side"); $("app").classList.add("side-open"); renderSide(); };
$("open-file").onclick = () => { S.panel = "files"; $("app").classList.remove("no-side"); renderSide(); };
$("file").onchange = (e) => takeFiles(e.target.files);
addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); saveDraft(); } });
addEventListener("dragover", (e) => { if ([...e.dataTransfer.types].some((t) => t === "Files" || t === "application/x-kaagaz-sample")) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; $("drop").hidden = false; } });
addEventListener("dragleave", (e) => { if (!e.relatedTarget) $("drop").hidden = true; });
addEventListener("dragend", () => { $("drop").hidden = true; });
addEventListener("drop", (e) => {
  e.preventDefault(); $("drop").hidden = true;
  const s = S.samples.find((x) => x.file === e.dataTransfer.getData("application/x-kaagaz-sample"));
  if (s) upload(s.file, s.text); else takeFiles(e.dataTransfer.files);
}, true);
$("split-grip").onpointerdown = (e) => {
  const r = $("work").getBoundingClientRect();
  const move = (ev) => { $("editor").style.flexBasis = `${Math.min(80, Math.max(15, ((ev.clientX - r.left) / r.width) * 100))}%`; };
  const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); };
  e.preventDefault(); addEventListener("pointermove", move); addEventListener("pointerup", up);
};
addEventListener("beforeunload", (e) => { if ([...S.files.values()].some((f) => f.key.startsWith("svc:") && dirty(f))) e.preventDefault(); });

async function boot() {
  window.require.config({ paths: { vs: new URL("vendor/monaco/vs", location.href).href } });
  await new Promise((ok) => window.require(["vs/editor/editor.main"], ok));
  monaco = window.monaco;
  await document.fonts.load("14px JBMono");
  monaco.editor.defineTheme("kaagaz", { base: "vs-dark", inherit: true, colors: { "editor.background": "#1a1b1c", "editorLineNumber.foreground": "#5b6166", "editor.lineHighlightBackground": "#232527", "editorGutter.background": "#1a1b1c", "editor.selectionBackground": "#24507a", "editorIndentGuide.background1": "#2a2d2f" },
    rules: [{ token: "type", foreground: "4fd08a" }, { token: "string", foreground: "ff9a52" }, { token: "string.yaml", foreground: "ff9a52" }, { token: "number", foreground: "4aa8ff" }, { token: "keyword", foreground: "c58af9" }, { token: "comment", foreground: "7b8388" }] });
  editor = monaco.editor.create($("editor"), { model: null, theme: "kaagaz", fontFamily: "JBMono, Anek, Consolas, monospace", fontSize: 14, lineHeight: 24, minimap: { enabled: false }, automaticLayout: true, scrollBeyondLastLine: false, smoothScrolling: true, padding: { top: 12 }, tabSize: 2, renderLineHighlight: "line", unicodeHighlight: { ambiguousCharacters: false, invisibleCharacters: false, nonBasicASCII: false } });
  canvas = new Canvas({ select, add: addItem });
  setView(S.view); renderSide(); renderDock();
  const sess = await api("studio/session").catch(() => ({}));
  S.demoLogin = !!sess.demo; S.role = sess.role;
  $("role").textContent = S.role === "demo" ? "Demo user" : "";
  S.appUrl = sess.app_url || `${location.protocol}//${location.hostname}:8012/`;
  $("app-link").href = S.appUrl;
  if (sess.locked && !sess.ok) return unlock();
  await loadServices();
  S.samples = await api("studio/samples").catch(() => []);
  renderSide(); connect();
}
boot();
