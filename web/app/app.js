import { apply, getLang, onLang, setLang, t } from "/assets/i18n.js";
import { audioContext, listen, speak, speakLevel, stopSpeaking } from "./audio.js";
import { aurora } from "./aurora.js";

const $ = (id) => document.getElementById(id);
const body = document.body;
const icon = (name) => `<svg class="i" aria-hidden="true"><use href="/assets/icons.svg#${name}"/></svg>`;
/** Element builder: text goes in as text, never as HTML. */
function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") el.className = v;
    else if (k === "icon") el.insertAdjacentHTML("beforeend", icon(v));
    else if (k.startsWith("on")) el[k] = v;
    else if (v !== undefined && v !== null && v !== false) el.setAttribute(k, v);
  }
  el.append(...kids.flat().filter((x) => x !== null && x !== undefined && x !== false));
  return el;
}

const S = { id: null, session: null, busy: false, live: false, mic: null, mode: "idle", gen: 0, greeting: null,
  services: [], seen: null, uploads: {}, checklist: null };

const LABELS = {
  applicant_name: ["नाम", "Name"], father_or_husband_name: ["पिता / पति", "Father / husband"], dob: ["जन्म तिथि", "Date of birth"],
  gender: ["लिंग", "Gender"], district: ["ज़िला", "District"], tehsil: ["तहसील", "Tehsil"], village_or_ward: ["गाँव / वार्ड", "Village / ward"],
  address_line: ["पता", "Address"], pincode: ["पिन कोड", "PIN code"], pin: ["पिन कोड", "PIN code"], area_type: ["इलाका", "Area"],
  annual_income: ["सालाना आय", "Yearly income"], income_source: ["कमाई का ज़रिया", "Income source"], income_sources: ["कमाई का ज़रिया", "Income source"],
  occupation: ["काम", "Occupation"], mobile: ["मोबाइल", "Mobile"], purpose: ["किस लिए", "Purpose"], age: ["उम्र", "Age"],
  husband_name: ["पति का नाम", "Husband's name"], husband_death_date: ["देहांत की तारीख", "Date of death"], remarried: ["दूसरी शादी", "Remarried"],
  other_pension: ["दूसरी पेंशन", "Other pension"], has_income_certificate: ["आय प्रमाण पत्र", "Income certificate"],
  name: ["नाम", "Name"], name_hi: ["नाम (हिंदी)", "Name (Hindi)"], address: ["पता", "Address"], head_name: ["मुखिया", "Head of family"],
  id_number: ["संख्या", "Number"], card_number: ["कार्ड संख्या", "Card number"], issue_date: ["जारी तिथि", "Issue date"],
  relation: ["संबंध", "Relation"], state: ["राज्य", "State"], members: ["सदस्य", "Members"],
  aadhaar: ["आधार कार्ड", "Aadhaar card"], ration_card: ["राशन कार्ड", "Ration card"], salary_slip: ["वेतन पर्ची", "Salary slip"],
  self_declaration: ["स्व-घोषणा पत्र", "Self-declaration"], income_certificate: ["आय प्रमाण पत्र", "Income certificate"],
  death_certificate: ["मृत्यु प्रमाण पत्र", "Death certificate"], bank_passbook: ["बैंक पासबुक", "Bank passbook"], photo: ["फ़ोटो", "Photo"],
};
const label = (k) => (LABELS[k] ? t(...LABELS[k]) : k.replaceAll("_", " "));
const VALUES = { rural: ["गाँव", "Rural"], urban: ["शहर", "Urban"], male: ["पुरुष", "Male"], female: ["महिला", "Female"], agriculture: ["खेती", "Farming"], true: ["हाँ", "Yes"], false: ["नहीं", "No"] };
function show(v) {
  if (Array.isArray(v)) return v.map((x) => (typeof x === "object" && x ? x.name_hi && getLang() === "hi" ? x.name_hi : x.name_en || x.name || Object.values(x).join(" ") : show(x))).join(", ");
  if (v && typeof v === "object") return Object.values(v).map(show).join(", ");
  const key = String(v).toLowerCase();
  return VALUES[key] ? t(...VALUES[key]) : String(v ?? "");
}

// ---------- server ----------
async function api(path, opts) {
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(data.message || r.statusText), { status: r.status, data });
  return data;
}
const post = (path, data) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });

