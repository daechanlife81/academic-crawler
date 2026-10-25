// 콘솔 · 단어분석: 단어 빈도 · N-gram · TF-IDF · 시계열
import { $, $$, esc, ui, layer, initChart, disposeCharts, loadingHtml, fmtSize } from "./util.js";
import * as C from "./charts.js";
import { ctx, tables, downloadAll, saveState, panelTop, descBox, optRow, emptyBox, mainBtn, VIZ_BTN, APPLY_BTN, wordTable, vizPanel, xlsx, fileName } from "./console_parts.js";

const DESC = {
  freq: "전체 문서에서 특정 단어가 언급된 횟수를 계산합니다.<br>단어 언급빈도는 중요도 평가의 기준으로서 중요도 분석을 통해 문서의 주제 또는 태도나 감성을 추론하는 지표로 활용될 수 있습니다.",
  ngram: "문자열에서 N개의 연속된 요소를 추출하는 통계 기반 언어 분석모델로, 문장 내 연속하여 동시 출현하는 단어와 그 빈도를 계산합니다. 단어 개수에 따라 N-gram의 종류가 결정됩니다.",
  tfidf: "단어빈도(TF)와 역문서빈도(IDF, Inverse Document Frequency)를 조합하여 문서에서 특정 단어의 상대적인 중요성을 측정합니다.<br>특정 문서에서는 자주 등장하지만 전체 문서에서는 희귀한 단어일수록 높은 TF-IDF 값을 가집니다.",
};

// 단어 빈도 · TF-IDF · N-gram: 왼쪽 단어표 → [선택단어 시각화] → 오른쪽 시각화
async function wordPage(left, right, saved, { title, kind, viz, ngram = false }) {
  const at = { ...ctx };  // 표를 받는 동안 다른 화면으로 옮겨도 저장된 단어 표시(markWords)의 저장은 이 화면에 남는다
  let n = saved.params?.n || 2;
  left.innerHTML = `${panelTop(title)}${descBox(DESC[kind])}
    ${ngram ? `<div class="text_tabs" id="ng_tabs">${[2, 3, 4].map((k) => `<button data-n="${k}" class="${k === n ? "on" : ""}">${["", "", "Bigram", "Trigram", "Tetragram"][k]}(${k})</button>`).join("")}</div>` : ""}
    <div class="wt" id="wt">${loadingHtml()}</div>${mainBtn(VIZ_BTN)}`;
  const panel = vizPanel(right, viz, { saved: saved.viz || {}, onSave: (v) => saveState({ viz: v }) });
  let wt;
  const draw = () => {
    const rows = wt.selected();
    if (!rows.length) return panel.empty("왼쪽 리스트에서 시각화 할 단어를 선택해주세요.");
    panel.show(rows.map((r) => ({ name: String(r[0]), value: +r[1] })));
  };
  const load = async () => {
    $("#wt", left).innerHTML = loadingHtml();
    const q = ngram ? { n } : {};
    const t = await tables(kind, q);
    wt = wordTable($("#wt", left), t, { ngram, evidence: !ngram, name: title, dl: downloadAll({ kinds: kind, ...q }),
      onChange: (rows) => saveState({ words: rows.map((r) => String(r[0])), params: { n } }, at) });
    if (saved.words?.length && (saved.params?.n || 2) === n) { wt.markWords(saved.words); draw(); }
  };
  $("#apply", left).onclick = () => {
    const sel = wt?.selected() || [];
    if (!sel.length) return ui.alert("시각화 진행할 단어를 먼저 선택해주세요.");
    if (sel.length < 2) return ui.alert("2개 이상의 단어를 선택해주세요.");
    draw();
  };
  $$("#ng_tabs button", left).forEach((b) => (b.onclick = () => {
    n = +b.dataset.n;
    $$("#ng_tabs button", left).forEach((x) => x.classList.toggle("on", x === b));
    saved = { ...saved, words: [] };
    panel.empty("왼쪽 리스트에서 시각화 할 단어를 선택해주세요.");
    load();
  }));
  await load();
}

/* ── 시계열: 수집량 / 단어빈도 ── */
const UNITS = [["D", "일"], ["W", "주"], ["M", "월"], ["Y", "년"]];
const SERIES_DESC = { count: ["수집량 시계열 분석", "데이터 수집량을 기준으로 시계열 분석을 실시합니다."],
  word: ["단어빈도 시계열 분석", "기간별 단어 출현 빈도를 기준으로 시계열 분석을 실시합니다."] };

