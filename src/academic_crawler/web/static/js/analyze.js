// 데이터 분석 (TEXTOM /analyze_list): 데이터명 수정 · 분석 정보(품사별 단어 수) · 분석 내역(18개 메뉴 → 콘솔 새 창)
import { $, api, esc, toast, ui, openWin, downloadCsv } from "./util.js";
import { cleanSide } from "./cleans.js";

// TEXTOM 분석 내역 순서 (콘솔 메뉴 순서와 다르다)
export const ANALYSES = [
  ["단어분석", [["단어빈도", "word", "freq"], ["N-gram", "word", "ngram"], ["TF-IDF", "word", "tfidf"], ["시계열 분석", "word", "series"]]],
  ["매트릭스", [["매트릭스 1-mode", "matrix", "mode1"], ["매트릭스 2-mode", "matrix", "mode2"]]],
  ["네트워크 분석", [["네트워크 속성", "network", "attr"], ["중심성", "network", "centrality"], ["에고 네트워크", "network", "ego"],
    ["최단경로", "network", "shortest"], ["CONCOR", "network", "concor"], ["클러스터링", "network", "cluster"]]],
  ["토픽 분석", [["최적 토픽 성능", "topic", "perf"], ["LDA 토픽모델링", "topic", "lda"]]],
  ["감성 분석", [["문서분류", "senti", "doc"], ["감성어휘", "senti", "word"]]],
  ["QAP 가설검정", [["상관분석", "qap", "corr"], ["회귀분석", "qap", "reg"]]],
];
const ANALYZER = { kiwi: "Kiwi", en_token: "영문 토큰", "-": "-" };
export const POS = [["noun", "명사"], ["adjective", "형용사"], ["verb", "동사"], ["foreign", "외국어"], ["number", "숫자"], ["etc", "기타"]];

// 콘솔은 새 창으로 연다 (클릭 핸들러에서 바로 불러야 팝업 차단이 안 걸린다)
export const openConsole = (ds, v, m = "word", s = "freq") => openWin("console", { ds, v, m, s }, "console", 1500, 950);

