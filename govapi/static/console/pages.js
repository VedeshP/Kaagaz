// Full-page views: the officer's application inbox and the rejection insights.
import { api, h, toast } from "./util.js";

const when = (t) => new Date(t).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const words = (s) => String(s).replaceAll("_", " ");

export async function page(kind, box, ctx) {
  box.replaceChildren(h("h1", {}, kind === "apps" ? "Applications" : "Insights"), h("p", {}, "Loading…"));
  try { await (kind === "apps" ? applications(box, ctx) : insights(box)); } catch (e) {
    if (e.status === 401) return ctx.unlock();
    box.replaceChildren(h("h1", {}, "Could not load"), h("p", {}, e.message), h("div", { class: "row" }, h("button", { class: "btn", onclick: () => page(kind, box, ctx) }, "Try again")));
  }
}

async function applications(box, ctx, open = null) {
  const list = await api("applications");
  if (!list.length) return box.replaceChildren(h("h1", {}, "Applications"), h("p", {}, "None yet. They arrive here when a citizen submits by voice."));
  const detail = h("div");
  const body = h("tbody", {}, list.map((a) => h("tr", { tabindex: 0, class: a.id === open ? "on" : "", onclick: (e) => show(a, e.currentTarget), onkeydown: (e) => e.key === "Enter" && show(a, e.currentTarget) },
    h("td", {}, a.applicant_name, h("br"), h("small", { style: "color:var(--dim)" }, a.id)), h("td", {}, words(a.service_id)), h("td", {}, h("span", { class: `pill ${a.status}` }, words(a.status))), h("td", {}, when(a.created_at)))));
  function show(a, row) {
    body.querySelectorAll(".on").forEach((r) => r.classList.remove("on")); row?.classList.add("on");
    const reason = h("textarea", { id: "reason", placeholder: "What should the citizen fix? This is read out to them." });
    const decide = async (status) => {
      if (status === "rejected" && !reason.value.trim()) { reason.focus(); return toast("Write the reason before rejecting."); }
      try {
        await api(`applications/${a.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status, reason: reason.value.trim() || null, officer: "Studio officer" }) });
        toast(`${a.id}: ${words(status)}.`); applications(box, ctx, a.id);
      } catch (e) { if (e.status === 401) ctx.unlock(); else toast(e.message); }
    };
    const issues = a.precheck?.issues || [];
    detail.replaceChildren(h("div", { class: "card" }, h("h3", {}, a.applicant_name), h("dl", { class: "kv" }, [["Number", a.id], ["Status", words(a.status)], a.reason && ["Reason", a.reason], a.certificate && ["Certificate", a.certificate.CertificateID]].filter(Boolean).flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]))),
      h("div", { class: "card" }, h("h3", {}, "Decision"), h("label", { for: "reason" }, "Reason"), reason, h("div", { class: "row" },
        h("button", { class: "btn go", onclick: () => decide("approved") }, "Approve"), h("button", { class: "btn", onclick: () => decide("under_review") }, "Under review"), h("button", { class: "btn bad", onclick: () => decide("rejected") }, "Reject"))),
      issues.length ? h("div", { class: "card" }, h("h3", {}, "Pre-check notes"), issues.map((i) => h("p", { style: "margin-top:6px" }, i.message_en || i.reason))) : "",
      h("div", { class: "card" }, h("h3", {}, "Answers"), h("dl", { class: "kv" }, Object.entries(a.payload.answers || {}).flatMap(([k, v]) => [h("dt", {}, words(k)), h("dd", {}, typeof v === "object" ? JSON.stringify(v) : String(v))]))),
      h("div", { class: "card" }, h("h3", {}, "Documents"), h("dl", { class: "kv" }, Object.entries(a.payload.documents || {}).flatMap(([k, v]) => [h("dt", {}, words(k)), h("dd", {}, [v.name || v.head_name || v.account_holder || v.deceased_name, v.address].filter(Boolean).join(", ") || "read")]))));
  }
  box.replaceChildren(h("h1", {}, "Applications"), h("div", { class: "split" }, h("table", {}, h("thead", {}, h("tr", {}, ["Applicant", "Service", "Status", "Received"].map((x) => h("th", {}, x)))), body), detail));
  const i = Math.max(0, list.findIndex((a) => a.id === open));
  show(list[i], body.children[i]);
}

async function insights(box) {
  const d = await api("analytics/rejections");
  const bars = (rows, name) => {
    const top = Math.max(1, ...rows.map((r) => r.count));
    return rows.length ? h("div", { class: "bars" }, rows.slice(0, 8).map((r) => h("div", { class: "bar", title: r.reason || r.code }, h("span", {}, name(r)), h("b", {}, r.count), h("div", {}, h("i", { style: `width:${(100 * r.count) / top}%` })))))
      : h("p", {}, "Nothing recorded yet.");
  };
  const tidy = (r) => r.reason.replace(/^([a-z_]+):/, (_, k) => `${words(k)}: `).replaceAll("~", " and ");
  box.replaceChildren(h("h1", {}, "Where applications go wrong"),
    h("div", { class: "stats" }, [[d.prechecks_total, "pre-checks run"], [d.precheck_failures_total, "problems caught before submission"], [d.officer_rejections_total, "rejected by officers"]].map(([n, t]) => h("div", {}, h("b", {}, n), h("span", {}, t)))),
    h("div", { class: "split" }, h("div", { class: "card" }, h("h3", {}, "Caught before submission"), bars(d.precheck_failures_by_reason, tidy)),
      h("div", { class: "card" }, h("h3", {}, "Officer rejections"), bars(d.officer_rejections_by_reason, (r) => r.reason))));
}
