// 셸: TEXTOM 처럼 왼쪽 메뉴(접기 가능)·상단 제목·오른쪽 메뉴, hash 라우터, 새 창 전용 화면(bare)
import { $, $$, api, toast } from "./util.js";
import * as dashboard from "./dashboard.js";
import * as collect from "./collect.js";
import * as datasets from "./datasets.js";
import * as refine from "./refine.js";
import * as cleans from "./cleans.js";
import * as analyze from "./analyze.js";
import * as consolePage from "./console.js";
import * as textom from "./textom.js";
import * as edit from "./edit.js";
import * as dict from "./dict.js";
import * as custom from "./custom.js";
import * as preview from "./preview.js";
import * as research from "./research.js";
import * as researchImport from "./research_import.js";
import * as youtubeComments from "./youtube_comments.js";
import * as academic from "./academic.js";
import * as monitors from "./monitors.js";
import * as discovery from "./discovery.js";
import * as media from "./media.js";
import * as answers from "./answers.js";

// group: 왼쪽 메뉴 대분류, bare: 사이드바·헤더 없는 새 창 화면
const ROUTES = {
  answers: { title: "근거 기반 답변", page: answers, group: "collect" },
  media: { title: "미디어 전사·프레임 OCR", page: media, group: "collect" },
  discovery: { title: "문서·자막 탐색", page: discovery, group: "collect" },
  monitors: { title: "자동 모니터링", page: monitors, group: "collect" },
  academic: { title: "학술 관계·비교", page: academic, group: "collect" },
  research: { title: "연구·근거", page: research },
  "research-import": { title: "리뷰·커뮤니티 가져오기", page: researchImport, group: "collect" },
  "youtube-comments": { title: "YouTube 댓글 수집", page: youtubeComments, group: "collect" },
  dashboard: { title: "대시보드", page: dashboard },
  collect: { title: "데이터 수집", page: collect, group: "collect" },
  collects: { title: "수집리스트", page: datasets, group: "collect" },
  refine: { title: "데이터 전처리", page: refine, group: "refine" },
  cleans: { title: "정제리스트", page: cleans, group: "refine" },
  edit: { title: "키워드 정제", page: edit, bare: true },
  analyze: { title: "데이터 분석", page: analyze },
  console: { title: "데이터 분석 콘솔", page: consolePage, bare: true },
  custom: { title: "커스터마이징", page: custom },
  dict: { title: "사용자사전", page: dict },
  textom: { title: "TEXTOM 계정", page: textom },
  preview: { title: "데이터 미리보기", page: preview, bare: true },
};

export function go(route, params = {}) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ""));
  location.hash = `#/${route}${q.toString() ? "?" + q : ""}`;
}

let current = null;
function render() {
  const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
  const name = ROUTES[path] ? path : "collect";  // TEXTOM: 첫 화면(/)은 데이터 수집, 로고는 대시보드
  const route = ROUTES[name];
  const params = Object.fromEntries(new URLSearchParams(query || ""));
  current?.leave?.();
  current = route.page;
  $("#header_name").textContent = route.title;
  document.title = `${route.title} · acrawl`;
  document.body.classList.toggle("bare", Boolean(route.bare));
  const active = route.menu || name;
  $$("#gnb a[data-route]").forEach((a) => a.classList.toggle("on", a.dataset.route === active));
  $$("#gnb a[data-group]").forEach((a) => a.classList.toggle("on", a.dataset.group === route.group));
  $("#util_menu").hidden = true;
  const old = $("#main"), main = old.cloneNode(false);  // 화면마다 새 요소: 이전 화면의 리스너와 늦게 끝난 그리기는 떨어져 나간 요소에 남는다
  old.replaceWith(main);
  main.dataset.page = name;
  Promise.resolve(current.render(main, params)).catch((e) => toast(e.message, true)).finally(() => attachAside(main));
  attachAside(main);
}

/* ── 오른쪽 패널 접기 (TEXTOM #btn_aside · aside_blind), 상태 기억 ── */
const ASIDE_KEY = "acrawl.aside_blind";
function attachAside(main) {
  const box = main.querySelector(":scope > .split, :scope > .with-aside");
  if (!box || box.querySelector(":scope > .btn_aside")) return;
  try { box.classList.toggle("aside_blind", localStorage.getItem(ASIDE_KEY) === "1"); } catch { /* 무시 */ }
  const btn = document.createElement("button");
  btn.className = "btn_aside";
  btn.title = "오른쪽 패널 접기/펼치기";
  btn.innerHTML = '<i class="fas fa-angle-right"></i>';
  btn.onclick = () => {
    box.classList.toggle("aside_blind");
    try { localStorage.setItem(ASIDE_KEY, box.classList.contains("aside_blind") ? "1" : "0"); } catch { /* 무시 */ }
  };
  box.append(btn);
}

/* ── 왼쪽 메뉴 접기 (TEXTOM gnb_blind), 상태 기억 ── */
const wrap = $("#wrap");
const GNB_KEY = "acrawl.gnb_blind";
try { wrap.classList.toggle("gnb_blind", localStorage.getItem(GNB_KEY) === "1"); } catch { /* 저장소를 못 쓰면 펼친 채로 */ }
$("#btn_gnb").onclick = () => {
  wrap.classList.toggle("gnb_blind");
  try { localStorage.setItem(GNB_KEY, wrap.classList.contains("gnb_blind") ? "1" : "0"); } catch { /* 무시 */ }
};

/* ── 오른쪽 위 메뉴 (TEXTOM 계정 메뉴 자리: 사용자사전 · TEXTOM 계정) ── */
const menu = $("#util_menu");
$("#util_btn").onclick = (e) => {
  e.stopPropagation();
  menu.hidden = !menu.hidden;
  $("#util_btn").setAttribute("aria-expanded", String(!menu.hidden));
};
document.addEventListener("click", (e) => { if (!menu.hidden && !e.target.closest(".util")) menu.hidden = true; });

window.addEventListener("hashchange", render);
// TEXTOM 계정 기능은 서버에서 ACRAWL_TEXTOM=1 일 때만 켜진다 (꺼져 있으면 404)
fetch("/api/textom/session").then(async (res) => {
  if (res.status === 404) { delete ROUTES.textom; if (location.hash.startsWith("#/textom")) go("dashboard"); return; }
  $("#textom_menu").hidden = false;
  const el = $("#session_state");
  if (res.ok) { el.textContent = `${(await res.json()).user_id} 연결됨`; el.className = "ok"; } else el.textContent = "미연결";
}, () => {});
render();