async function start() {
  const s = await post("/session", { lang: getLang() });
  S.id = s.session_id; S.session = s.session; S.greeting = s;
  try { sessionStorage.setItem("kaagaz.session", S.id); } catch {}
  renderPanel();
}
async function ready() { if (!S.id) await start(); }

// ---------- thread ----------
const thread = $("thread");
function add(el) { body.classList.add("talking"); thread.append(el); scroll(); return el; }
function scroll() { requestAnimationFrame(() => $("main").scrollTo({ top: 1e6, behavior: "smooth" })); }
function botLine(text, url) {
  return add(h("div", { class: "bot", icon: "logo" }, h("div", {}, h("p", {}, text),
    h("button", { class: "icon say", icon: "volume-2", "aria-label": t("फिर सुनें", "Play again"),
      onclick: () => { if (S.live) say(text, url); else speak(url, text, getLang(), quiet); } }))));
}
const quiet = { progress() {}, start() {}, end() {} };

/** Send one turn (text and/or uploads, or a recorded clip) and show everything that comes back. */
async function turn({ text = "", uploads = [], clip = null }) {
  if (S.busy) return;
  S.busy = true;
  const gen = S.gen;
  stopSpeaking();
  if (text) add(h("div", { class: "me" }, text));
  const wait = add(h("div", { class: "bot wait", icon: "logo" }, h("p", {}, uploads.length ? t("कागज़ पढ़ रहा हूँ…", "Reading your papers…") : t("सोच रहा हूँ…", "Thinking…"))));
  mode("thinking");
  try {
    await ready();
    let res;
    if (clip) {
      const fd = new FormData();
      fd.append("audio", clip, "clip.wav"); fd.append("session_id", S.id); fd.append("lang", getLang());
      res = await api("/voice", { method: "POST", body: fd });
      wait.before(h("div", { class: "me" }, res.transcript.text));
    } else {
      const send = () => post("/chat", { session_id: S.id, text, lang: getLang(), uploads });
      try { res = await send(); } catch (e) {
        if (e.status !== 404) throw e;                // the server restarted and forgot this session
        await start(); res = await send();
      }
    }
    if (gen !== S.gen) return;
    wait.remove();
    S.session = res.session;
    const early = res.events.filter((e) => e.type === "prerequisite" || e.type === "document");
    early.forEach(renderEvent);
    botLine(res.reply, res.audio_url);
    res.events.filter((e) => !early.includes(e)).forEach(renderEvent);
    renderPanel(); scroll();
    S.busy = false;
    say(res.reply, res.audio_url);
  } catch (e) {
    if (gen !== S.gen) return;
    wait.remove();
    S.busy = false;
    const msg = e.data?.error === "no_speech" ? e.message
      : e.status === 429 ? t("अभी बहुत लोग पूछ रहे हैं। एक मिनट बाद फिर कोशिश कीजिए।", "Too many requests. Please try again in a minute.")
      : t("सर्वर से बात नहीं हो पाई। इंटरनेट देखकर फिर भेजिए।", "Could not reach the server. Check the connection and send again.");
    botLine(msg, e.data?.audio_url);
    if (text && e.status !== 429) $("text").value = text, inputChanged();
    mode(S.live ? "paused" : "idle");
    if (S.live) caption(msg);
  } finally { if (gen === S.gen) S.busy = false; }
}

/** Speak the reply; in a live conversation, listen again afterwards. */
function say(text, url) {
  const gen = S.gen;
  const words = S.live ? captionWords(text) : [];
  speak(url, text, getLang(), {
    start: () => gen === S.gen && mode("speaking"),
    progress: (k) => { const n = Math.ceil(k * words.length); words.forEach((w, i) => w.classList.toggle("on", i < n)); },
    end: () => {
      if (gen !== S.gen) return;
      if (!S.live) return mode("idle");
      if (body.dataset.hold) return mode("paused");
      hear();
    },
  });
}

// ---------- live conversation ----------
const STATE = { listening: ["सुन रहा हूँ", "Listening"], connecting: ["माइक जोड़ रहा हूँ…", "Connecting the mic…"], thinking: ["सोच रहा हूँ", "Thinking"],
  speaking: ["", ""], paused: ["बोलने के लिए माइक दबाइए", "Press the mic to talk"], record: ["बोलिए, फिर माइक दबाकर रोकिए", "Speak, then press the mic to send"], idle: ["", ""] };
