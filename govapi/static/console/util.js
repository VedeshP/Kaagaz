// Small helpers shared by the Studio modules.
export const $ = (id) => document.getElementById(id);
export const icon = (name, cls = "") => `<svg class="i ${cls}" aria-hidden="true"><use href="icons.svg#${name}"/></svg>`;

/** Element builder: strings go in as text, never as HTML. */
export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") el.className = v;
    else if (k === "icon") el.insertAdjacentHTML("beforeend", icon(...[].concat(v)));
    else if (k.startsWith("on")) el[k] = v;
    else if (k === "value") el.value = v;
    else if (v !== undefined && v !== null && v !== false) el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(3).filter((x) => x !== null && x !== undefined && x !== false));
  return el;
}

// /console/ on its own, /gov/console/ in the single container: the API is one level up either way.
export const BASE = new URL("..", location.href).pathname;

export async function api(path, opts = {}) {
  const r = await fetch(BASE + path, opts);
  const text = await r.text();
  let data = text;
  try { data = JSON.parse(text); } catch {}
  if (!r.ok) throw Object.assign(new Error(data?.detail?.message || (typeof data?.detail === "string" ? data.detail : r.statusText)), { status: r.status, data });
  return data;
}
export const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });

let toastTimer;
export function toast(msg) {
  const t = $("toast");
  t.textContent = msg; t.classList.add("on");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("on"), 3600);
}
export function confirmBox(title, text, yes, { bad = false } = {}) {
  return new Promise((done) => {
    const d = $("dlg");
    let answer = false;
    d.replaceChildren(h("h2", {}, title), h("p", {}, text), h("div", { class: "row" },
      h("button", { class: "btn", onclick: () => d.close() }, "Cancel"),
      h("button", { class: `btn ${bad ? "bad" : "go"}`, onclick: () => { answer = true; d.close(); } }, yes)));
    d.onclose = () => done(answer);
    d.showModal();
  });
}
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
export const ACTIONS = ["questions", "required_documents", "eligibility", "precheck", "submit"];
