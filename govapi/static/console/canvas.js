// The flow canvas: rule file -> its sections -> MCP compiler -> generated tools -> voice agent.
import { $, ACTIONS, h } from "./util.js";

export const SECTIONS = [
  { key: "questions", title: "Questions", icon: "message-circle", c: "#4aa8ff", name: (x) => x?.key, note: (x) => x?.type },
  { key: "required_docs", title: "Documents", icon: "scan-text", c: "#c58af9", name: (x) => x?.id, note: (x) => (x?.optional ? "optional" : "") },
  { key: "checks", title: "Checks", icon: "shield-check", c: "#ff9a52", name: (x) => x?.type, note: (x) => x?.severity },
  { key: "eligibility", title: "Eligibility", icon: "scale", c: "#ffc555", name: (x) => `${x?.field ?? "?"} ${x?.op ?? ""} ${Array.isArray(x?.value) ? "[…]" : x?.value ?? ""}`, note: () => "" },
  { key: "form_fields", title: "Form", icon: "list-checks", c: "#ff85a8", name: (x) => x?.key, note: () => "" },
];
const SHOWN = 4, DENSE = 560; // below this canvas height the sections start folded
const TOOL_ICON = { questions: "message-circle", required_documents: "files", eligibility: "scale", precheck: "shield-check", submit: "send" };

export class Canvas {
  constructor(on) {
    this.on = on;                       // callbacks: select(sel), add(section)
    this.el = $("canvas"); this.world = $("world"); this.svg = $("edges");
    this.view = { x: 40, y: 30, k: 1 };
    this.nodes = new Map(); this.edges = []; this.moved = {}; this.expanded = {};
    this.gestures();
    new ResizeObserver(() => {
      const dense = this.el.clientHeight < DENSE;
      if (this.model && dense !== this.wasDense) this.render(this.model);
      this.wasDense = dense;
      if (this.auto) this.fit();
    }).observe(this.el);
  }

  // ---------- content ----------
  /** m: {id, title, status, version, spec, live:Set(tool names), sel, badPaths:Set, compiling} */
  render(m) {
    const fresh = this.model?.file !== m.file;
    this.model = m;
    if (fresh) { this.moved = {}; this.expanded = {}; }
    const was = new Set([...this.nodes].filter(([, n]) => n.classList.contains("live")).map(([k]) => k));
    this.nodes.forEach((n) => n.remove()); this.nodes.clear(); this.edges = [];
    const spec = m.spec || {};
    this.node("file", { cls: "src out", c: "#ff9a52", icon: "file-code", title: m.title, small: m.status === "published" ? `Live, version ${m.version}` : m.status === "draft" ? `Draft, version ${m.version}` : "Not uploaded yet", sel: { kind: "file" } });
    for (const p of Array.isArray(spec.prerequisites) ? spec.prerequisites : [])
      this.node(`pre:${p}`, { cls: "src out", c: "#9aa3a8", icon: "git-branch", title: p, small: "Needed first", sel: { kind: "pre", id: p } });
    for (const s of SECTIONS) this.section(s, Array.isArray(spec[s.key]) ? spec[s.key] : []);
    const on = m.status === "published";
    this.node("mcp", { cls: `out ${on ? "live" : ""} ${m.compiling ? "busy" : ""}`, c: "#4fd08a", icon: "plug", title: "MCP server", small: m.compiling ? "Building tools" : on ? "Serving this file" : "Waiting for publish", sel: { kind: "mcp" } });
    for (const a of ACTIONS) {
      const name = `${m.id || "service"}__${a}`, live = m.live.has(name);
      const key = `tool:${a}`;
      this.node(key, { cls: `out tool ${live ? "live" : "ghost"} ${live && was.size && !was.has(key) && !fresh ? "pop" : ""}`, c: "#4fd08a", icon: TOOL_ICON[a], title: `__${a}`, small: live ? "Live tool" : "Appears on publish", sel: { kind: "tool", name } });
    }
    this.node("agent", { cls: m.live.has(`${m.id}__questions`) ? "live" : "ghost", c: "#4aa8ff", icon: "audio-lines", title: "Voice agent", small: "Speaks to citizens in Hindi", sel: { kind: "agent" } });
    const L = (a, b, lit) => this.edges.push({ a, b, lit });
    for (const p of Array.isArray(spec.prerequisites) ? spec.prerequisites : []) L(`pre:${p}`, "file", false);
    for (const s of SECTIONS) { L("file", s.key, on); L(s.key, "mcp", on); }
    for (const a of ACTIONS) { const live = m.live.has(`${m.id}__${a}`); L("mcp", `tool:${a}`, live); L(`tool:${a}`, "agent", live); }
    this.layout();
    if (fresh) this.auto = true;
    if (this.auto) this.fit();
  }

