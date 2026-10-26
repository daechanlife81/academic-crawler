// 데이터 분석 콘솔 (새 창, TEXTOM /analyze_/{sv_no}/{menu}): 어두운 머리띠 · 메뉴바 · 하위 탭 · 왼쪽/오른쪽 패널 · 데이터 정보 서랍
import { $, $$, api, esc, emptyHtml, openWin, fmtSize, disposeCharts } from "./util.js";
import { ctx, loadState } from "./console_parts.js";
import { groupsOf } from "./cleans.js";
import { POS } from "./analyze.js";
import * as word from "./console_word.js";
import * as net from "./console_net.js";
import * as jobs from "./console_jobs.js";

// TEXTOM 콘솔 메뉴 (순서·이름)
export const MENUS = {
  word: { name: "단어분석", subs: { freq: "단어 빈도", ngram: "N-gram", tfidf: "TF-IDF", series: "시계열" } },
  topic: { name: "토픽 분석", subs: { perf: "최적 토픽 성능", lda: "LDA 토픽모델링" } },
  matrix: { name: "매트릭스", subs: { mode1: "1-Mode", mode2: "2-Mode" } },
  network: { name: "네트워크 분석", subs: { attr: "전체 네트워크", centrality: "중심성", ego: "에고네트워크", shortest: "최단경로", concor: "CONCOR", cluster: "클러스터링" } },
  qap: { name: "QAP 가설검정", subs: { corr: "QAP 상관분석", reg: "QAP 회귀분석" } },
  senti: { name: "감성분석", subs: { doc: "문서분류", word: "감성어휘", aspect: "속성별 감성" } },
};
const PAGES = {
  word: word.pages, topic: jobs.topicPages, matrix: net.matrixPages, network: net.networkPages, qap: jobs.qapPages, senti: jobs.sentiPages,
};
const ANALYZER = { kiwi: "Kiwi", en_token: "영문 토큰" };
const DRAWER_KEY = "acrawl.console_drawer";

export function leave() { disposeCharts(document.body); }

export async function render(main, params) {
  const meta = params.ds ? await api(`/api/datasets/${params.ds}`).catch(() => null) : null;
  if (!main.isConnected) return;  // 기다리는 사이 다른 화면을 열었다 (app.js 가 화면마다 #main 을 새로 만든다): ctx 를 건드리지 않는다
  const ver = meta?.versions.find((x) => x.v === +params.v);
  if (!ver) { main.innerHTML = emptyHtml("분석할 정제 데이터를 찾을 수 없습니다. 데이터 분석 화면에서 다시 열어 주세요."); return; }
  const menu = MENUS[params.m] ? params.m : "word";
  const sub = MENUS[menu].subs[params.s] ? params.s : Object.keys(MENUS[menu].subs)[0];
  const group = groupsOf(meta).find((g) => g.versions.some((x) => x.v === ver.v));
  Object.assign(ctx, { ds: meta.id, v: ver.v, meta: { ...meta, name: group?.name || meta.name }, ver, sub: `${menu}_${sub}`, cache: {} });
  document.title = `${MENUS[menu].subs[sub]} · 데이터 분석 콘솔`;
  const href = (m, s) => `#/console?ds=${meta.id}&v=${ver.v}&m=${m}${s ? `&s=${s}` : ""}`;
  const subs = Object.entries(MENUS[menu].subs);
  let drawerOpen = false;
  try { drawerOpen = localStorage.getItem(DRAWER_KEY) === "1"; } catch { /* 무시 */ }
  main.innerHTML = `<div class="console_page">
    <header class="console_head"><a class="c_logo" href="#/analyze?ds=${meta.id}&v=${ver.v}" title="데이터 분석">acr<b>awl</b></a>
      <a class="c_home" href="#/dashboard" title="대시보드"><i class="fas fa-home"></i></a><span class="c_title">데이터 분석 콘솔</span></header>
    <nav class="console_menu">${Object.entries(MENUS).map(([k, m]) => `<a href="${href(k)}" class="${k === menu ? "on" : ""}">${m.name}</a>`).join("")}</nav>
    <div class="console_wrap ${drawerOpen ? "drawer_open" : ""}">
      <div class="console_main">
        <div class="tab_fd c_subs n${subs.length}">${subs.map(([k, n]) => `<a href="${href(menu, k)}" class="${k === sub ? "on" : ""}">${n}</a>`).join("")}</div>
        <div class="console_body"><section class="c_panel left" id="c_left"></section><section class="c_panel right" id="c_right"></section></div>
      </div>
      <aside class="data_drawer"><button class="drawer_btn" title="데이터 정보"><i class="fas fa-angle-left"></i></button>
        <div class="drawer_body"><div class="box_top"><h2>데이터 정보</h2><span class="right">
            <button class="btn lavender" data-raw><i class="fas fa-eye"></i> 원문</button><button class="btn lavender" data-tok><i class="fas fa-eye"></i> 정제</button></span></div>
          <section class="pd20"><p class="drawer_name">▸ ${esc(ctx.meta.name)}</p>
          <table class="tbl02 aside_view">
            <tr><th>용량</th><td>${fmtSize(meta.size)}</td></tr><tr><th>수집일</th><td>${esc(meta.created.slice(0, 10))}</td></tr>
            <tr><th>형태소분석</th><td>${esc(ANALYZER[ver.analyzer] || (ver.options?.source ? "TEXTOM" : "-"))}</td></tr>
            <tr><th>분석품사</th><td>${esc((ver.options?.pos || []).map((k) => Object.fromEntries(POS)[k] || k).join(", ") || "-")}</td></tr>
            <tr><th>정제일</th><td>${esc((ver.updated || ver.created).slice(0, 10))}</td></tr>
            <tr><th>정제버전</th><td>${group ? group.versions.findIndex((x) => x.v === ver.v) + 1 : ver.v}</td></tr>
          </table></section></div></aside>
    </div></div>`;
  $(".drawer_btn", main).onclick = () => {
    const wrap = $(".console_wrap", main);
    wrap.classList.toggle("drawer_open");
    try { localStorage.setItem(DRAWER_KEY, wrap.classList.contains("drawer_open") ? "1" : "0"); } catch { /* 무시 */ }
  };
  $("[data-raw]", main).onclick = () => openWin("preview", { ds: meta.id }, "preview", 1300, 900);
  $("[data-tok]", main).onclick = () => openWin("preview", { ds: meta.id, v: ver.v }, "preview", 1300, 900);
  const left = $("#c_left", main), right = $("#c_right", main);
  if (menu === "senti" && sub === "aspect") {
    left.innerHTML = `<div class="pd20"><h3>속성별 감성 · 연구 근거</h3><p>속성을 정의하고 전송 문장·마스킹·사용량을 확인한 뒤 분석합니다.</p><a class="btn mint" href="#/research?ds=${meta.id}&v=${ver.v}">이 버전으로 연구·근거 열기</a></div>`;
    right.innerHTML = `<div class="pd20"><p>문장 판정, 원문 근거, 검토 메모와 실행 스냅샷을 함께 보존합니다.</p></div>`;
    return;
  }
  const saved = await loadState();
  if (!main.isConnected) return;  // 화면 함수는 ctx 가 제 화면일 때만 시작한다 (불러오는 동안의 저장이 다른 화면에 가지 않게)
  try {
    await PAGES[menu][sub](left, right, saved);
  } catch (e) {
    left.insertAdjacentHTML("beforeend", emptyHtml(e.message));
  }
}
