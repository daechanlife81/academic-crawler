// 셸: 사이드바 메뉴, hash 라우터, TEXTOM 세션 표시
import { $, $$, api, toast } from "./util.js";
import * as collect from "./collect.js";
import * as datasets from "./datasets.js";
import * as refine from "./refine.js";
import * as cleans from "./cleans.js";
import * as analyze from "./console.js";
import * as textom from "./textom.js";
import * as edit from "./edit.js";
import * as dict from "./dict.js";
import * as custom from "./custom.js";

const ROUTES = {
  collect: { title: "데이터 수집", page: collect },
  collects: { title: "수집리스트", page: datasets },
  refine: { title: "데이터 전처리", page: refine },
  cleans: { title: "정제리스트", page: cleans },
  edit: { title: "키워드 정제", page: edit, menu: "cleans" },
  dict: { title: "사용자사전", page: dict },
  custom: { title: "커스터마이징", page: custom },
  analyze: { title: "데이터 분석 콘솔", page: analyze },
  textom: { title: "TEXTOM 계정", page: textom },
};

export function go(route, params = {}) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ""));
  location.hash = `#/${route}${q.toString() ? "?" + q : ""}`;
}

let current = null;
function render() {
  const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
  const name = ROUTES[path] ? path : "collect";
  const params = Object.fromEntries(new URLSearchParams(query || ""));
  current?.leave?.();
  current = ROUTES[name].page;
  $("#page-title").textContent = ROUTES[name].title;
  document.title = `${ROUTES[name].title} · acrawl`;
  $$("#lnb a[data-route]").forEach((a) => a.classList.toggle("on", a.dataset.route === (ROUTES[name].menu || name)));
  document.body.classList.remove("lnb-open");
  const main = $("#main");
  main.innerHTML = "";
  main.dataset.page = name;
  Promise.resolve(current.render(main, params)).catch((e) => toast(e.message, true));
  window.scrollTo(0, 0);
}

window.addEventListener("hashchange", render);
$("#menu-btn").onclick = () => document.body.classList.toggle("lnb-open");
$("#lnb-dim").onclick = () => document.body.classList.remove("lnb-open");
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("#modal [data-close]")?.click(); });

api("/api/textom/session").then(
  (s) => { const p = $("#session-pill"); p.textContent = `TEXTOM ${s.user_id}`; p.className = "pill ok"; },
  () => { const p = $("#session-pill"); p.textContent = "TEXTOM 미연결"; p.className = "pill off"; },
);
render();