function mode(m) {
  S.mode = m; body.dataset.mode = m;
  $("state").textContent = m === "speaking" ? t("रोकने के लिए माइक दबाइए", "Press the mic to interrupt") : t(...STATE[m]);
  const use = { paused: "mic-off", listening: "mic", connecting: "mic", record: "square", speaking: "pause", thinking: "mic", idle: "mic" }[m];
  $("l-mic").innerHTML = icon(use);
}
function caption(text, tail = false) { const c = h("span", { class: tail ? "tail" : "" }, text); $("caption").replaceChildren(c); }
function captionWords(text) {
  const span = h("span"), words = [];
  for (const w of text.split(/\s+/)) { const el = h("span", { class: "w" }, w); words.push(el); span.append(el, " "); }
  $("caption").replaceChildren(span);
  if (!words.length) return words;
  // Long replies: keep the word being spoken in view.
  const box = $("caption");
  span.style.display = "block";
  box.style.justifyContent = box.scrollHeight > box.clientHeight + 2 ? "flex-start" : "";
  const seen = new MutationObserver(() => { const on = span.querySelectorAll(".on"); const l = on[on.length - 1]; if (l && span.isConnected) box.scrollTop = Math.max(0, l.offsetTop - span.offsetTop - box.clientHeight * 0.55); else if (!span.isConnected) seen.disconnect(); });
  seen.observe(span, { subtree: true, attributes: true, attributeFilter: ["class"] });
  return words;
}

async function hear() {
  if (S.mic || S.busy) return;
  const gen = S.gen;
  stopSpeaking(); mode("connecting"); $("caption").style.justifyContent = ""; caption("");
  S.mic = { stop() {}, cancel() { this.dead = true; }, level: () => 0 };
  const placeholder = S.mic;
  const gone = () => { S.mic = null; };
  try {
    const mic = await listen(getLang(), {
      state: (s) => { if (gen === S.gen && S.mic) mode(s); },
      partial: (text) => { if (gen === S.gen) S.live ? caption(text, true) : ($("text").value = text); },
      final: (text) => { if (gen === S.gen) { if (S.live) caption(text); else { $("text").value = ""; inputChanged(); } turn({ text }); } },
      clip: (clip) => { if (gen === S.gen) turn({ clip }); },
      end: (reason) => {
        if (S.mic === mic || S.mic === placeholder) gone();
        dictating();
        if (gen !== S.gen) return;
        if (reason === "denied") denied();
        else if (reason !== "final" && reason !== "clip") mode(S.live ? "paused" : "idle");
      },
    });
    if (placeholder.dead || gen !== S.gen) return mic.cancel();
    if (S.mic === placeholder) S.mic = mic;
    dictating();
  } catch (e) { gone(); dictating(); denied(e); }
}
function denied(e) {
  const none = e?.name === "NotFoundError" || !navigator.mediaDevices;
  const msg = none ? t("माइक नहीं मिला। आप टाइप कर सकते हैं।", "No microphone found. You can type instead.")
    : t("माइक की अनुमति नहीं मिली। ब्राउज़र में अनुमति दीजिए या टाइप कीजिए।", "The microphone is blocked. Allow it in the browser, or type.");
  if (S.live) { mode("paused"); caption(msg); } else { mode("idle"); botLine(msg); }
}
const dictating = () => $("dictate").classList.toggle("rec", !!S.mic && !S.live);

const glow = aurora($("aurora"), () => ({
  speaking: S.mode === "speaking",
  level: S.mode === "speaking" ? speakLevel() : S.mic ? Math.max(0.06, S.mic.level()) : S.mode === "thinking" ? 0.16 + 0.1 * Math.sin(performance.now() / 260) : 0.02 }));