export async function render(main, params) {
  main.innerHTML = `<div class="with-aside">
    <div class="contents clean_page analyze_page">
      <div class="box analist_tit"><span class="inp_modify_set dataname">
        <button id="btn_name_edit" title="데이터명 수정"><i class="fas fa-edit"></i></button>
        <input id="item_data_name" type="text" value="" disabled aria-label="데이터명">
        <button id="btn_name_ok" title="확인" hidden><i class="fas fa-check"></i></button></span></div>
      <div class="box mt24">
        <div class="box_top"><h2>분석 정보</h2><span class="guide box_guide">품사 기준 단어 개수는 원문을 기준으로 계산됩니다.</span>
          <span class="right"><button class="btn viewmr" id="btn_copy"><i class="far fa-copy"></i> 복사</button><button class="btn viewmr" id="btn_down"><i class="fas fa-file-download"></i> 다운</button></span></div>
        <div class="pd32"><table class="tbl02 pos_table"><thead><tr><th>정제버전</th><th>형태소분석기</th>${POS.map(([, t]) => `<th>${t}</th>`).join("")}<th>합계</th></tr></thead>
          <tbody id="pos_body"><tr><td colspan="9">정제목록이 존재하지 않습니다.</td></tr></tbody></table></div></div>
      <div class="box mt24">
        <div class="box_top"><h2>분석 내역</h2></div>
        <div class="pd32"><table class="tbl02 analysis_table"><thead><tr><th class="w16p">구분</th><th>세부기능</th><th class="w14p">바로가기</th></tr></thead>
          <tbody id="analysis_table"><tr><td colspan="3">분석 내역이 존재하지 않습니다.</td></tr></tbody></table></div></div>
    </div>
    <aside class="aside" id="side"></aside></div>`;

  let cur = null, curV = null, pos = null;
  const side = cleanSide($("#side", main), {
    button: "데이터 분석하기",
    onSelect: (g) => select(g),
    onDeleted: (g) => { if (cur?.key === g.key) cur = null; refresh(); },
  });
  const no = (g, v) => g.versions.findIndex((x) => x.v === v) + 1;

  const drawPos = async () => {
    const body = $("#pos_body", main);
    if (!cur) { body.innerHTML = `<tr><td colspan="9">정제목록이 존재하지 않습니다.</td></tr>`; return; }
    const g = cur, v = curV;  // 기다리는 사이 다른 데이터·버전으로 옮기면 늦은 응답은 버린다
    const sel = `<select id="ver_sel" aria-label="정제버전">${g.versions.map((x) => `<option value="${x.v}" ${x.v === v ? "selected" : ""}>${no(g, x.v)}</option>`).join("")}</select>`;
    body.innerHTML = `<tr><td>${sel}</td><td colspan="8"><span class="faint">불러오는 중…</span></td></tr>`;
    pos = null;
    const r = await api(`/api/datasets/${g.ds.id}/versions/${v}/pos`).catch(() => ({ analyzer: "-", pos_counts: null }));
    if (cur !== g || curV !== v) return;
    pos = r;
    const c = pos.pos_counts;
    body.innerHTML = `<tr><td>${sel}</td><td>${esc(ANALYZER[pos.analyzer] || pos.analyzer)}</td>
      ${POS.map(([k]) => `<td>${c ? `${c[k]}개` : "-"}</td>`).join("")}<td>${c ? `${Object.values(c).reduce((a, b) => a + b, 0)}개` : "-"}</td></tr>`;
    $("#ver_sel", main).onchange = (e) => { curV = +e.target.value; history.replaceState(null, "", `#/analyze?ds=${cur.ds.id}&v=${curV}`); drawPos(); };
  };
  const drawAnalyses = () => {
    $("#analysis_table", main).innerHTML = cur ? ANALYSES.map(([group, subs]) => subs.map(([name, m, s], i) => `<tr>
      ${i ? "" : `<td rowspan="${subs.length}">${group}</td>`}<td>${name}</td>
      <td><button class="btn lavender sm" data-m="${m}" data-s="${s}">분석하기</button></td></tr>`).join("")).join("")
      : `<tr><td colspan="3">분석 내역이 존재하지 않습니다.</td></tr>`;
  };
  const select = (g, v) => {
    cur = g;
    curV = g && g.versions.some((x) => x.v === v) ? v : g?.versions.at(-1).v ?? null;
    $("#item_data_name", main).value = g ? g.name : "데이터를 선택해주세요.";
    side.mark(g?.key ?? null);
    drawAnalyses();
    drawPos();
    if (g) history.replaceState(null, "", `#/analyze?ds=${g.ds.id}&v=${curV}`);
  };
  const refresh = async () => { await side.load(); select((cur && side.find(cur.ds.id, curV)) || side.groups()[0] || null, curV); };

  $("#analysis_table", main).addEventListener("click", (e) => {
    const b = e.target.closest("[data-m]");
    if (b) openConsole(cur.ds.id, curV, b.dataset.m, b.dataset.s);
  });
  side.goButton.onclick = () => {
    if (!cur) return ui.alert(side.running().length ? "정제중입니다. 완료된 후 다시 시도해 주세요." : "데이터를 선택해주세요.");
    openConsole(cur.ds.id, curV);
  };

  // 데이터명 수정 (정제 그룹 이름)
  const nameInput = $("#item_data_name", main);
  $("#btn_name_edit", main).onclick = () => {
    if (!cur) return ui.alert("데이터를 선택해주세요.");
    nameInput.disabled = false;
    nameInput.focus();
    $("#btn_name_edit", main).hidden = true;
    $("#btn_name_ok", main).hidden = false;
  };
  const saveName = async () => {
    const name = nameInput.value.trim();
    if (!name) return ui.alert("데이터명을 입력해주세요.");
    await api(`/api/datasets/${cur.ds.id}/versions/${cur.root}`, { method: "PATCH", json: { name } });
    nameInput.disabled = true;
    $("#btn_name_edit", main).hidden = false;
    $("#btn_name_ok", main).hidden = true;
    refresh();
  };
  $("#btn_name_ok", main).onclick = saveName;
  nameInput.addEventListener("keyup", (e) => e.key === "Enter" && saveName());

  // 분석 정보 복사 · 다운
  const posRow = () => {
    const c = pos?.pos_counts;
    return [String(no(cur, curV)), ANALYZER[pos?.analyzer] || "-", ...POS.map(([k]) => (c ? `${c[k]}개` : "-")), c ? `${Object.values(c).reduce((a, b) => a + b, 0)}개` : "-"];
  };
  const head = ["정제버전", "형태소분석기", ...POS.map(([, t]) => t), "합계"];
  $("#btn_copy", main).onclick = async () => {
    if (!cur) return ui.alert("데이터를 선택해주세요.");
    try { await navigator.clipboard.writeText(`${head.join("\t")}\n${posRow().join("\t")}`); toast("분석 정보를 복사했습니다."); } catch { ui.alert("클립보드에 복사할 수 없습니다."); }
  };
  $("#btn_down", main).onclick = () => (cur ? downloadCsv("분석 정보.csv", head, [posRow()]) : ui.alert("데이터를 선택해주세요."));

  await side.load();
  const want = params.ds && (side.find(params.ds, +params.v) || side.groups().filter((g) => g.ds.id === params.ds).at(0));
  select(want || side.groups()[0] || null, +params.v || null);
}
