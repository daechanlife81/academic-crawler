// 콘솔 · 작업으로 도는 분석: 토픽(최적 토픽 성능 · LDA) · QAP(상관 · 회귀) · 감성(문서분류 · 감성어휘). 결과는 분석 상태에 저장해 다시 열면 보인다.
import { $, $$, api, esc, ui, openWin } from "./util.js";
import * as C from "./charts.js";
import { ctx, saveState, runJob, panelTop, descBox, optRow, seg, APPLY_BTN, resultPanel, tableView, chartView, xlsx, fileName } from "./console_parts.js";

const base = (c = ctx) => `/api/datasets/${c.ds}/versions/${c.v}`;
const col = (t, name) => t.columns.indexOf(name);
const applyBtn = (wide = true) => `<div class="c_btn ${wide ? "" : "small"}"><button class="${wide ? "btn_main" : "btn mint round"}" id="apply">${APPLY_BTN}</button></div>`;
const status = `<p class="c_status" id="c_status" hidden></p>`;
const setStatus = (left, msg) => { const el = $("#c_status", left); el.hidden = !msg; el.textContent = msg || ""; };

// 100행씩 스크롤로 늘리는 표 (토픽 문서·감성 문서처럼 긴 결과)
function longTable(body, t, { name, render = (r) => r.map((v) => `<td>${esc(v)}</td>`).join(""), head = t.columns } = {}) {
  body.innerHTML = `<div class="tab_tools"><button class="btn light_grey sm" data-tdl><i class="fas fa-download"></i> 다운로드</button></div>
    <div class="r_scroll"><table class="tbl01 r_tbl"><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody></tbody></table><div class="r_more"></div></div>`;
  let shown = 0;
  const more = () => { $("tbody", body).insertAdjacentHTML("beforeend", t.rows.slice(shown, shown + 100).map((r) => `<tr>${render(r)}</tr>`).join("")); shown += 100; };
  if (!t.rows.length) $("tbody", body).innerHTML = `<tr><td colspan="${head.length}" class="no_list">결과가 없습니다.</td></tr>`; else more();
  new IntersectionObserver((es) => es[0].isIntersecting && shown < t.rows.length && more(), { root: $(".r_scroll", body) }).observe($(".r_more", body));
  $("[data-tdl]", body).onclick = () => xlsx(fileName(name), [{ name, columns: t.columns, rows: t.rows }]);
}

/* ── 토픽 분석 ── */
const TOPIC_PARAMS = [["alpha", "Alpha", 0.01, 1, 0.01, 0.5], ["beta", "Beta", 0.01, 1, 0.01, 0.01], ["iterations", "Iterations", 50, 2000, 10, 50],
  ["k", "토픽 수", 2, 30, 1, 10], ["n_words", "토픽 단어 수", 1, 100, 1, 30]];
const TOPIC_DESC = {
  perf: "최적의 토픽 개수를 판단하기 위한 Perplexity와 Coherence 점수를 계산합니다.<br><span class=\"guide\">※ Perplexity (복잡도) : 모델의 정확도 판단 지표로, -log(perplexity) 값이라 점수가 높을수록(0에 가까울수록) 정확도가 높습니다.</span><br>" +
    "<span class=\"guide\">※ Coherence (응집도) : 토픽의 의미론적 일관성 판단 지표로, 점수가 높을 수록 일관성이 높습니다</span>",
  lda: "토픽 분석으로 유사한 의미를 가진 키워드들을 주제(Topic)으로 묶어 전체 데이터의 잠재적인 의미 구조를 파악합니다.",
};

function topicForm(left, perf, p) {
  left.insertAdjacentHTML("beforeend", `${optRow("파라미터 선택", seg("t_custom", [["0", "기본값"], ["1", "사용자설정"]], p.custom ? "1" : "0"))}
    <div id="t_sliders">${TOPIC_PARAMS.map(([k, label, min, max, step]) => optRow(label, `<input type="number" data-n="${k}" min="${min}" max="${max}" step="${step}" value="${p[k]}" ${p.custom ? "" : "disabled"} aria-label="${label}">
      <input type="range" data-k="${k}" min="${min}" max="${max}" step="${step}" value="${p[k]}" ${p.custom ? "" : "disabled"} aria-label="${label} 슬라이더">`, "num")).join("")}</div>
    ${perf ? "" : optRow("랜덤 값", seg("t_random", [["1", "사용"], ["0", "사용안함"]], p.random ? "1" : "0"))}${status}${applyBtn()}`);
  const box = $("#t_sliders", left);
  box.addEventListener("input", (e) => {
    const k = e.target.dataset.k || e.target.dataset.n;
    if (!k) return;
    p[k] = +e.target.value;
    $(`[data-k="${k}"]`, box).value = p[k];
    $(`[data-n="${k}"]`, box).value = p[k];
  });
  $$("input[name=t_custom]", left).forEach((r) => (r.onchange = () => {
    p.custom = r.value === "1";
    TOPIC_PARAMS.forEach(([k, , , , , def]) => { if (!p.custom) p[k] = def; $(`[data-k="${k}"]`, box).value = $(`[data-n="${k}"]`, box).value = p[k]; });
    $$("input", box).forEach((i) => (i.disabled = !p.custom));
  }));
  $$("input[name=t_random]", left).forEach((r) => (r.onchange = () => (p.random = r.value === "1")));
}