async function goLive() {
  audioContext();                                    // inside the click, so sound is allowed
  S.live = true; body.classList.add("live"); $("live").hidden = false; glow.start();
  S.mic?.cancel(); S.mic = null;
  const first = !thread.childElementCount;
  try { await ready(); } catch { mode("paused"); return caption(t("सर्वर से बात नहीं हो पाई।", "Could not reach the server.")); }
  if (!S.live) return;
  if (first) { botLine(S.greeting.greeting, S.greeting.greeting_audio_url); say(S.greeting.greeting, S.greeting.greeting_audio_url); }
  else hear();
}
function endLive(focus = false) {
  S.live = false; S.mic?.cancel(); S.mic = null; stopSpeaking(); mode("idle");
  body.classList.remove("live"); $("live").hidden = true; setTimeout(() => S.live || glow.stop(), 700);
  if (focus) $("text").focus();
}
$("go-live").onclick = goLive;
$("l-end").onclick = () => endLive();
$("l-keys").onclick = () => endLive(true);
$("l-photo").onclick = () => pickDoc();
$("l-mic").onclick = () => {
  if (S.mode === "listening" || S.mode === "record") S.mic?.stop();
  else if (S.mode === "connecting") { S.mic?.cancel(); S.mic = null; mode("paused"); }
  else if (S.mode === "speaking" || S.mode === "paused" || S.mode === "idle") { stopSpeaking(); hear(); }
};
addEventListener("keydown", (e) => { if (e.key === "Escape" && S.live && !$("pick").open) endLive(); });

// ---------- composer ----------
function inputChanged() {
  const has = !!$("text").value.trim();
  $("send").hidden = !has; $("go-live").hidden = has; $("dictate").hidden = has && !S.mic;
}
$("text").oninput = inputChanged;
$("composer").onsubmit = (e) => {
  e.preventDefault();
  audioContext();
  const text = $("text").value.trim();
  if (!text || S.busy) return;
  S.mic?.cancel(); S.mic = null; dictating();
  $("text").value = ""; inputChanged(); turn({ text });
};
$("dictate").onclick = () => { if (S.mic) S.mic.stop(); else { audioContext(); hear(); } };
$("attach").onclick = () => pickDoc();

// ---------- papers ----------
function docChoices() {
  const out = [];
  for (const d of S.checklist || []) {
    if (d.one_of?.length) d.one_of.forEach((o) => out.push({ id: o.id, name: t(o.name_hi, o.name_en) || label(o.id) }));
    else out.push({ id: d.id, name: t(d.name_hi, d.name_en) || label(d.id) });
  }
  const list = out.length ? out : ["aadhaar", "ration_card", "salary_slip", "self_declaration", "income_certificate", "death_certificate", "bank_passbook"].map((id) => ({ id, name: label(id) }));
  return [...new Map(list.map((d) => [d.id, d])).values()];
}
function dialog(title, ...kids) {
  const d = $("pick");
  d.replaceChildren(h("h3", {}, title), ...kids, h("div", { style: "margin-top:16px;text-align:right" }, h("button", { class: "btn", onclick: () => d.close() }, t("बंद करें", "Close"))));
  body.dataset.hold = "1";                           // do not listen while a picker is open
  d.onclose = () => { delete body.dataset.hold; };
  if (!d.open) d.showModal();
  return d;
}
function pickDoc() {
  S.mic?.cancel(); S.mic = null; if (S.live) mode("paused");
  const d = dialog(t("कौन सा कागज़ है?", "Which paper is it?"), h("div", { class: "list" }, docChoices().map((c) =>
    h("button", { class: "btn", icon: "file-text", onclick: () => { d.close(); chooseFile(c.id, true); } }, c.name))));
}
function chooseFile(docType, now = false) {
  const f = $("file");
  f.value = "";
  f.onchange = () => f.files[0] && uploadDoc(f.files[0], docType, now);
  f.click();
}
async function uploadDoc(file, docType, now = false) {
  try {
    await ready();
    const fd = new FormData();
    fd.append("file", file, file.name || "photo.jpg"); fd.append("session_id", S.id); fd.append("doc_type", docType);
    const up = await api("/upload", { method: "POST", body: fd });
    S.uploads[docType] = { image_id: up.image_id, doc_type: docType, url: URL.createObjectURL(file) };
    if (now) return sendUploads();
    if (!S.loading) renderChecklist();
  } catch (e) {
    botLine(e.status === 400 ? t("यह फ़ोटो नहीं खुली। JPEG या PNG फ़ोटो भेजिए।", "That photo could not be opened. Send a JPEG or PNG.")
      : t("फ़ोटो नहीं पहुँची। फिर कोशिश कीजिए।", "The photo did not arrive. Please try again."));
  }
}
function sendUploads() {
  const ups = Object.values(S.uploads);
  if (!ups.length || S.busy) return;
  add(h("div", { class: "me" }, h("div", { class: "chips" }, ups.map((u) => h("img", { class: "thumb", src: u.url, alt: label(u.doc_type) })))));
  S.uploads = {};
  S.mic?.cancel(); S.mic = null;
  turn({ uploads: ups.map(({ image_id, doc_type }) => ({ image_id, doc_type })) });
}