  node(id, { cls = "", c, icon, title, small, sel, body }) {
    const isSel = this.model.sel && JSON.stringify(this.model.sel) === JSON.stringify(sel);
    const el = h("div", { class: `node ${cls} ${isSel ? "sel" : ""}`, style: `--c:${c}`, tabindex: 0, role: "button" },
      h("header", { icon }, h("div", {}, h("b", { title }, title || "untitled"), h("small", {}, small))), body || null);
    el.onkeydown = (e) => { if (e.key === "Enter") this.on.select(sel); };
    el.dataset.id = id; el._sel = sel;
    this.world.append(el); this.nodes.set(id, el);
    return el;
  }

  section(s, items) {
    const open = this.expanded[s.key], list = open ? items : items.slice(0, this.el.clientHeight < DENSE ? 0 : SHOWN), dense = this.el.clientHeight < DENSE;
    const sel = this.model.sel;
    const body = [list.length ? h("ul", {}, list.map((x, i) => h("li", {
      class: `${sel?.kind === "item" && sel.section === s.key && sel.index === i ? "sel" : ""} ${this.model.badPaths.has(`${s.key}.${i}`) ? "bad" : ""}`,
      "data-i": i }, h("code", {}, String(s.name(x) ?? "unnamed")), h("small", {}, s.note(x) || "")))) : null,
      items.length > list.length || (open && items.length) ? h("button", { class: "add", "data-more": 1 }, open ? "Show less" : dense ? `Show ${items.length}` : `${items.length - SHOWN} more`) : null,
      (open || !dense) && h("button", { class: "add", "data-add": 1 }, `+ Add ${{ questions: "question", required_docs: "document", checks: "check", eligibility: "rule", form_fields: "field" }[s.key]}`)];
    const el = this.node(s.key, { cls: "out", c: s.c, icon: s.icon, title: s.title, small: `${items.length} ${items.length === 1 ? "entry" : "entries"}`, sel: { kind: "section", section: s.key }, body });
    el.onclick = (e) => {
      const li = e.target.closest("li");
      if (this.dragged) return;
      if (li) this.on.select({ kind: "item", section: s.key, index: +li.dataset.i });
      else if (e.target.dataset.add) this.on.add(s.key);
      else if (e.target.dataset.more) { this.expanded[s.key] = !open; this.render(this.model); }
    };
  }

  // ---------- layout ----------
  layout() {
    const size = (id) => this.nodes.get(id)?.offsetHeight || 60;
    const pos = {};
    const column = (ids, x, gap) => { let y = 0; for (const id of ids) { pos[id] = [x, y]; y += size(id) + gap; } return y - gap; };
    const secs = SECTIONS.map((s) => s.key), tools = ACTIONS.map((a) => `tool:${a}`);
    const pres = [...this.nodes.keys()].filter((k) => k.startsWith("pre:"));
    const hs = column(secs, 262, 18), ht = column(tools, 786, 20), mid = hs / 2;
    const shift = (ids, dy) => ids.forEach((id) => { pos[id][1] += dy; });
    shift(tools, mid - ht / 2);
    pos.file = [pres.length ? 0 : 0, mid - size("file") / 2];
    pres.forEach((p, i) => { pos[p] = [0, pos.file[1] - 110 * (pres.length - i) - 20]; });
    pos.mcp = [524, mid - size("mcp") / 2];
    pos.agent = [1048, mid - size("agent") / 2];
    for (const [id, el] of this.nodes) {
      const [x, y] = this.moved[id] || pos[id];
      el._x = x; el._y = y; el.style.left = `${x}px`; el.style.top = `${y}px`;
    }
    this.draw();
  }
  curve(e) {
    const a = this.nodes.get(e.a), b = this.nodes.get(e.b);
    if (!a || !b) return "";
    if (e.a.startsWith("pre:")) { const x = a._x + 98; return `M${x} ${a._y + a.offsetHeight}L${b._x + 98} ${b._y}`; }
    const x1 = a._x + a.offsetWidth, y1 = a._y + 31.5, x2 = b._x, y2 = b._y + 31.5, d = Math.max(34, Math.abs(x2 - x1) * 0.5);
    return `M${x1} ${y1}C${x1 + d} ${y1} ${x2 - d} ${y2} ${x2} ${y2}`;
  }
  draw() {
    this.svg.replaceChildren(...this.edges.map((e) => {
      const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
      p.setAttribute("d", this.curve(e)); p.setAttribute("class", e.lit ? "lit" : "ghost");
      return p;
    }));
  }

