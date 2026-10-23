// 커스터마이징 (TEXTOM 커스터마이징): 시각화 10종 · 시각화 파일 업로드 · 시각화 설정 · 이미지 다운로드
import { $, $$, api, esc, toast, withBusy, downloadUrl, openModal } from "./util.js";
import * as C from "./charts.js";

const INPUT_NOTE = {
  wordcloud: "A열 단어, B열 값(빈도·TF-IDF 등)", bar: "A열 단어, B열 값", pie: "A열 항목, B열 값", treemap: "A열 단어, B열 값",
  line: "A열 기간, B열부터 계열별 값 (시계열 다운로드 그대로)", ngramnet: "A열 N-gram(띄어쓰기로 구분), B열 빈도", wordtree: "A열 N-gram, B열 빈도",
  matrix: "1-Mode·2-Mode 매트릭스 (첫 열 단어, 첫 행 단어)", network: "1-Mode 매트릭스, 또는 A열 출발·B열 도착·C열 가중치 엣지리스트",
  ego: "1-Mode 매트릭스 또는 엣지리스트 + 에고 단어",
};
const DEFAULTS = {
  wordcloud: { count: 100, palette: "기본", shape: "circle", minSize: 12, maxSize: 64, rotate: false },
  bar: { count: 30, palette: "기본", horizontal: true, labels: true, multi: false },
  pie: { count: 10, palette: "기본", donut: true, labels: true },
  treemap: { count: 50, palette: "기본", fontSize: 13 },
  line: { palette: "기본", area: true },
  ngramnet: { count: 50, palette: "기본", layout: "force", minEdge: 0, maxNode: 40 },
  wordtree: { palette: "기본", root: "", branches: 8, fontSize: 13 },
  matrix: { palette: "기본", diagonal: false },
  network: { palette: "기본", layout: "force", minEdge: null, maxNode: 40 },
  ego: { palette: "기본", layout: "force", ego: "", minEdge: 0, maxNode: 40 },
};
const state = { type: "wordcloud", table: null, source: "", settings: {} };
let chart = null;

export function leave() { chart?.dispose(); chart = null; }

export function render(main) {
  const sent = sessionStorage.getItem("acrawl-custom");
  if (sent) {
    try { Object.assign(state, JSON.parse(sent)); } catch { /* 무시 */ }
    sessionStorage.removeItem("acrawl-custom");
  }
  main.innerHTML = `<div class="custom-grid">
    <nav class="card custom-types" aria-label="시각화 종류">${Object.entries(C.CUSTOM_TYPES).map(([k, v]) => `<button data-t="${k}" class="${k === state.type ? "on" : ""}">${v}</button>`).join("")}</nav>
    <div>
      <section class="card"><div class="card-head"><h3>시각화 결과 <small id="c-src"></small></h3>
        <div class="tools"><button class="btn sm gray" id="c-big">⌕ 크게보기</button><button class="btn sm gray" id="c-png">⤓ 다운로드</button></div></div>
        <div class="chart-box"><div class="chart tall" id="c-chart"></div><div class="chart-empty" id="c-empty"><span class="ico-list">☰</span><p>시각화 파일을 올리거나 예시파일로 시작하세요.</p></div></div></section>
      <section class="card"><div class="card-head"><h3>시각화 파일 업로드</h3></div>
        <div class="upload-row"><input type="file" id="c-file" accept=".xlsx,.xls,.csv" aria-label="시각화 파일"><button class="btn violet sm" id="c-apply">적용</button>
          <button class="btn sm" id="c-example">예시파일 다운로드</button><button class="btn sm" id="c-demo">예시로 그려보기</button></div>
        <p class="note">추출한 단어를 Excel 파일(xlsx·csv)로 업로드 해보세요. <b id="c-note"></b><br>분석 콘솔의 다운로드 파일을 그대로 쓸 수 있고, 콘솔 시각화의 [커스터마이징] 버튼으로 바로 보낼 수도 있습니다.</p></section>
      <section class="card"><div class="card-head"><h3>시각화 설정 <button class="link" id="c-reset" title="기본값으로">↻</button></h3></div>
        <div class="settings-body" id="c-settings"></div></section>
    </div></div>`;
  $$(".custom-types button", main).forEach((b) => (b.onclick = () => { state.type = b.dataset.t; $$(".custom-types button", main).forEach((x) => x.classList.toggle("on", x === b)); sync(); }));
  $("#c-apply", main).onclick = () => {
    const file = $("#c-file", main).files[0];
    if (!file) return toast("시각화 파일을 고르세요", true);
    withBusy($("#c-apply", main), async () => {
      const fd = new FormData();
      fd.append("file", file);
      state.table = await api("/api/tablefile", { method: "POST", body: fd });
      state.source = file.name;
      sync();
    });
  };
  $("#c-example", main).onclick = () => downloadUrl(`/api/custom/example/${state.type}`);
  $("#c-demo", main).onclick = () => withBusy($("#c-demo", main), async () => {
    const blob = await (await fetch(`/api/custom/example/${state.type}`)).blob();
    const fd = new FormData();
    fd.append("file", new File([blob], "example.xlsx"));
    state.table = await api("/api/tablefile", { method: "POST", body: fd });
    state.source = "예시파일";
    sync();
  });
  $("#c-reset", main).onclick = () => { state.settings[state.type] = { ...DEFAULTS[state.type] }; sync(); };
  $("#c-png", main).onclick = () => (chart ? save(chart) : toast("시각화 결과가 없습니다", true));
  $("#c-big", main).onclick = () => {
    if (!chart) return toast("시각화 결과가 없습니다", true);
    let big;
    const { body } = openModal(`${C.CUSTOM_TYPES[state.type]} 크게 보기`, `<div class="chart big"></div><div class="actions"><button class="btn gray" data-png>⤓ 다운로드</button></div>`, () => big?.dispose());
    big = echarts.init($(".chart", body));
    big.setOption(option(), true);
    $("[data-png]", body).onclick = () => save(big);
  };
  $("#c-settings", main).addEventListener("input", (e) => {
    const k = e.target.dataset.k;
    if (!k) return;
    const s = settings();
    s[k] = e.target.type === "checkbox" ? e.target.checked : e.target.type === "range" || e.target.type === "number" ? +e.target.value : e.target.value;
    const out = e.target.parentElement.querySelector("output");
    if (out) out.textContent = e.target.value;
    draw();
  });
  sync();
}