let checklistEl = null;
function renderChecklist() {
  const docs = S.checklist;
  if (!docs || !checklistEl) return;
  const rows = docs.map((d) => {
    const ids = d.one_of?.length ? d.one_of.map((o) => o.id) : [d.id];
    const up = ids.map((id) => S.uploads[id]).find(Boolean);
    const have = d.have || up || ids.some((id) => S.session?.documents?.[id]);
    const choose = () => {
      if (ids.length === 1) return chooseFile(ids[0]);
      const p = dialog(t("कौन सा कागज़ है?", "Which paper is it?"), h("div", { class: "list" }, d.one_of.map((o) =>
        h("button", { class: "btn", onclick: () => { p.close(); chooseFile(o.id); } }, t(o.name_hi, o.name_en) || label(o.id)))));
    };
    return h("div", { class: `row${have ? " have" : ""}`, icon: have ? "circle-check" : "file-text" },
      h("div", { class: "grow" }, t(d.name_hi, d.name_en) || label(d.id), d.optional ? h("small", {}, t("ज़रूरी नहीं", "Optional")) : null),
      up ? h("img", { class: "thumb", src: up.url, alt: "" }) : null,
      h("button", { class: "btn", icon: "camera", onclick: choose }, have ? t("बदलें", "Change") : t("फ़ोटो", "Photo")));
  });
  const n = Object.keys(S.uploads).length;
  checklistEl.replaceChildren(h("h3", {}, t("ये कागज़ चाहिए", "Papers needed")), ...rows,
    n ? h("button", { class: "btn pri", onclick: sendUploads }, t(`${n} फ़ोटो भेजें`, `Send ${n} photo${n > 1 ? "s" : ""}`)) : "",
    h("div", {}, h("small", { style: "color:var(--dim)" }, t("असली कागज़ की जगह नमूना इस्तेमाल करें:", "Try it with a specimen person:")),
      h("div", { class: "chips", style: "margin-top:8px" }, S.people.map((p) =>
        h("button", { class: "btn", onclick: (e) => specimen(p, e.currentTarget) }, t(p.name_hi, p.name_en))))));
}
async function specimen(p, btn) {
  if (S.loading) return;
  S.loading = true; S.uploads = {};                 // one person's papers at a time
  btn.parentElement.querySelectorAll("button").forEach((b) => { b.disabled = true; });
  try {
  const wanted = new Set(docChoices().map((d) => d.id));
  for (const d of p.documents.filter((d) => wanted.has(d.doc_type) && !d.phone_photo)) {
    const blob = await (await fetch(d.url)).blob();
    await uploadDoc(new File([blob], "specimen.png", { type: "image/png" }), d.doc_type);
  }
  } finally { S.loading = false; }
  renderChecklist();
}