  /** A pulse of light along the edges that match. */
  pulse(match) {
    for (const e of this.edges.filter(match)) {
      const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
      p.setAttribute("d", this.curve(e)); p.setAttribute("class", "run"); p.style.animationDuration = ".7s";
      p.addEventListener("animationend", () => p.remove());
      this.svg.append(p);
    }
  }
  flash(id) {
    const n = this.nodes.get(id);
    if (!n) return;
    n.classList.remove("call"); void n.offsetWidth; n.classList.add("call");
  }

  // ---------- pan, zoom, drag ----------
  place() {
    const { x, y, k } = this.view;
    this.world.style.transform = `translate(${x}px,${y}px) scale(${k})`;
    this.el.style.backgroundPosition = `${x}px ${y}px`; this.el.style.backgroundSize = `${22 * k}px ${22 * k}px`;
  }
  fit() {
    const ns = [...this.nodes.values()];
    if (!ns.length || !this.el.clientWidth) return;
    const x0 = Math.min(...ns.map((n) => n._x)), y0 = Math.min(...ns.map((n) => n._y));
    const x1 = Math.max(...ns.map((n) => n._x + n.offsetWidth)), y1 = Math.max(...ns.map((n) => n._y + n.offsetHeight));
    const pad = 26, k = Math.min(1, (this.el.clientWidth - pad * 2) / (x1 - x0), (this.el.clientHeight - pad * 2) / (y1 - y0));
    this.view = { k, x: (this.el.clientWidth - (x1 - x0) * k) / 2 - x0 * k, y: (this.el.clientHeight - (y1 - y0) * k) / 2 - y0 * k };
    this.place();
  }
  zoom(f, cx = this.el.clientWidth / 2, cy = this.el.clientHeight / 2) {
    const v = this.view, k = Math.min(1.8, Math.max(0.2, v.k * f));
    v.x = cx - (cx - v.x) * (k / v.k); v.y = cy - (cy - v.y) * (k / v.k); v.k = k;
    this.auto = false; this.place();
  }
  gestures() {
    const el = this.el;
    el.addEventListener("wheel", (e) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      if (e.ctrlKey || e.metaKey) this.zoom(Math.exp(-e.deltaY * 0.004), e.clientX - r.left, e.clientY - r.top);
      else { this.view.x -= e.shiftKey ? e.deltaY : e.deltaX; this.view.y -= e.shiftKey ? 0 : e.deltaY; this.auto = false; this.place(); }
    }, { passive: false });
    el.addEventListener("pointerdown", (e) => {
      if (e.button || e.target.closest(".cv-tools")) return;
      const n = e.target.closest(".node");
      const start = { x: e.clientX, y: e.clientY, vx: this.view.x, vy: this.view.y, nx: n?._x, ny: n?._y };
      this.dragged = false;
      const move = (ev) => {
        const dx = ev.clientX - start.x, dy = ev.clientY - start.y;
        if (!this.dragged && Math.hypot(dx, dy) < 5) return;
        if (!this.dragged) { this.dragged = true; if (!n) { el.classList.add("pan"); this.auto = false; } }
        if (n) {
          n._x = start.nx + dx / this.view.k; n._y = start.ny + dy / this.view.k;
          this.moved[n.dataset.id] = [n._x, n._y];
          n.style.left = `${n._x}px`; n.style.top = `${n._y}px`; this.draw();
        } else { this.view.x = start.vx + dx; this.view.y = start.vy + dy; this.place(); }
      };
      const up = () => {
        removeEventListener("pointermove", move); removeEventListener("pointerup", up); removeEventListener("pointercancel", up);
        el.classList.remove("pan");
        if (!this.dragged) { if (n && !e.target.closest("li,button")) this.on.select(n._sel); else if (!n) this.on.select(null); }
        setTimeout(() => { this.dragged = false; });
      };
      addEventListener("pointermove", move); addEventListener("pointerup", up); addEventListener("pointercancel", up);
    });
    $("zoom-in").onclick = () => this.zoom(1.2);
    $("zoom-out").onclick = () => this.zoom(1 / 1.2);
    $("zoom-fit").onclick = () => { this.auto = true; this.fit(); };
  }
}
