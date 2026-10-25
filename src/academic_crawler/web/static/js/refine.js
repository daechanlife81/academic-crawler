// 데이터 전처리 (TEXTOM /refine/preprocess): 형태소 분석 · 데이터 정제 탭에서 [적용 »]으로 전처리 이력을 쌓고
// 오른쪽 [데이터 전처리하기 »]로 정제리스트에 새 버전을 만든다. 데이터는 수집리스트에서 골라 온다(ds=a,b).
import { $, $$, api, esc, ui, openWin, fmtSize } from "./util.js";
import { go } from "./app.js";

const COLS = { title: "제목", content: "본문", abstract_en: "다국어 초록" };
const ACADEMIC_COLS = { title: "제목", content: "국문 초록", abstract_en: "다국어 초록" };
const POS = [["noun", "명사"], ["verb", "동사"], ["adjective", "형용사"], ["foreign", "외국어"], ["number", "숫자"]];
const ANALYZER = { ko: ["kiwi", "Kiwi"], en: ["en_token", "영문 토큰"] };
const MAX_SPAM = 5;

const emptyHistory = () => ({
  select_data: { column: [] },
  pos_analysis: { apply: "-", language: "-", pos_tagger: "-", pos_select: [], user_dictionary: { apply: "-", dictionary: "-" } },
  preprocess: { apply: "-", duplicate: { apply: "-", column: [] }, spam_filtering: { apply: "-", column: [], keyword_list: [] } },
});

// 전처리 이력 행 [기능명, 상세내역] (TEXTOM history_list 와 같은 표기). 정제리스트 전처리 정보에도 쓴다.
export function historyRows(h) {
  const rows = [];
  if (h.select_data.column.length) rows.push(["컬럼선택", h.select_data.column.join(", ")]);
  const p = h.pos_analysis;
  if (p.apply === "True") {
    rows.push(["분석언어", p.language], ["분석기", p.pos_tagger], ["분석품사", p.pos_select.join(", ")]);
    rows.push(["사용자 사전", p.user_dictionary.apply === "True" ? "사용" : "선택안함"]);
  } else if (p.apply === "False") rows.push(["형태소 분석", "선택안함"]);
  const c = h.preprocess;
  if (c.apply === "True") {
    rows.push(["중복제거", c.duplicate.apply === "True" ? `완전일치(${c.duplicate.column.join(", ")})` : "선택안함"]);
    const s = c.spam_filtering;
    rows.push(["스팸 필터링", s.apply === "True"
      ? `키워드(${s.column.join(", ")})<br>${s.keyword_list.map((k) => `•${k.connect_type ? `${k.connect_type} | ` : ""}${k.filter_type} | ${esc(k.keyword)}`).join("<br>")}`
      : "선택안함"]);
  } else if (c.apply === "False") rows.push(["데이터 정제", "선택안함"]);
  return rows;
}

// 저장된 정제 옵션(새 형식·예전 형식) → 이력 구조
export function historyOf(o = {}) {
  const h = emptyHistory();
  if (o.source) return h;
  h.select_data.column = o.columns || ["title", "content"];
  h.pos_analysis = o.morph === false ? { ...h.pos_analysis, apply: "False" } : {
    apply: "True", language: o.language || "ko", pos_tagger: ANALYZER[o.language || "ko"][0], pos_select: o.pos || ["noun"],
    user_dictionary: { apply: o.dictionary || o.dictionaries?.length ? "True" : "False", dictionary: o.dictionary || (o.dictionaries || []).join(", ") || "-" },
  };
  const spamRules = o.spam_rules || [
    ...(o.spam_include || "").split(/[\n,]/).filter((w) => w.trim()).map((w) => ({ word: w.trim(), type: "include", op: o.spam_mode })),
    ...(o.spam_exclude || "").split(/[\n,]/).filter((w) => w.trim()).map((w) => ({ word: w.trim(), type: "exclude", op: o.spam_mode })),
  ];
  h.preprocess = o.clean === false ? { ...h.preprocess, apply: "False" } : {
    apply: "True",
    duplicate: { apply: o.dedup === false ? "False" : "True", column: o.dedup === false ? [] : o.dedup_columns || h.select_data.column },
    spam_filtering: o.spam ? { apply: "True", column: o.spam_columns || [], keyword_list: spamRules.map((r, i) =>
      ({ keyword: r.word, filter_type: r.type, ...(i ? { connect_type: r.op || "and" } : {}) })) } : { apply: "False", column: [], keyword_list: [] },
  };
  return h;
}