async function seriesPage(left, right, saved) {
  const p = { mode: "count", unit: null, trend: false, words: [], ...(saved.params || {}) };
  // TEXTOM: 수집단위보다 잘게는 나눌 수 없다. 학술 데이터는 년만.
  const minUnit = ctx.meta.origin === "academic" ? "Y" : ctx.meta.info?.unit || "D";
  const allowed = UNITS.map(([u]) => u).slice(UNITS.findIndex(([u]) => u === minUnit));
  if (!allowed.includes(p.unit)) p.unit = allowed[0];
  const ls = { marker: "emptyCircle", smooth: false, legend: "bottom", legendSize: 12, lines: {}, showEq: false, showR2: false, ...(saved.viz?.settings || {}) };
  let data = null, chart = null;
  const drawLeft = () => {
    const [title, desc] = SERIES_DESC[p.mode];
    left.innerHTML = `<div class="text_tabs top" id="s_tabs"><button data-m="count" class="${p.mode === "count" ? "on" : ""}">수집량</button><button data-m="word" class="${p.mode === "word" ? "on" : ""}">단어빈도</button></div>
      ${panelTop(title)}${descBox(desc)}
      ${optRow("기간단위 선택", `<span class="seg_t wrap">${UNITS.map(([u, t]) => `<input type="radio" id="unit_${u}" name="unit" value="${u}" ${u === p.unit ? "checked" : ""} ${allowed.includes(u) ? "" : "disabled"}><label for="unit_${u}">${t}</label>`).join("")}</span>`, "stack")}
      ${p.mode === "word" ? optRow("분석단어 선택", `<button class="btn grey sm" id="pick_words"><i class="far fa-window-restore"></i> 바로 선택하기</button> <span class="picked" id="picked">${esc(p.words.join(", ")) || "-"}</span>`) : ""}
      ${optRow("추세선", `<select id="trend"><option value="">없음</option><option value="1" ${p.trend ? "selected" : ""}>선형</option></select>`, "stack")}
      <div class="c_btn small"><button class="btn mint round" id="apply">${APPLY_BTN}</button></div>
      <div class="tab_tools tline"><button class="btn light_grey sm" id="s_dl" disabled><i class="fas fa-file-download"></i> 다운로드</button></div>
      <div class="r_scroll" id="s_table">${emptyBox(p.mode === "word" ? "바로 선택하기를 눌러 분석 단어를 선택해 주세요." : "기간단위를 고르면 수집량이 계산됩니다.")}</div>`;
    $$("#s_tabs button", left).forEach((b) => (b.onclick = () => { p.mode = b.dataset.m; drawLeft(); if (p.mode === "count" || p.words.length) run(); else clear(); }));
    $$("input[name=unit]", left).forEach((r) => (r.onchange = () => { p.unit = r.value; if (p.mode === "count" || p.words.length) run(); }));
    $("#pick_words", left)?.addEventListener("click", () => pickWords(p.words, (w) => { p.words = w; $("#picked", left).textContent = w.join(", "); }));
    $("#apply", left).onclick = () => {
      if (p.mode === "word" && !p.words.length) return ui.alert("바로 선택하기를 눌러 분석 단어를 선택해 주세요.");
      p.trend = $("#trend", left).value === "1";
      if (p.trend) { ls.showEq = ls.showR2 = true; }
      run();
    };
    $("#s_dl", left).onclick = () => data && xlsx(fileName(SERIES_DESC[p.mode][0]), [{ name: "시계열", columns: data.columns, rows: data.rows }]);
  };
  right.innerHTML = `${panelTop("시각화 결과", false).replace("</div>", `<span class="right"><button class="btn light_grey sm" data-big disabled><i class="fas fa-search-plus"></i> 크게보기</button>
      <button class="btn light_grey sm" data-png disabled><i class="fas fa-download"></i> 다운로드</button></span></div>`)}
    <div class="c_rbody"><div class="chart_box mt0"><div class="chart" id="s_chart"></div>${emptyBox("기간단위를 고르면 시계열이 그려집니다.").replace("c_empty", "c_empty chart_empty")}</div>
    <div class="viz_set"><h4>시각화 설정 <button class="btn_icon" data-reset title="기본값으로"><i class="fas fa-redo"></i></button></h4><div class="set_body" id="s_set"></div></div></div>`;
  const clear = () => { data = null; chart?.clear(); $(".chart_empty", right).hidden = false; };
  const drawSet = () => {
    const names = data ? data.columns.slice(1) : [];
    $("#s_set", right).innerHTML = [
      optRow("그래프 설정", `마커 <select data-k="marker">${[["emptyCircle", "○"], ["circle", "●"], ["emptyRect", "□"], ["rect", "■"], ["none", "없음"]].map(([v, t]) => `<option value="${v}" ${v === ls.marker ? "selected" : ""}>${t}</option>`).join("")}</select>
        선 <select data-k="smooth"><option value="">직선</option><option value="1" ${ls.smooth ? "selected" : ""}>곡선</option></select>`),
      optRow("범례 설정", `위치 <select data-k="legend"><option value="bottom">하단</option><option value="top" ${ls.legend === "top" ? "selected" : ""}>상단</option></select>
        글자 크기 <select data-k="legendSize">${[12, 14, 16].map((n) => `<option ${n === ls.legendSize ? "selected" : ""}>${n}</option>`).join("")}</select>`),
      optRow("추세선 설정", `<label><input type="checkbox" data-k="showEq" ${ls.showEq ? "checked" : ""} ${data?.trend ? "" : "disabled"}>수식 표시</label>
        <label><input type="checkbox" data-k="showR2" ${ls.showR2 ? "checked" : ""} ${data?.trend ? "" : "disabled"}>R-제곱 값 표시</label>`),
      optRow("라인 설정", names.map((n, i) => `<div class="line_set"><span>${esc(n)}</span><select data-line="${esc(n)}" data-f="type">${[["solid", "실선"], ["dashed", "파선"], ["dotted", "점선"]].map(([v, t]) =>
        `<option value="${v}" ${v === (ls.lines[n]?.type || "solid") ? "selected" : ""}>${t}</option>`).join("")}</select>
        <input type="color" data-line="${esc(n)}" data-f="color" value="${ls.lines[n]?.color || C.SERIES_COLORS[i % C.SERIES_COLORS.length]}"></div>`).join("") || "-"),
    ].join("");
  };
  const drawChart = () => {
    if (!data) return;
    $(".chart_empty", right).hidden = true;
    chart ??= initChart($("#s_chart", right));
    chart.setOption(C.seriesLine(data, ls), true);
    $$("[data-big], [data-png]", right).forEach((b) => (b.disabled = false));
  };
  const save = () => saveState({ params: p, viz: { type: "line", settings: ls } });
  $("#s_set", right).addEventListener("change", (e) => {
    const t = e.target;
    if (t.dataset.line) { ls.lines[t.dataset.line] = { ...ls.lines[t.dataset.line], [t.dataset.f]: t.value }; }
    else if (t.dataset.k) ls[t.dataset.k] = t.type === "checkbox" ? t.checked : t.dataset.k === "legendSize" ? +t.value : t.dataset.k === "smooth" ? !!t.value : t.value;
    drawChart(); save();
  });
  $("[data-reset]", right).onclick = () => { Object.assign(ls, { marker: "emptyCircle", smooth: false, legend: "bottom", legendSize: 12, lines: {} }); drawSet(); drawChart(); save(); };
  $("[data-png]", right).onclick = () => chart && Object.assign(document.createElement("a"), { href: chart.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#fff" }), download: `${fileName("시계열")}.png` }).click();
  $("[data-big]", right).onclick = () => {
    const l = layer({ title: "시계열", wide: true, white: true, html: `<div class="chart big"></div>`, onClose: () => disposeCharts(l.body) });
    initChart($(".chart", l.body)).setOption(C.seriesLine(data, ls), true);
  };
  const run = async () => {
    const q = { unit: p.unit, trend: p.trend, ...(p.mode === "word" ? { words: p.words.join(",") } : {}) };
    $("#s_table", left).innerHTML = loadingHtml();
    try {
      data = await tables("series", q);
    } catch (e) {
      $("#s_table", left).innerHTML = emptyBox(e.message);
      return;
    }
    $("#s_table", left).innerHTML = `<table class="tbl02 r_tbl"><thead><tr>${data.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
      <tbody>${data.rows.map((r) => `<tr>${r.map((v) => `<td>${esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    $("#s_dl", left).disabled = false;
    drawSet(); drawChart(); save();
  };
  drawLeft();
  drawSet();
  if (p.mode === "count" || p.words.length) await run();
}

// 분석단어 선택 (시계열분석): 단어빈도 | TF-IDF 상위 200개, 선택단어수·누적비율, 2~10개
async function pickWords(current, done) {
  const l = layer({ title: "분석단어선택 (시계열분석)", wide: true, white: true, buttons: [{ label: "취소", cls: "grey" }, { label: "확인", cls: "mint", value: "ok" }], html: `
    <table class="tbl04"><tr><th>데이터명</th><td>${esc(ctx.meta.name)}</td><th>생성날짜</th><td>${esc(ctx.ver.created.slice(0, 10))}</td><th>용량</th><td>${fmtSize(ctx.meta.size)}</td></tr></table>
    <div class="r_tabs mt16" id="pw_tabs"><button data-k="freq" class="on">단어빈도</button><button data-k="tfidf">TF-IDF</button></div>
    <div class="pw_opts">${optRow("선택단어수", `<input type="number" id="pw_n" min="2" max="10" style="width:80px"> <button class="btn violet sm" id="pw_ok">확인</button>`)}
      ${optRow("선택단어누적비율", `<input type="text" id="pw_cum" readonly style="width:80px"> %`)}
      <p class="guide">상위 200개 까지 단어를 미리 볼 수 있습니다. 전체 단어는 다운로드하여 확인할 수 있습니다. <button class="btn light_grey sm" id="pw_dl"><i class="fas fa-download"></i> 다운로드</button></p></div>
    <div class="r_scroll pw_list" id="pw_list">${loadingHtml()}</div>` });
  const picked = new Set(current);
  let kind = "freq", t = null;
  const draw = async () => {
    t = await tables(kind);
    const total = t.rows.reduce((s, r) => s + +r[1], 0) || 1;
    let cum = 0;
    $("#pw_list", l.body).innerHTML = `<table class="tbl01 r_tbl"><thead><tr><th></th><th>단어</th><th>${kind === "freq" ? "빈도" : "TF-IDF"}</th><th>백분율 (%)</th><th>누적비율 (%)</th></tr></thead>
      <tbody>${t.rows.slice(0, 200).map((r) => { const pct = (+r[1] / total) * 100; cum += pct; return `<tr><td><input type="checkbox" value="${esc(r[0])}" ${picked.has(String(r[0])) ? "checked" : ""}></td>
        <td class="l">${esc(r[0])}</td><td>${r[1]}</td><td>${pct}</td><td>${cum}</td></tr>`; }).join("")}</tbody></table>`;
    sync();
  };
  const sync = () => {
    const total = t.rows.reduce((s, r) => s + +r[1], 0) || 1;
    $("#pw_cum", l.body).value = t.rows.filter((r) => picked.has(String(r[0]))).reduce((s, r) => s + (+r[1] / total) * 100, 0).toFixed(3);
    $("#pw_n", l.body).value = picked.size || "";
  };
  $("#pw_list", l.body).addEventListener("change", (e) => { if (e.target.checked) picked.add(e.target.value); else picked.delete(e.target.value); sync(); });
  $("#pw_ok", l.body).onclick = () => {
    const n = +$("#pw_n", l.body).value;
    if (n < 2 || n > 10) return ui.alert("2~10개 사이로 입력해주세요.");
    picked.clear();
    t.rows.slice(0, n).forEach((r) => picked.add(String(r[0])));
    draw();
  };
  $("#pw_dl", l.body).onclick = () => xlsx(fileName(kind === "freq" ? "단어빈도" : "TF-IDF"), [{ name: kind, columns: t.columns, rows: t.rows }]);
  $$("#pw_tabs button", l.body).forEach((b) => (b.onclick = () => { kind = b.dataset.k; $$("#pw_tabs button", l.body).forEach((x) => x.classList.toggle("on", x === b)); draw(); }));
  $(".pop_foot .mint", l.el).onclick = async () => {
    if (picked.size < 2 || picked.size > 10) return ui.alert("2~10개 사이의 단어를 선택해주세요.");
    l.close();
    await ui.alert("시계열 분석 단어가 등록되었습니다.");
    done([...picked]);
  };
  draw();
}

export const pages = {
  freq: (l, r, s) => wordPage(l, r, s, { title: "단어 빈도(Term Frequency)", kind: "freq", viz: ["wordcloud", "bubble", "bar"] }),
  ngram: (l, r, s) => wordPage(l, r, s, { title: "N-gram", kind: "ngram", viz: ["ngramnet"], ngram: true }),
  tfidf: (l, r, s) => wordPage(l, r, s, { title: "TF-IDF", kind: "tfidf", viz: ["wordcloud", "bubble", "bar"] }),
  series: seriesPage,
};