// ---------- events ----------
function issueCard(e) {
  const real = e.issues.filter((i) => !["missing_document", "missing_field", "missing_answer"].includes(i.code));
  if (e.ok && !real.length) return h("div", { class: "card ok" }, h("div", { class: "issue", icon: "circle-check" }, h("div", {}, t("सब कागज़ सही हैं।", "All papers match."))));
  if (!real.length) return null;
  return h("div", { class: `card ${real.some((i) => i.severity === "error") ? "err" : "warn"}` }, real.map((i) => {
    const text = t(i.fix_hi, i.fix_en) || i.message_en;
    const d = i.details || {};
    return h("div", { class: `issue ${i.severity}`, icon: i.severity === "error" ? "circle-alert" : "triangle-alert" },
      h("div", {}, text, d.left_value && d.right_value ? h("div", { class: "pair" }, [[d.left, d.left_value], [d.right, d.right_value]].map(([k, v]) =>
        h("span", {}, `${label(String(k).split(".")[0])}: ${v}`))) : null),
      h("button", { class: "icon", icon: "volume-2", "aria-label": t("सुनें", "Listen"), onclick: async () => {
        const r = await fetch("/tts", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, lang: getLang() }) }).catch(() => null);
        speak(r?.ok ? URL.createObjectURL(await r.blob()) : null, text, getLang(), quiet);
      } }));
  }));
}
const EVENTS = {
  prerequisite: (e) => h("div", { class: "card warn" }, h("h3", {}, t("पहले यह काम", "First things first")), h("p", {}, t(e.message_hi, e.message_en) || e.first)),
  checklist: (e) => { S.checklist = e.documents; checklistEl?.remove(); checklistEl = h("div", { class: "card" }); renderChecklist(); return checklistEl; },
  location: ({ location: l }) => {
    if (!l) return null;
    const name = (p) => t(p.name_hi || p.name_en, p.name_en);
    const place = [l.subdistrict, l.district].filter(Boolean).map(name).join(", ");
    if (!place && !l.village_candidates?.length) return null;
    return h("div", { class: "card" }, h("div", { class: "row", icon: "map-pin" }, h("div", { class: "grow" }, place || t("कौन सी जगह?", "Which place?"))),
      l.needs_choice && l.village_candidates?.length ? h("div", { class: "chips" }, l.village_candidates.slice(0, 6).map((v) =>
        h("button", { class: "btn", onclick: () => turn({ text: name(v) }) }, name(v)))) : null);
  },
  document: ({ doc_id, document: d }) => {
    const facts = Object.entries(d.fields || {}).filter(([k, v]) => v !== null && v !== "" && !k.endsWith("_hi") && !(Array.isArray(v) && !v.length)).slice(0, 7);
    if (!facts.length) return null;
    return h("div", { class: "card" }, h("h3", {}, label(doc_id)),
      d.doc_type_matches === false ? h("p", { style: "color:var(--warn)" }, t("यह कागज़ अलग लग रहा है। एक बार देख लीजिए।", "This looks like a different paper. Please check.")) : null,
      h("dl", { class: "facts", style: "margin:0" }, facts.flatMap(([k, v]) => [h("dt", {}, label(k)), h("dd", { class: (d.low_confidence || []).includes(k) ? "low" : "" }, show(v))])));
  },
  issues: issueCard,
  application: (e) => h("div", { class: "card ok" }, h("h3", {}, t("आवेदन जमा हो गया", "Application submitted")), h("div", { class: "big-no" }, e.application.id),
    h("dl", { class: "facts", style: "margin:0" }, [
      [t("कार्यालय", "Office"), e.next_steps?.authority], [t("फ़ीस", "Fee"), e.next_steps?.fee_inr != null ? `₹${e.next_steps.fee_inr}` : null],
      [t("समय", "Time"), e.next_steps?.sla_days ? t(`लगभग ${e.next_steps.sla_days} दिन`, `about ${e.next_steps.sla_days} days`) : null],
    ].filter(([, v]) => v != null).flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, String(v))])),
    e.pdf_url ? h("a", { class: "btn pri", href: e.pdf_url, target: "_blank", icon: "download" }, t("PDF खोलें", "Open PDF")) : null),
  pdf: () => null,
  status: ({ status: s }) => s?.id ? h("div", { class: `card ${s.status === "rejected" ? "err" : s.status === "approved" ? "ok" : ""}` }, h("h3", {}, t(s.status_hi, s.status.replaceAll("_", " "))),
    h("div", {}, s.id), s.reason ? h("p", {}, s.reason) : null) : null,
  answers: () => null,
  error: () => null,
};
function renderEvent(e) { const el = EVENTS[e.type]?.(e); if (el) add(el); }