const colList = (name, cols) => `<li><input type="checkbox" id="${name}_all" data-all="${name}" checked disabled><label for="${name}_all">전체</label></li>` +
  Object.entries(cols).map(([k, v]) => `<li><input type="checkbox" id="${name}_${k}" name="${name}" value="${k}" checked><label for="${name}_${k}">${v}</label></li>`).join("");
const seg = (name, items, checked) => `<span class="seg_t">${items.map(([v, t]) =>
  `<input type="radio" id="${name}_${v}" name="${name}" value="${v}" ${v === checked ? "checked" : ""}><label for="${name}_${v}">${t}</label>`).join("")}</span>`;
const spamRow = (first) => `<div class="keyw_area">${first ? "" : `<select name="connect_type" class="w15p" aria-label="연결"><option value="and">AND</option><option value="or">OR</option></select>`}
  <select name="filter_type" class="w15p" aria-label="포함·제외"><option value="include">포함</option><option value="exclude">제외</option></select>
  <input type="text" name="filt_keyword" placeholder="필터링할 키워드를 입력하세요." aria-label="필터링할 키워드">
  ${first ? `<button type="button" class="btn m_violet" data-addspam title="키워드추가"><i class="fas fa-plus"></i></button>`
    : `<button type="button" class="btn m_grey" data-delspam title="키워드삭제"><i class="fas fa-minus"></i></button>`}</div>`;