async function topicPage(left, right, saved, perf) {
  const p = { custom: false, random: !perf, ...Object.fromEntries(TOPIC_PARAMS.map(([k, , , , , d]) => [k, d])), ...(saved.params || {}) };
  left.innerHTML = `${panelTop(perf ? "최적 토픽 성능" : "LDA 토픽모델링")}${descBox(TOPIC_DESC[perf ? "perf" : "lda"])}`;
  topicForm(left, perf, p);
  const tabs = perf ? [["table", "성능 계산 결과"], ["chart", "시각화 결과"]] : [["words", "토픽 단어"], ["docs", "토픽 문서"], ["ldavis", "LDAVis"]];
  const res = resultPanel(right, { title: perf ? "최적 토픽 결과" : "LDA 토픽모델링 결과", tabs, empty: perf ? "토픽 성능 분석 기준을 선택해주세요." : "토픽 분석 기준을 선택해주세요." });
  const ls = { marker: "emptyCircle", smooth: false, legend: "bottom", legendSize: 12, lines: {}, ...(saved.viz?.settings || {}) };
  const evidenceAt = { ds: ctx.ds, v: ctx.v };
  const show = (job) => res.show((tab, body) => {
    const r = job.result;
    if (tab === "table") { const v = tableView(r.topic_perf, { name: "성능 계산 결과", cell: (x) => esc(x) }); body.innerHTML = v.html; return v.bind(body); }
    if (tab === "chart") {
      const t = r.topic_perf, rows = t.rows.map((x) => ({ topics: x[0], perplexity: x[1], coherence: x[2] }));
      const draw = () => chartView(body, C.topicPerf2(rows, ls), "최적 토픽 성능", `<div class="viz_set"><h4>시각화 설정</h4>
        ${optRow("그래프 형태", `마커 <select data-k="marker">${[["emptyCircle", "○"], ["circle", "●"], ["emptyRect", "□"], ["rect", "■"], ["none", "없음"]].map(([v, x]) => `<option value="${v}" ${v === ls.marker ? "selected" : ""}>${x}</option>`).join("")}</select>
          선 형태 <select data-k="smooth"><option value="">직선</option><option value="1" ${ls.smooth ? "selected" : ""}>곡선</option></select>`)}
        ${optRow("범례 설정", `위치 <select data-k="legend"><option value="bottom">하단</option><option value="top" ${ls.legend === "top" ? "selected" : ""}>상단</option></select>
          글자 크기 <select data-k="legendSize">${[12, 14, 16].map((n) => `<option ${n === ls.legendSize ? "selected" : ""}>${n}</option>`).join("")}</select>`)}
        ${optRow("라인 설정", ["Perplexity", "Coherence"].map((n) => `<span class="line_set">${n} <select data-line="${n}">${[["solid", "실선"], ["dashed", "파선"], ["dotted", "점선"]].map(([v, x]) =>
          `<option value="${v}" ${v === (ls.lines[n]?.type || "solid") ? "selected" : ""}>${x}</option>`).join("")}</select></span>`).join(""))}</div>`);
      draw();
      body.onchange = (e) => {
        const t2 = e.target;
        if (t2.dataset.line) ls.lines[t2.dataset.line] = { type: t2.value };
        else if (t2.dataset.k) ls[t2.dataset.k] = t2.dataset.k === "smooth" ? !!t2.value : t2.dataset.k === "legendSize" ? +t2.value : t2.value;
        saveState({ viz: { type: "line", settings: ls } });
        draw();
      };
      return;
    }
    if (tab === "words" || tab === "docs") {
      const t = tab === "words" ? r.topic_words : r.topic_docs, topicColumn = t.columns.indexOf("토픽 구분");
      longTable(body, t, { name: tab === "words" ? "토픽 단어" : "토픽 문서", head: [...t.columns, "근거"], render: (row) => row.map((v) => `<td>${esc(v)}</td>`).join("") + `<td><button class="btn light_grey sm" data-topic-evidence="${esc(row[topicColumn])}">원문</button></td>` });
      body.onclick = (e) => { const b = e.target.closest("[data-topic-evidence]"); if (b) openWin("research", { ...evidenceAt, run: r.research_run, topic: b.dataset.topicEvidence }, "research"); };
      return;
    }
    body.innerHTML = `<div class="ldavis_open"><a class="link_layer" id="ldv_open">LDAVis 확인</a>
      <button class="btn light_grey sm" id="ldv_dl"><i class="fas fa-download"></i> 다운로드</button></div>`;
    $("#ldv_open", body).onclick = () => window.open(`/api/jobs/${job.id}/ldavis`, "acrawl_ldavis", "width=1400,height=1200");
    $("#ldv_dl", body).onclick = () => { const a = Object.assign(document.createElement("a"), { href: `/api/jobs/${job.id}/ldavis?download=1`, download: `${fileName("LDAVis")}.html` }); a.click(); };
  });
  if (saved.result) show({ id: saved.job, result: saved.result });
  $("#apply", left).onclick = async () => {
    const at = { ...ctx };  // 기다리는 동안 다른 화면으로 옮겨도 이 화면의 버전에 돌리고 이 화면의 상태에 저장한다
    if ($("#apply", left).disabled) return ui.alert("분석 중입니다. 분석 완료 후 시도해주세요.");
    if (!(await ui.confirm("토픽 분석을 등록하시겠습니까?"))) return;
    $("#apply", left).disabled = true;
    res.loading("분석중입니다.");
    try {
      const body = perf ? { mode: "perf", alpha: p.alpha, beta: p.beta, iterations: p.iterations, k: p.k, n_words: p.n_words, random: false }
        : { mode: "lda", alpha: p.alpha, beta: p.beta, iterations: p.iterations, k: p.k, n_words: p.n_words, random: p.random };
      const job = await runJob(`${base(at)}/topic`, { json: body }, (m) => setStatus(left, m));
      saveState({ params: p, result: { ...job.result, ldavis: undefined }, job: job.id }, at);  // LDAVis 는 /api/jobs/{id}/ldavis 파일로 다시 연다
      if (left.isConnected) show(job);
    } catch (e) {
      res.empty(e.message || "토픽 분석을 등록할 수 없습니다.");
    } finally {
      $("#apply", left).disabled = false;
      setStatus(left, "");
    }
  };
}
export const topicPages = { perf: (l, r, s) => topicPage(l, r, s, true), lda: (l, r, s) => topicPage(l, r, s, false) };