// ---------- side panel ----------
const STAGES = [["start", "काम चुनना", "Choose service"], ["collecting_answers", "जानकारी", "Details"], ["collecting_documents", "कागज़", "Papers"], ["prechecking", "जाँच", "Check"], ["submitted", "जमा", "Submitted"]];
function renderPanel() {
  const s = S.session || {}, at = { ready: 3 }[s.stage] ?? Math.max(0, STAGES.findIndex(([k]) => k === s.stage));
  const svc = S.services.find((x) => x.id === s.service_id);
  const answers = Object.entries(s.answers || {});
  const docs = Object.keys(s.documents || {});
  $("panel").replaceChildren(h("h2", {}, svc ? t(svc.name_hi, svc.name_en) : t("मेरा आवेदन", "My application")),
    h("ul", { class: "steps" }, STAGES.map(([, hi, en], i) => h("li", { class: i < at || s.stage === "submitted" ? "done" : i === at ? "now" : "" }, t(hi, en)))),
    answers.length ? h("div", {}, h("h3", {}, t("जो मैंने नोट किया", "What I have noted")), h("dl", { class: "facts", style: "margin:0" }, answers.flatMap(([k, v]) => [h("dt", {}, label(k)), h("dd", {}, show(v))])))
      : h("p", { class: "muted" }, t("आपकी बताई जानकारी यहाँ दिखेगी।", "What you tell me will appear here.")),
    docs.length ? h("div", {}, h("h3", {}, t("कागज़", "Papers")), docs.map((d) => h("div", { class: "row have", icon: "circle-check" }, h("div", { class: "grow" }, label(d))))) : "",
    s.application ? h("div", {}, h("h3", {}, t("आवेदन संख्या", "Application number")), h("div", { class: "big-no" }, s.application.id), s.pdf_url ? h("a", { class: "btn", href: s.pdf_url, target: "_blank", icon: "download" }, "PDF") : "") : "");
}
function panel(open) { body.classList.toggle("panel", open); $("panel-btn").setAttribute("aria-expanded", open); }
$("panel-btn").onclick = () => panel(!body.classList.contains("panel"));

// ---------- home: services appear here the moment a department publishes them ----------
const ICONS = { income_certificate: "file-text", widow_pension: "shield-check", old_age_pension: "house", domicile_certificate: "map-pin" };
const ASK = { hi: (s) => `मुझे ${s.name_hi} के लिए आवेदन करना है।`, en: (s) => `I want to apply for ${s.name_en}.` };
function renderHome(fresh = new Set()) {
  const items = S.services.map((s) => h("button", { class: fresh.has(s.id) ? "fresh" : "", onclick: () => { audioContext(); turn({ text: ASK[getLang()](s) }); } },
    h("span", {}, t(s.name_hi, s.name_en)), h("span", { icon: ICONS[s.id] || "file-text" })));
  items.push(h("button", { onclick: () => { $("text").value = t("मेरे आवेदन की स्थिति बताइए, संख्या: ", "Status of my application number: "); inputChanged(); $("text").focus(); } },
    h("span", {}, t("मेरा आवेदन कहाँ पहुँचा?", "Where is my application?")), h("span", { icon: "clock" })));
  items.push(h("button", { onclick: goLive }, h("span", {}, t("बोलकर बात करें", "Talk by voice")), h("span", { icon: "audio-lines" })));
  $("suggest").replaceChildren(...items);
}
async function pollServices() {
  if (!document.hidden) try {
    const { services } = await api("/live-services");
    const key = JSON.stringify(services);
    if (key !== S.seen) {
      const old = new Set(S.services.map((s) => s.id));
      const fresh = new Set(S.seen ? services.filter((s) => !old.has(s.id)).map((s) => s.id) : []);
      S.seen = key; S.services = services;
      renderHome(fresh); renderPanel();
    }
  } catch {}
  setTimeout(pollServices, 2500);
}

// ---------- boot ----------
function langLabel() { $("lang").textContent = getLang() === "hi" ? "EN" : "हिं"; $("lang").setAttribute("aria-label", getLang() === "hi" ? "Switch to English" : "हिंदी में बदलें"); }
$("lang").onclick = () => setLang(getLang() === "hi" ? "en" : "hi");
onLang(() => { langLabel(); renderHome(); renderPanel(); renderChecklist(); if (!thread.childElementCount) S.id = null; if (S.live) { S.mic?.cancel(); S.mic = null; mode("paused"); } });
$("new").onclick = () => {
  S.gen++; endLive(); Object.assign(S, { id: null, session: null, busy: false, uploads: {}, checklist: null });
  checklistEl = null; thread.replaceChildren(); body.classList.remove("talking"); renderHome(); renderPanel();
};
S.people = [];
api("/specimens").then((p) => { S.people = p; renderChecklist(); }).catch(() => {});
apply(); langLabel(); inputChanged(); renderHome(); panel(innerWidth > 1180); renderPanel(); pollServices();
if (location.hash === "#live") $("go-live").focus();