export async function render(main, params) {
  const ids = (params.ds || "").split(",").filter(Boolean);
  const [metas, groups] = await Promise.all([Promise.all(ids.map((id) => api(`/api/datasets/${id}`).catch(() => null))), api("/api/dict").catch(() => [])]);
  const data = metas.filter(Boolean);
  // 컬럼: 포털·통합은 제목/본문, 학술은 제목/국문 초록/다국어 초록, 제목 없는 보유데이터는 본문만
  const academic = data.length && data.every((m) => m.origin === "academic");
  const noTitle = data.length && data.every((m) => m.origin === "upload") &&
    !(await Promise.all(data.map((m) => api(`/api/datasets/${m.id}/docs?size=20`)))).some((d) => d.rows.some((r) => r.title));
  const cols = academic ? ACADEMIC_COLS : noTitle ? { content: "본문" } : { title: "제목", content: "본문" };
  const preserveDuplicates = data.some((m) => ["review", "community"].includes(m.info?.preset) || ["comment", "transcript", "visual_text"].includes(m.info?.kind));
  let H = emptyHistory();

  main.innerHTML = `<div class="with-aside">
    <div class="contents pre_page">
      <div class="tab_fd num02" role="tablist"><a class="on" data-tab="morph">형태소 분석</a><a data-tab="clean">데이터 정제</a></div>
      <div data-pane="morph"><div class="box"><div class="preprocess_cont">
        <section class="boxcont tline"><h5>컬럼선택</h5><div class="boxcont_body"><ul class="chk_list" id="chk_column">${colList("col", cols)}</ul>
          <span class="guide">텍스트 분석을 진행할 컬럼을 선택해주세요.</span></div></section>
        <section class="boxcont tline"><h5>형태소 분석</h5><div class="boxcont_body">${seg("opt", [["True", "옵션선택"], ["False", "선택안함"]], "True")}
          <span class="guide" data-when="opt_False">형태소 분석을 적용하지 않고 수집된 원문 그대로 분석을 진행합니다.</span></div></section>
        <div data-when="opt_True">
          <section class="boxcont"><h5>분석언어</h5><div class="boxcont_body">${seg("lang", [["ko", "한국어"], ["en", "ENG"]], "ko")}</div></section>
          <section class="boxcont"><h5>분석기</h5><div class="boxcont_body">
            <div data-when="lang_ko">${seg("morph_ko", [["kiwi", "Kiwi"]], "kiwi")}
              <span class="guide">Kiwi(kiwipiepy)는 이 컴퓨터에서 한국어 형태소를 나누는 오픈소스 형태소 분석기로, TEXTOM의 MeCab-IMC 자리입니다.<br>사용자 사전 단어는 고유명사로 등록해 쪼개지 않습니다.</span></div>
            <div data-when="lang_en">${seg("morph_en", [["en_token", "영문 토큰"]], "en_token")}
              <span class="guide">영문 단어를 소문자로 나누고 영어 불용어(the, and …)를 뺍니다. TEXTOM의 CoreNLP 자리이며, 품사는 나누지 않습니다.</span></div></div></section>
          <section class="boxcont"><h5>분석품사</h5><div class="boxcont_body"><ul class="chk_list" id="chk_pos">${POS.map(([v, t]) =>
            `<li><input type="checkbox" id="pos_${v}" name="pos" value="${v}" ${v === "noun" ? "checked disabled" : ""}><label for="pos_${v}">${t}</label></li>`).join("")}</ul></div></section>
          <section class="boxcont"><h5>사용자 사전</h5><div class="boxcont_body">
            <div class="dic_line">${seg("user_dict", [["True", "사용"], ["False", "사용안함"]], "False")}
              <a class="btn grey" href="#/dict" target="_blank" rel="noopener" data-when="user_dict_True"><i class="fas fa-cog"></i>사용자사전설정</a></div>
            <div class="seldict" data-when="user_dict_True">사전 지정 <select id="user_dict" aria-label="사전 지정"><option value="-"> - </option>
              ${groups.map((g) => `<option value="${esc(g.name)}">${esc(g.name)} (${g.used}/${g.count})</option>`).join("")}</select>
              <span class="guide">정제할 키워드를 사용자사전에 먼저 등록해주세요. (오른쪽 위 acrawl ▾ - 사용자사전)<br>
                <em>여러 번 분석하실 경우, 사용자 사전을 이용하시면 반복적인 작업 없이 빠르고 효율적인 분석이 가능합니다.</em></span></div></div></section>
        </div></div></div>
        <div class="btnarea apply"><button class="btn mint round" data-apply="morph">적용 <i class="fas fa-angle-double-right"></i></button></div></div>
      <div data-pane="clean" hidden><div class="box"><div class="preprocess_cont">
        <section class="boxcont tline"><h5>데이터 정제</h5><div class="boxcont_body">${seg("copt", [["True", "옵션선택"], ["False", "선택안함"]], "True")}
          <span class="guide" data-when="copt_False">데이터 정제를 적용하지 않고 분석을 진행합니다.</span></div></section>
        <div data-when="copt_True">
          <section class="boxcont"><h5>중복제거 <span class="tooltip"><i class="fas fa-question-circle"></i><span><strong>선택한 항목을 기준으로 중복 데이터를 제거합니다.</strong>
            - 완전일치 : 선택한 컬럼을 기준으로 값이 완전히 일치하는 데이터를 제거합니다.<em>※ 제거한 데이터는 번호를 지키려고 빈 칸으로 남기고 분석에서 뺍니다.</em></span></span></h5>
            <div class="boxcont_body">${seg("dup", [["True", "완전일치"], ["False", "선택안함"]], preserveDuplicates ? "False" : "True")}
              <div class="preprocess_wrap" data-when="dup_True"><h6>컬럼 선택</h6><ul class="chk_list" id="chk_dup_column">${colList("dup_col", cols)}</ul></div></div></section>
          <section class="boxcont"><h5>스팸 필터링 <span class="tooltip"><i class="fas fa-question-circle"></i><span><strong>선택한 컬럼을 기준으로 특정 단어를 포함한 데이터를 남기거나, 제거합니다.</strong>
            1. 키워드 포함 : 해당 단어를 포함한 데이터만 분석에 활용합니다.<br>2. 키워드 제외 : 해당 단어를 포함한 데이터를 분석에서 제외합니다.<br>
            3. AND : 입력한 키워드 포함·제외 조건을 '모두 만족'하도록 필터링합니다.<br>4. OR : 입력한 키워드 포함·제외 조건 중 '하나만 만족'하여도 필터링합니다.</span></span></h5>
            <div class="boxcont_body">${seg("filt", [["True", "키워드"], ["False", "선택안함"]], "True")}
              <div data-when="filt_True"><div class="preprocess_wrap"><h6>컬럼 선택</h6><ul class="chk_list" id="chk_filt_column">${colList("filt_col", cols)}</ul></div>
                <div class="preprocess_wrap"><h6>키워드</h6><div class="keyword_input" id="spam_list">${spamRow(true)}</div></div></div></div></section>
        </div></div></div>
        <div class="btnarea apply"><button class="btn mint round" data-apply="clean">적용 <i class="fas fa-angle-double-right"></i></button></div></div>
    </div>
    <aside class="aside">
      <div class="box_top"><h2>전처리 데이터</h2></div>
      <section class="pd20 aside_sec" id="pretreat_list">${data.length ? data.map((m) => `<div class="boxchoice preview pre_origin"><div><h6>▸ ${esc(m.name)}</h6>
          <span>${esc(m.info?.start ? `${m.info.start} ~ ${m.info.end}` : m.period ? `${m.period[0]} ~ ${m.period[1]}` : fmtSize(m.size))}</span></div>
          <button class="btn line lavender sm" data-preview="${m.id}"><i class="fas fa-eye"></i> 미리보기</button></div>`).join("")
        + (data.length > 1 ? `<label class="integration"><input type="checkbox" id="chk_integration" checked>데이터 통합하기</label>` : "")
        : `<div class="empty_area"><i class="fas fa-tasks"></i><p>선택된 수집 데이터가 없습니다.<br><a href="#/collects">수집리스트</a>에서 분석할 데이터를 선택해 주세요.</p></div>`}</section>
      <div class="box_top tline"><h2>전처리 이력</h2><span class="right"><button class="btn_delete" id="btn_remove_list"><i class="fas fa-trash-alt"></i> 삭제</button></span></div>
      <section class="pd20 aside_sec"><table class="tbl01 history"><thead><tr><th class="w4p"><input type="checkbox" id="check_all" aria-label="전체 선택"></th><th class="w38p">기능명</th><th>상세내역</th></tr></thead>
        <tbody id="history_list"></tbody></table></section>
      <div class="btnarea_aside pd20"><button class="btn_violet_round" id="pretreatSubmit">데이터 전처리하기 <i class="fas fa-angle-double-right"></i></button></div>
    </aside></div>`;

  const val = (name) => $(`input[name=${name}]:checked`, main)?.value;
  const checked = (name) => $$(`input[name=${name}]:checked`, main).map((i) => i.value);
  const sync = () => $$("[data-when]", main).forEach((el) => { const [k, v] = el.dataset.when.split(/_(?=[^_]+$)/); el.hidden = val(k) !== v; });
  main.addEventListener("change", (e) => {
    const t = e.target;
    if (t.dataset.all) $$(`input[name=${t.dataset.all}]`, main).forEach((b) => (b.checked = true));
    const group = t.name && $(`#${t.name}_all`, main);
    if (group) {
      const boxes = $$(`input[name=${t.name}]`, main);
      if (!boxes.some((b) => b.checked)) ui.alert("하나 이상의 컬럼을 선택해주세요.");
      group.checked = group.disabled = boxes.every((b) => b.checked);
    }
    if (t.dataset.all) t.disabled = true;
    sync();
  });
  sync();
  $$(".tab_fd a", main).forEach((a) => (a.onclick = () => {
    $$(".tab_fd a", main).forEach((x) => x.classList.toggle("on", x === a));
    $$("[data-pane]", main).forEach((p) => (p.hidden = p.dataset.pane !== a.dataset.tab));
  }));
  main.addEventListener("click", (e) => {
    if (e.target.closest("[data-addspam]")) {
      if ($$("input[name=filt_keyword]", main).length >= MAX_SPAM) return ui.alert("스팸 필터링 키워드는 5개까지 등록 가능합니다.");
      $("#spam_list", main).insertAdjacentHTML("beforeend", spamRow(false));
    }
    if (e.target.closest("[data-delspam]")) e.target.closest(".keyw_area").remove();
    const pv = e.target.closest("[data-preview]");
    if (pv) openWin("preview", { ds: pv.dataset.preview }, "preview", 900, 900);
  });

  const drawHistory = () => {
    $("#history_list", main).innerHTML = historyRows(H).map(([k, v], i) =>
      `<tr id="history_${i}"><td><input type="checkbox" name="history" value="${esc(k)}" aria-label="${esc(k)} 선택"></td><td>${esc(k)}</td><td class="l">${v}</td></tr>`).join("");
    $("#check_all", main).checked = false;
  };
  // 적용: 탭의 설정을 전처리 이력에 넣는다 (TEXTOM apply_history)
  $$("[data-apply]", main).forEach((b) => (b.onclick = () => {
    if (b.dataset.apply === "morph") {
      const column = checked("col");
      if (!column.length) return ui.alert("하나 이상의 컬럼을 선택해주세요.");
      H.select_data.column = column;
      const lang = val("lang");
      H.pos_analysis = val("opt") === "False" ? { ...emptyHistory().pos_analysis, apply: "False" } : {
        apply: "True", language: lang, pos_tagger: ANALYZER[lang][0], pos_select: checked("pos"),  // 명사는 늘 체크(비활성)
        user_dictionary: { apply: val("user_dict"), dictionary: val("user_dict") === "True" ? $("#user_dict", main).value : "-" },
      };
    } else {
      const c = { apply: val("copt"), duplicate: { apply: "-", column: [] }, spam_filtering: { apply: "-", column: [], keyword_list: [] } };
      if (c.apply === "True") {
        c.duplicate = { apply: val("dup"), column: val("dup") === "True" ? checked("dup_col") : [] };
        if (c.duplicate.apply === "True" && !c.duplicate.column.length) return ui.alert("하나 이상의 컬럼을 선택해주세요.");
        c.spam_filtering = { apply: val("filt"), column: [], keyword_list: [] };
        if (c.spam_filtering.apply === "True") {
          c.spam_filtering.column = checked("filt_col");
          if (!c.spam_filtering.column.length) return ui.alert("하나 이상의 컬럼을 선택해주세요.");
          for (const [i, row] of $$("#spam_list .keyw_area", main).entries()) {
            const keyword = $("input", row).value.trim();
            if (!keyword) return ui.alert("필터링할 키워드를 입력하세요.");
            c.spam_filtering.keyword_list.push({ keyword, filter_type: $("[name=filter_type]", row).value, ...(i ? { connect_type: $("[name=connect_type]", row).value } : {}) });
          }
        }
      }
      H.preprocess = c;
    }
    drawHistory();
  }));
  $("#check_all", main).onchange = (e) => $$("input[name=history]", main).forEach((b) => (b.checked = e.target.checked));
  // 이력 삭제: 그 항목 설정만 처음 상태로 (모두 고르면 전체 초기화)
  $("#btn_remove_list", main).onclick = () => {
    const picked = checked("history"), all = $$("input[name=history]", main).length;
    if (picked.length === all) H = emptyHistory();
    else for (const item of picked) {
      const e = emptyHistory();
      if (item === "컬럼선택") H.select_data = e.select_data;
      else if (item === "형태소 분석") H.pos_analysis = e.pos_analysis;
      else if (item === "분석언어") H.pos_analysis.language = "-";
      else if (item === "분석기") H.pos_analysis.pos_tagger = "-";
      else if (item === "분석품사") H.pos_analysis.pos_select = [];
      else if (item === "사용자 사전") H.pos_analysis.user_dictionary = e.pos_analysis.user_dictionary;
      else if (item === "데이터 정제") H.preprocess = e.preprocess;
      else if (item === "중복제거") H.preprocess.duplicate = e.preprocess.duplicate;
      else if (item === "스팸 필터링") H.preprocess.spam_filtering = e.preprocess.spam_filtering;
    }
    drawHistory();
  };
  // 데이터 전처리하기: TEXTOM 과 같은 순서로 검사한 뒤 등록
  $("#pretreatSubmit", main).onclick = async () => {
    if (!data.length) return ui.alert("선택된 수집 데이터가 없습니다. 수집리스트에서 분석할 데이터를 선택 해 주세요.");
    const p = H.pos_analysis, c = H.preprocess, cols = H.select_data.column;
    const msg = !cols.length ? "하나 이상의 컬럼을 선택해주세요."
      : p.apply === "-" ? "형태소 분석 옵션을 선택해주세요."
      : p.apply === "True" && p.language === "-" ? "분석언어 옵션을 선택해주세요."
      : p.apply === "True" && p.pos_tagger === "-" ? "분석기 옵션을 선택해주세요."
      : p.apply === "True" && !p.pos_select.length ? "분석품사 옵션을 선택해주세요."
      : p.apply === "True" && p.user_dictionary.apply === "-" ? "사용자 사전 분석 옵션을 선택해주세요."
      : p.apply === "True" && p.user_dictionary.apply === "True" && p.user_dictionary.dictionary === "-" ? "사용자 사전 분석 옵션 - 사전을 지정해주세요."
      : c.apply === "-" ? "데이터 정제 옵션을 선택해주세요."
      : c.apply === "True" && c.duplicate.apply === "-" ? "중복제거 옵션을 선택해주세요."
      : c.apply === "True" && c.duplicate.apply === "True" && !c.duplicate.column.every((x) => cols.includes(x)) ? "중복제거 컬럼선택이 전체 컬럼선택 옵션에 포함되지 않습니다."
      : c.apply === "True" && c.spam_filtering.apply === "-" ? "스팸 필터링 옵션을 선택해주세요."
      : c.apply === "True" && c.spam_filtering.apply === "True" && !c.spam_filtering.column.length ? "스팸 필터링 컬럼을 하나 이상 선택해주세요."
      : c.apply === "True" && c.spam_filtering.apply === "True" && !c.spam_filtering.column.every((x) => cols.includes(x)) ? "스팸 필터링 컬럼선택이 전체 컬럼선택 옵션에 포함되지 않습니다."
      : "";
    if (msg) return ui.alert(msg);
    const options = {
      columns: cols, morph: p.apply === "True", language: p.language === "-" ? "ko" : p.language, pos: p.pos_select.length ? p.pos_select : ["noun"],
      dictionary: p.user_dictionary.apply === "True" ? p.user_dictionary.dictionary : null,
      clean: c.apply === "True", dedup: c.duplicate.apply === "True", dedup_columns: c.duplicate.column.length ? c.duplicate.column : cols,
      spam: c.spam_filtering.apply === "True", spam_columns: c.spam_filtering.column.length ? c.spam_filtering.column : cols,
      spam_rules: c.spam_filtering.keyword_list.map((k) => ({ word: k.keyword, type: k.filter_type, op: k.connect_type || "and" })),
    };
    try {
      await api("/api/refine", { json: { ids: data.map((m) => m.id), merge: $("#chk_integration", main)?.checked ?? true, options } });
    } catch (e) {
      return ui.alert(e.message);
    }
    await ui.alert("성공적으로 등록되었습니다. 정제리스트로 이동합니다.");
    go("cleans");
  };
  drawHistory();
  if (!data.length) ui.alert("선택된 수집 데이터가 없습니다. 수집리스트에서 분석할 데이터를 선택 해 주세요.");
}