const settings = () => (state.settings[state.type] ??= { ...DEFAULTS[state.type] });
const option = () => C.custom(state.type, state.table, settings());

function save(c) {
  const bg = settings().background;
  Object.assign(document.createElement("a"), { href: c.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: bg === "transparent" ? "transparent" : "#fff" }),
    download: `${settings().title || C.CUSTOM_TYPES[state.type]}.png` }).click();
}

function sync() {
  $("#c-note").textContent = `형식: ${INPUT_NOTE[state.type]}`;
  $("#c-src").textContent = state.source ? `· ${state.source}` : "";
  drawSettings();
  draw();
}

function draw() {
  const box = $("#c-chart");
  if (!state.table) { $("#c-empty").hidden = false; chart?.clear(); return; }
  try {
    const o = option();
    $("#c-empty").hidden = true;
    if (!chart) chart = echarts.init(box);
    chart.setOption(o, true);
  } catch (e) {
    chart?.clear();
    $("#c-empty").hidden = false;
    $("#c-empty p").textContent = `이 파일로는 ${C.CUSTOM_TYPES[state.type]}을(를) 그릴 수 없습니다: ${e.message}`;
  }
}

function drawSettings() {
  const s = settings(), t = state.type, ctl = [];
  const range = (k, label, min, max, step = 1) => `<label>${label} <input type="range" data-k="${k}" min="${min}" max="${max}" step="${step}" value="${s[k] ?? min}"> <output>${s[k] ?? min}</output></label>`;
  const check = (k, label) => `<label class="chk"><input type="checkbox" data-k="${k}" ${s[k] ? "checked" : ""}> ${label}</label>`;
  const select = (k, label, opts) => `<label>${label} <select data-k="${k}">${Object.entries(opts).map(([v, n]) => `<option value="${esc(v)}" ${String(s[k]) === v ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label>`;
  ctl.push(`<label>제목 <input data-k="title" value="${esc(s.title || "")}" placeholder="(없음)"></label>`,
    select("palette", "색상", Object.fromEntries(Object.keys(C.PALETTES).map((p) => [p, p]))),
    select("background", "배경", { "": "흰색", transparent: "투명 (PNG)" }));
  if ("count" in s) ctl.push(range("count", "개수", 3, t === "wordcloud" ? 300 : 100));
  if (t === "wordcloud") ctl.push(select("shape", "모양", C.SHAPES), range("minSize", "최소 글자", 8, 30), range("maxSize", "최대 글자", 30, 140), check("rotate", "회전"));
  if (t === "bar") ctl.push(check("horizontal", "가로 막대"), check("labels", "값 표시"), check("multi", "여러 색"));
  if (t === "pie") ctl.push(check("donut", "도넛"), check("labels", "라벨"));
  if (t === "treemap" || t === "wordtree") ctl.push(range("fontSize", "글자 크기", 9, 24));
  if (t === "line") ctl.push(check("area", "면적 채우기 (계열 1개일 때)"));
  if (t === "matrix") ctl.push(check("diagonal", "대각선 포함"));
  if (["ngramnet", "network", "ego"].includes(t)) {
    ctl.push(select("layout", "레이아웃", { force: "힘 배치", circular: "원형" }), range("maxNode", "노드 크기", 15, 80));
    if (state.table) {
      let links = [];
      try { links = C.custom(t, state.table, { ...s, minEdge: 0 }).series[0].links || []; } catch { /* 형식 오류는 draw 에서 알림 */ }
      const maxL = Math.max(1, ...links.map((l) => l.value));
      if (s.minEdge == null) s.minEdge = C.edgeThreshold(links);
      ctl.push(range("minEdge", "연결 하한", 0, maxL));
    }
  }
  if (t === "ego" && state.table) ctl.push(select("ego", "에고 단어", Object.fromEntries([["", "(가장 연결이 많은 단어)"], ...state.table.rows.map((r) => [String(r[0]), String(r[0])])])));
  if (t === "wordtree" && state.table) {
    const roots = [...new Set(state.table.rows.map((r) => String(r[0]).split(" ")[0]))];
    ctl.push(select("root", "루트 단어", Object.fromEntries([["", "(빈도가 가장 큰 단어)"], ...roots.map((w) => [w, w])])), range("branches", "가지 수", 2, 20));
  }
  $("#c-settings").innerHTML = ctl.join("");
}
