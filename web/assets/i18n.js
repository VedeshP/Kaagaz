// Hindi first; English on request. Elements carry both texts in data-hi / data-en (trusted, static markup).
let lang = "hi";
try { lang = localStorage.getItem("kaagaz.lang") || "hi"; } catch {}
const listeners = [];

export const getLang = () => lang;
export const t = (hi, en) => (lang === "hi" ? hi : en);

export function apply(root = document) {
  document.documentElement.lang = lang;
  root.querySelectorAll("[data-hi]").forEach((el) => { el.innerHTML = el.dataset[lang]; });
  root.querySelectorAll("[data-ph-hi]").forEach((el) => { el.placeholder = lang === "hi" ? el.dataset.phHi : el.dataset.phEn; });
}
export function setLang(next) {
  lang = next;
  try { localStorage.setItem("kaagaz.lang", next); } catch {}
  apply();
  listeners.forEach((f) => f(next));
}
export const onLang = (f) => listeners.push(f);

/** Point every [data-studio] link at the Studio (same origin in one container, port 8010 in Compose). */
export async function linkStudio() {
  let url = "";
  try { url = (await (await fetch("/app-config")).json()).studio_url; } catch {}
  if (!url) url = `${location.protocol}//${location.hostname}:8010/console/`;
  document.querySelectorAll("[data-studio]").forEach((a) => { a.href = url; });
}