/* ── QAP 가설검정 ── */
const QAP_DESC = {
  corr: "동일한 단어로 구성된 2개 이상의 매트릭스에 대한 상관계수를 바탕으로 네트워크간의 상관성을 분석합니다.<br>" +
    '<span class="guide">※ 피어슨 상관계수 : 두 변수 간의 선형적인 관계를 나타내는 지표로, -1에서 1 사이의 값을 가집니다. -1에 가까울수록 음의, 1에 가까울수록 양의 상관관계를 나타냅니다.</span><br>' +
    '<span class="guide">※ 자카드 계수 : 두 집합 간의 공통된 노드의 비율을 나타내는 지표로, 0에서 1사이의 값을 가집니다. 1에 가까울수록 두 집합이 유사하다는 것을 의미합니다.</span><br>' +
    '<span class="guide">※ 유클리디안 계수 : 네트워크에서 두 노드 간의 거리를 나타내는 지표로, 0에 가까울수록 두 점이 가까운 것을 의미합니다.</span>',
  reg: "종속변수 매트릭스에 대한 독립변수 매트릭스의 영향을 평가하는 다중회귀분석입니다. 동일한 단어로 구성된 2개 이상의 매트릭스에 대한 인과관계를 분석합니다.",
};
const fileRow = (name, placeholder, btn) => `<div class="file_row"><span class="file_input_route"><input type="text" readonly placeholder="${placeholder}" aria-label="${placeholder}">
  <label title="파일 선택"><i class="fas fa-file-upload"></i><input type="file" accept=".xlsx,.xls" name="${name}"></label></span>${btn || ""}</div>`;

async function qapPage(left, right, saved, mode) {
  const reg = mode === "reg";
  const p = { kind: "pearson", permutations: 3000, ...(saved.params || {}) };
  const plus = `<button type="button" class="btn m_violet" data-plus title="파일 추가"><i class="fas fa-plus"></i></button>`;
  left.innerHTML = `${panelTop(reg ? "QAP 회귀분석" : "QAP 상관분석")}${descBox(QAP_DESC[mode])}
    ${reg ? optRow("종속변수 매트릭스 업로드", fileRow("dep", "종속변수 매트릭스 파일을 업로드 해주세요."), "stack")
      + optRow("독립변수 매트릭스 업로드", `<div id="q_files">${fileRow("ind", "독립변수 매트릭스 파일을 업로드 해주세요.", plus)}</div>`, "stack")
      : optRow("매트릭스", `<div id="q_files">${fileRow("m", "매트릭스 파일을 업로드 해주세요.")}${fileRow("m", "매트릭스 파일을 업로드 해주세요.", plus)}</div>`, "stack")}
    <p class="guide">${reg ? "인과관계를 검증할 1-Mode 매트릭스 파일을 업로드 해주세요.<br>※ 종속변수 매트릭스는 1개, 독립변수 매트릭스는 1개 이상 업로드 해주세요."
      : "상관관계를 검증할 1-Mode 매트릭스 파일을 2개 이상 업로드 해주세요."}<br>※ 모든 매트릭스는 동일한 단어로 구성되어야 합니다.</p>
    ${reg ? "" : optRow("파라미터 선택", `${seg("q_kind", [["pearson", "피어슨 상관계수"], ["jaccard", "자카드 계수"], ["euclidean", "유클리디안 거리"]], p.kind)}
      <span class="guide">상관성을 측정하기 위한 유사성(상이성) 지표를 선택하세요.</span>`, "stack")}
    ${optRow("Permutation", `<input type="number" id="q_perm" value="${p.permutations}" min="100" max="5000" step="100" class="w50p">`, reg ? "wide" : "")}${status}${applyBtn()}`;
  const maxFiles = reg ? 3 : 3, box = $("#q_files", left);
  left.addEventListener("click", (e) => {
    if (e.target.closest("[data-plus]")) {
      if ($$("input[type=file]", box).length >= maxFiles) return ui.alert(`매트릭스 파일은 ${maxFiles}개까지 올릴 수 있습니다.`);
      box.insertAdjacentHTML("beforeend", fileRow(reg ? "ind" : "m", reg ? "독립변수 매트릭스 파일을 업로드 해주세요." : "매트릭스 파일을 업로드 해주세요.",
        `<button type="button" class="btn m_grey" data-minus title="파일 삭제"><i class="fas fa-minus"></i></button>`));
    }
    if (e.target.closest("[data-minus]")) e.target.closest(".file_row").remove();
  });
  left.addEventListener("change", (e) => {
    if (e.target.type !== "file") return;
    const f = e.target.files[0];
    if (f && !/\.xlsx?$/i.test(f.name)) { e.target.value = ""; return ui.alert("xlsx와 xls 확장자 파일만 사용 가능합니다."); }
    e.target.closest(".file_input_route").querySelector("input[type=text]").value = f?.name || "";
  });
  const tabs = reg ? [["params", "QAP Parameters"], ["coef", "QAP Regression Coefficients"]] : [["corr", "QAP Correlations"], ["pvalue", "QAP P-Values"]];
  const res = resultPanel(right, { title: `${reg ? "QAP 회귀분석" : "QAP 상관분석"} 결과`, tabs, empty: "분석할 파일을 업로드 해주세요." });
  const show = (r) => res.show((tab, body) => {
    const key = { corr: "qap_corr", pvalue: "qap_pvalue", params: "qap_params", coef: "qap_coef" }[tab];
    const t = r[key];
    if (tab === "coef") {
      const dep = r.dependent || "종속변수";
      body.innerHTML = `<div class="tab_tools"><button class="btn light_grey sm" data-tdl><i class="fas fa-download"></i> 다운로드</button></div>
        <div class="r_scroll"><table class="tbl01 r_tbl qap_coef"><thead><tr><th rowspan="2">변수</th><th colspan="4">종속변수</th></tr><tr><th colspan="4">${esc(dep)}</th></tr>
          <tr><th>독립변수</th>${t.columns.slice(1).map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
          <tbody>${t.rows.map((x) => `<tr>${x.map((v) => `<td>${esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
      $("[data-tdl]", body).onclick = () => xlsx(fileName("QAP Regression Coefficients"), [{ name: "coef", columns: t.columns, rows: t.rows }]);
      return;
    }
    const v = tableView(t, { name: tabs.find(([k]) => k === tab)[1], cls: "qap_tbl" });
    body.innerHTML = v.html;
    v.bind(body);
  });
  if (saved.result) show(saved.result);
  $("#apply", left).onclick = async () => {
    const at = { ...ctx };
    const perm = +$("#q_perm", left).value;
    if (perm > 5000) return ui.alert("Permutation 값은 최대 5000까지 설정이 가능합니다.");
    const fd = new FormData();
    if (reg) {
      const dep = $("input[name=dep]", left).files[0], ind = $$("input[name=ind]", left).map((i) => i.files[0]).filter(Boolean);
      if (!dep || !ind.length) return ui.alert("종속변수 매트릭스는 1개, 독립변수 매트릭스는 1개 이상 선택 해 주세요.");
      [dep, ...ind].forEach((f) => fd.append("files", f));
    } else {
      const files = $$("input[name=m]", left).map((i) => i.files[0]).filter(Boolean);
      if (files.length < 2) return ui.alert("매트릭스 파일을 두개 이상 선택 해 주세요.");
      files.forEach((f) => fd.append("files", f));
      p.kind = $("input[name=q_kind]:checked", left).value;
      fd.append("kind", p.kind);
    }
    p.permutations = perm;
    fd.append("permutations", perm);
    if (!(await ui.confirm(`${reg ? "QAP 회귀분석" : "QAP 상관분석"}을 등록하시겠습니까?`))) return;
    $("#apply", left).disabled = true;
    res.loading("분석중입니다.");
    try {
      const job = await runJob(`/api/qap/${mode}`, { method: "POST", body: fd }, (m) => setStatus(left, m));
      saveState({ params: p, result: job.result, job: job.id }, at);
      if (left.isConnected) show(job.result);
    } catch (e) {
      res.empty(e.message);
      ui.alert(e.message);
    } finally {
      $("#apply", left).disabled = false;
      setStatus(left, "");
    }
  };
}
export const qapPages = { corr: (l, r, s) => qapPage(l, r, s, "corr"), reg: (l, r, s) => qapPage(l, r, s, "reg") };

/* ── 감성분석 ── */
const MODELS = {
  electra: { name: "KoELECTRA", range: "최소 20건에서 최대 1,000건",
    desc: "KoELECTRA 모델은 경량화된 사전 학습과 fine-tuning 기법을 통해 텍스트의 감성을 분석하는 모델입니다. 라벨을 단 데이터로 이 컴퓨터에서 미세조정합니다.",
    note: "업로드한 데이터를 학습데이터로 활용합니다. 처음 실행할 때 모델(약 55MB)을 내려받습니다." },
  jev: { name: "Jev", desc: "Jev 모델은 문맥을 이해하고 감성을 판단하는 결정 모델(TypeSafe System One)입니다. 별도의 학습 생성 작업 없이 분류합니다." },
  bayes: { name: "Bayesian Classifier", range: "최소 100건에서 최대 1,000건",
    desc: "베이지안 분류기(Bayesian Classifier) 기계학습을 통해 텍스트 문서의 감성을 분류하는 방식으로 감성 분석을 진행합니다.",
    note: "업로드한 데이터를 자동으로 분할하여 80%를 학습데이터로, 20%를 테스트데이터로 활용합니다." },
};
const SENTI_BADGE = { 긍정: "pos", 중립: "neu", 부정: "neg" };
const badge = (v) => `<span class="senti_badge ${SENTI_BADGE[v] || ""}">${esc(v)}</span>`;
// TEXTOM 감성 표: 비율·정확도는 소수 2자리 고정 ("10.70"), 정수는 그대로, 구분 칸의 긍정·중립·부정은 배지
const pct = (v) => (typeof v === "number" && !Number.isInteger(v) ? v.toFixed(2) : esc(v ?? "-"));
const sentiCell = (v, j) => (j === 0 && v in SENTI_BADGE ? badge(v) : pct(v));

async function sentiDocPage(left, right, saved) {
  const st = await api("/api/senti/status").catch(() => ({}));
  const results = saved.results || {};
  let method = saved.params?.method || "electra";
  const pc = { colors: { ...C.SENTI_DEFAULT }, legend: "bottom", ...(saved.viz?.settings || {}) };
  const res = resultPanel(right, { title: "문서분류 감성 분석 결과", tabs: [["metrics", "분류 성능"], ["summary", "문서 감성 종합"], ["viz", "시각화 결과"]], empty: "문서분류 데이터를 업로드해주세요." });
  const show = (r) => {
    res.hideTab("metrics", !r.senti_metrics);
    if (!r.senti_metrics && res.tab === "metrics") res.select("summary");
    res.show((tab, body) => {
      if (tab === "metrics") { const v = tableView(r.senti_metrics, { name: "분류 성능", cell: sentiCell }); body.innerHTML = v.html; return v.bind(body); }
      if (tab === "summary") {
        const sum = tableView(r.senti_summary, { name: "문서 감성 종합", cell: sentiCell });
        body.innerHTML = `${sum.html}<div class="band_tabs" id="sd_f">${["전체", "긍정", "중립", "부정"].map((k, i) => `<button data-f="${k}" class="${i ? "" : "on"}">${k}</button>`).join("")}</div><div id="sd_docs"></div>`;
        sum.bind(body);
        const t = r.senti_docs, ti = col(t, "원문"), si = col(t, "감성분류");
        const docs = (f) => longTable($("#sd_docs", body), { columns: ["원문", "감성분류"], rows: t.rows.filter((x) => f === "전체" || x[si] === f).map((x) => [x[ti], x[si]]) },
          { name: `문서 감성 ${f}`, render: (x) => `<td class="l r_doc">${esc(x[0])}</td><td>${badge(x[1])}</td>` });
        $$("#sd_f button", body).forEach((b) => (b.onclick = () => { $$("#sd_f button", body).forEach((x) => x.classList.toggle("on", x === b)); docs(b.dataset.f); }));
        return docs("전체");
      }
      const rows = r.senti_summary.rows.filter((x) => x[0] in C.SENTI_DEFAULT).map((x) => ({ name: x[0], value: +x[1] }));
      const draw = () => chartView(body, C.sentiPie(rows, pc), "문서분류 감성", `<div class="viz_set"><h4>시각화 설정</h4>
        ${optRow("색상선택", Object.keys(C.SENTI_DEFAULT).map((k) => `<label class="color_in">${k} <input type="color" data-c="${k}" value="${pc.colors[k]}"></label>`).join(""))}
        ${optRow("범례 위치", `<select data-k="legend"><option value="bottom">아래쪽</option><option value="top" ${pc.legend === "top" ? "selected" : ""}>위쪽</option></select>`)}</div>`);
      draw();
      body.onchange = (e) => { if (e.target.dataset.c) pc.colors[e.target.dataset.c] = e.target.value; if (e.target.dataset.k) pc.legend = e.target.value; saveState({ viz: { type: "pie", settings: pc } }); draw(); };
    });
  };
  const pane = () => {
    const m = MODELS[method];
    const ready = method === "jev" ? st.jev : method === "electra" ? st.electra : true;
    left.innerHTML = `<div class="text_tabs top" id="sm_tabs">${Object.entries(MODELS).map(([k, x]) => `<button data-m="${k}" class="${k === method ? "on" : ""}">${x.name}</button>`).join("")}</div>
      ${panelTop("문서분류 감성 분석")}${descBox(m.desc)}
      ${method === "jev" ? `<p class="guide">원문파일을 참고하여 데이터를 긍정/중립/부정으로 분류 합니다.</p><p class="cost_line" id="est">예상 비용 계산 중…</p>` : `
        <div class="guide_row"><p class="guide">예시파일을 참고하여 ${m.range}의 데이터를 긍정/중립/부정으로 라벨링 합니다. (감성별 학습 데이터의 비율을 비슷하게 업로드 할 수록 정확도가 향상됩니다.)</p>
          <span><a class="btn lavender sm" href="${base()}/senti/template"><i class="fas fa-download"></i> 원문파일</a> <a class="btn light_grey sm" href="/api/senti/example"><i class="fas fa-download"></i> 예시파일</a></span></div>
        ${optRow("학습데이터", `${fileRow("train", "학습데이터 파일을 업로드 해주세요.")}<span class="guide">${m.note}</span>`, "stack")}`}
      ${ready ? "" : `<p class="err_note">${method === "jev" ? "Jev 키가 없습니다 (~/.config/jev/typesafe.env)." : "KoELECTRA 를 쓰려면 터미널에서 <code>uv sync --extra electra</code> 를 실행하고 서버를 다시 켜세요."}</p>`}
      ${status}${applyBtn()}`;
    $("#apply", left).disabled = !ready;
    $$("#sm_tabs button", left).forEach((b) => (b.onclick = () => { method = b.dataset.m; pane(); if (results[method]) show(results[method]); else res.empty("문서분류 데이터를 업로드해주세요."); }));
    left.onchange = (e) => {
      if (e.target.type !== "file") return;
      const f = e.target.files[0];
      if (f && !/\.xlsx?$/i.test(f.name)) { e.target.value = ""; return ui.alert("xlsx와 xls 확장자 파일만 사용 가능합니다."); }
      e.target.closest(".file_input_route").querySelector("input[type=text]").value = f?.name || "";
    };
    if (method === "jev") api(`${base()}/senti/estimate?kind=doc`).then((e) => {
      $("#est", left).textContent = `문서 ${e.requests.toLocaleString()}건(문서마다 앞 2,000자)이 TypeSafe API로 전송됩니다 · 입력 약 ${e.tokens.toLocaleString()} 토큰 · 예상 비용 약 $${e.usd}`;
      $("#est", left).dataset.usd = e.usd;
    }).catch(() => {});
    $("#apply", left).onclick = async () => {
      const sent = method, at = { ...ctx };  // 돌리는 동안 모델 탭·화면을 바꿔도 결과는 보낸 모델 밑에, 이 화면의 상태에 저장한다
      const fd = new FormData();
      fd.append("method", sent);
      if (sent === "jev") {
        if (!(await ui.confirm(`문서분류 감성 분석을 등록하시겠습니까?\n문서를 TypeSafe(Jev) API로 보내며 예상 비용은 약 $${$("#est", left)?.dataset.usd ?? "?"} 입니다 (선불 크레딧 차감).`))) return;
      } else {
        const f = $("input[name=train]", left).files[0];
        if (!f) return ui.alert("학습데이터를 업로드 해주세요.");
        fd.append("file", f);
        if (!(await ui.confirm("문서분류 감성 분석을 등록하시겠습니까?"))) return;
      }
      $("#apply", left).disabled = true;
      res.loading("분석중입니다.");
      try {
        const job = await runJob(`${base(at)}/senti/doc`, { method: "POST", body: fd }, (msg) => setStatus(left, msg));
        const model = job.result.model;  // 서버가 실제로 돌린 모델
        results[model] = job.result;
        saveState({ params: { method: model }, results }, at);  // 모델마다 결과를 따로 둔다
        if (left.isConnected && model === method) show(job.result);
      } catch (e) {
        res.empty(e.message || "문서 분류 분석 등록에 실패했습니다.");
      } finally {
        $("#apply", left).disabled = false;
        setStatus(left, "");
      }
    };
  };
  pane();
  if (results[method]) show(results[method]);
}

const EMOTIONS = ["호감", "흥미", "기쁨", "거부감", "두려움", "슬픔", "놀람", "분노", "통증"];
async function sentiWordPage(left, right, saved) {
  const st = await api("/api/senti/status").catch(() => ({}));
  const p = { top: 300, ...(saved.params || {}) };
  const pc = { colors: { 긍정: C.SENTI_DEFAULT.긍정, 부정: C.SENTI_DEFAULT.부정 }, ...(saved.viz?.settings || {}) };
  left.innerHTML = `${panelTop("감성어휘 분석")}${descBox("감성 사전 대신 Jev(TypeSafe)로 정제 단어의 감성(호감·흥미·기쁨·거부감·두려움·슬픔·놀람·분노·통증)과 감성강도를 판정하고, 감성 어휘의 출현 빈도를 계산합니다.<br><span class=\"guide\">※ 한 번 판정한 단어는 저장해 두고 다시 쓰므로 비용이 다시 들지 않습니다.</span>")}
    ${optRow("판정할 단어", `빈도 상위 <input type="number" id="w_top" value="${p.top}" min="10" max="2000" step="10" style="width:90px"> 개`)}
    <p class="cost_line" id="est">예상 비용 계산 중…</p><p class="faint">명사만 정제한 데이터는 감성어휘가 적게 잡힙니다. 데이터 전처리에서 형용사·동사를 함께 고르면 더 많이 잡힙니다.</p>
    ${st.jev ? "" : `<p class="err_note">Jev 키가 없습니다 (~/.config/jev/typesafe.env).</p>`}${status}${applyBtn()}`;
  $("#apply", left).disabled = !st.jev;
  // 적용은 보내는 top 으로 예상 비용을 다시 받는다 (number 입력의 change 는 적용 클릭의 mousedown 에 나서 화면의 값이 한 박자 늦다)
  const est = async (top = +$("#w_top", left).value) => {
    const e = await api(`${base()}/senti/estimate?kind=word&top=${top}`);
    $("#est", left).textContent = e.requests ? `새로 판정할 단어 ${e.requests.toLocaleString()}개가 TypeSafe API로 전송됩니다 · 예상 비용 약 $${e.usd}` : "모두 판정해 둔 단어입니다 (비용 없음)";
    return e;
  };
  $("#w_top", left).onchange = () => est().catch(() => {});
  est().catch(() => {});
  const res = resultPanel(right, { title: "감성어휘 분석 결과", tabs: [["summary", "감성어휘 종합"], ["viz", "시각화 결과"]], empty: "[적용]을 누르면 감성어휘를 판정합니다." });
  const show = (r) => res.show((tab, body) => {
    const sum = r.senti_word_summary, words = r.senti_words;
    if (tab === "summary") {
      const sv = tableView(sum, { name: "감성어휘 종합", cell: pct });
      body.innerHTML = `${sv.html}<div class="band_tabs" id="sw_f">${["전체", ...EMOTIONS].map((k, i) => `<button data-e="${k}" class="${i ? "" : "on"}">${k}</button>`).join("")}</div><div id="sw_words"></div>`;
      sv.bind(body);
      const ei = col(words, "세부감성 구분");
      const list = (e) => {
        const rows = words.rows.filter((x) => e === "전체" || String(x[ei]).startsWith(e));
        const t = e === "전체" ? { columns: words.columns, rows } : { columns: words.columns.filter((_, i) => i !== ei), rows: rows.map((x) => x.filter((_, i) => i !== ei)) };
        const pi = t.columns.indexOf("비율(%)");
        longTable($("#sw_words", body), t, { name: `감성어휘 ${e}`, render: (x) => x.map((v, j) => `<td>${j === pi ? pct(v) : esc(v)}</td>`).join("") });
      };
      $$("#sw_f button", body).forEach((b) => (b.onclick = () => { $$("#sw_f button", body).forEach((x) => x.classList.toggle("on", x === b)); list(b.dataset.e); }));
      return list("전체");
    }
    const ni = col(sum, "세부감성 구분"), pi = col(sum, "감정분류"), fi = col(sum, "빈도(건)");
    const rows = sum.rows.filter((x) => x[ni] !== "전체").map((x) => ({ name: x[ni], polarity: x[pi], value: +x[fi] }));
    const draw = () => chartView(body, C.emotionPie(rows, pc), "감성어휘", `<div class="viz_set"><h4>시각화 설정</h4>
      ${optRow("색상선택", ["긍정", "부정"].map((k) => `<label class="color_in">${k} <input type="color" data-c="${k}" value="${pc.colors[k]}"></label>`).join(""))}</div>`);
    draw();
    body.onchange = (e) => { if (e.target.dataset.c) { pc.colors[e.target.dataset.c] = e.target.value; saveState({ viz: { type: "pie", settings: pc } }); draw(); } };
  });
  if (saved.result) show(saved.result);
  $("#apply", left).onclick = async () => {
    const at = { ...ctx }, top = +$("#w_top", left).value, btn = $("#apply", left);
    btn.disabled = true;  // 예상 비용을 받는 동안 두 번 눌리지 않게
    try {
      let e;
      try { e = await est(top); } catch (err) { return ui.alert(`예상 비용을 확인하지 못해 분석을 시작하지 않습니다. ${err.message}`); }  // 유료 호출: 비용을 모른 채 보내지 않는다
      if (!(await ui.confirm(e.requests ? `감성어휘 분석을 등록하시겠습니까?\n단어 ${e.requests.toLocaleString()}개를 TypeSafe(Jev) API로 보내며 예상 비용은 약 $${e.usd} 입니다 (선불 크레딧 차감).` : "감성어휘 분석을 등록하시겠습니까?"))) return;
      p.top = top;
      res.loading("분석중입니다.");
      const job = await runJob(`${base(at)}/senti/word`, { json: { top } }, (m) => setStatus(left, m));
      saveState({ params: p, result: job.result, job: job.id }, at);
      if (left.isConnected) { show(job.result); est().catch(() => {}); }
    } catch (e) {
      res.empty(e.message);
    } finally {
      btn.disabled = false;
      setStatus(left, "");
    }
  };
}
export const sentiPages = { doc: sentiDocPage, word: sentiWordPage };
