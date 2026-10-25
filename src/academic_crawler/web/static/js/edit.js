// 키워드 정제 (새 창, TEXTOM /clean_word): 원문/정제 데이터 · 분석 결과(TF / N-gram) · 단어 변경 · 수정내역
// → 신규버전 생성 / 기존버전 적용. 저장하면 정제리스트(연 창)를 다시 그린다.
import { $, $$, api, esc, ui, layer, emptyHtml, refreshOpener } from "./util.js";

const NGRAM = [["ai-auto", "AI 자동정제"], ["2", "Bigram"], ["3", "Trigram"], ["4", "Tetragram"]];
const DOC_PAGE = 100;

export async function render(main, params) {
  const meta = await api(`/api/datasets/${params.ds}`).catch(() => null);
  const ver = meta?.versions.find((x) => x.v === +params.v);
  if (!ver) { main.innerHTML = emptyHtml("정제 버전을 찾을 수 없습니다. 정제리스트에서 다시 열어 주세요."); return; }
  const base = `/api/datasets/${meta.id}/versions/${ver.v}`;
  main.innerHTML = `<div class="win_page cw_page">
    <div class="win_head center"><h1>키워드 정제</h1></div>
    <div class="cw_body">
      <section class="cw_left"><h3>원문/정제 데이터</h3>
        <div class="pop_tab"><button data-doc="raw">원문</button><button data-doc="tok" class="on">정제</button></div>
        <div class="table_box"><div class="pop_cont_top"><span><b id="d_count">-</b> 건 검색 / 총 <span id="d_total">-</span> 건</span>
          <div class="search_input"><input type="text" id="dq" placeholder="검색할 단어" aria-label="원문 검색"><a id="dgo" title="검색"><i class="fas fa-search fa-lg"></i></a></div></div>
          <div class="cw_scroll" id="doc_scroll"><table class="doc_table"><tbody id="doc_body"></tbody></table><div id="doc_more"></div></div></div>
      </section>
      <section class="cw_right">
        <div class="cw_anal"><h3>분석 결과</h3>
          <div class="pop_tab"><button data-w="tf" class="on">TF</button><button data-w="ngram">N-gram</button></div>
          <div class="table_box"><div class="pop_cont_top"><span><b id="w_count">-</b> 건 검색 / 총 <span id="w_total">-</span> 건</span>
            <div class="search_input"><span class="tooltip right" id="ai_tip" hidden><i class="fas fa-question-circle"></i><span>AI를 기반으로 단어가 연속해서 나타날 확률을 계산하여 정제할 단어를 추천합니다.
              <em>acrawl 은 함께 나오는 빈도 × PMI(점별 상호정보량) 점수로 추천합니다.</em></span></span>
              <select id="ng_sel" hidden aria-label="N-gram 종류">${NGRAM.map(([v, t]) => `<option value="${v}">${t}</option>`).join("")}</select>
              <input type="text" id="wq" placeholder="검색할 단어" aria-label="단어 검색"><a id="wgo" title="검색"><i class="fas fa-search fa-lg"></i></a></div></div>
            <div class="cw_scroll w_scroll"><table class="clean_table"><thead id="w_head"></thead><tbody id="w_body"></tbody></table></div></div></div>
        <div class="refine_box_wrap">
          <div class="refine_box"><div class="refine_tit"><h4>단어 변경</h4><span class="guide">※ 정확한일치, 대소문자 구분</span></div>
            <ul class="boxcont_radio cw_mode"><li><input type="radio" name="mode" id="tab_change" value="change" checked><label for="tab_change">변경</label></li>
              <li><input type="radio" name="mode" id="tab_remove" value="remove"><label for="tab_remove">제거</label></li></ul>
            <div class="before_list" id="before_list"></div>
            <div data-mode="change"><div class="cw_arrow"><i class="fas fa-long-arrow-alt-down"></i></div>
              <input type="text" id="after" placeholder="수정할 단어를 입력하세요." aria-label="수정할 단어"></div>
            <p class="check_wrap" data-mode="remove" hidden><input type="checkbox" id="remove_doc"><label for="remove_doc">변경할 단어를 포함한 데이터 제거</label>
              <span class="tooltip"><i class="fas fa-question-circle"></i><span>'변경할 단어를 포함한 데이터 제거'를 체크하면 입력한 단어를 포함하는 문서를 원문에서 모두 제거합니다.<br>
                ※ 단어만 삭제하기를 원하는 경우 필히 체크 해제 ※</span></span></p>
          </div>
          <button class="btn mint cw_push" id="push" title="수정내역에 추가"><i class="fas fa-angle-double-right"></i></button>
          <div class="refine_box"><div class="refine_tit"><h4>수정내역</h4></div>
            <div class="cw_tools"><button class="btn lavender" id="dict_btn"><i class="fas fa-book-open"></i> 사용자 사전</button>
              <button class="btn_delete" id="del_log"><i class="fas fa-trash-alt"></i> 삭제</button></div>
            <div class="cw_scroll log_scroll"><table class="tbl01 log_table"><thead><tr><th><input type="checkbox" id="log_all" aria-label="전체 선택"></th><th>정제 전</th><th>정제 후</th></tr></thead>
              <tbody id="log_body"></tbody></table></div>
          </div>
        </div>
      </section>
    </div>
    <div class="cw_foot"><button class="btn grey round" id="save_new"><i class="fas fa-plus"></i> 신규버전 생성</button>
      <button class="btn mint round" id="save_apply"><i class="fas fa-check"></i> 기존버전 적용</button></div>
  </div>`;

  /* 원문/정제: 스크롤하면 100건씩 더 불러온다 */
  let docTab = "tok", docPage = 0, docDone = false, docBusy = false;
  const loadDocs = async (reset) => {
    if (reset) { docPage = 0; docDone = false; $("#doc_body", main).innerHTML = ""; }
    if (docDone || docBusy) return;
    docBusy = true;
    const q = $("#dq", main).value.trim();
    try {
      const d = await api(`/api/datasets/${meta.id}/docs?page=${docPage + 1}&size=${DOC_PAGE}&q=${encodeURIComponent(q)}${docTab === "tok" ? `&v=${ver.v}` : ""}`);
      docPage += 1;
      docDone = docPage * DOC_PAGE >= d.total;
      $("#d_count", main).textContent = q ? d.total.toLocaleString() : "-";
      $("#d_total", main).textContent = (docTab === "tok" ? ver.count : meta.count).toLocaleString();
      $("#doc_body", main).insertAdjacentHTML("beforeend", d.rows.map((r) => `<tr><td class="no">${r.no}</td>
        <td>${docTab === "tok" ? esc(r.tokens) || '<span class="faint">-</span>' : `${r.title ? `<b>${esc(r.title)}</b> ` : ""}${esc(r.content)}`}</td></tr>`).join(""));
    } catch (e) {
      ui.alert(e.message);
    } finally {
      docBusy = false;  // 실패해도 풀어야 검색·탭·스크롤로 다시 시도할 수 있다
    }
  };
  new IntersectionObserver((es) => es[0].isIntersecting && loadDocs(false), { root: $("#doc_scroll", main) }).observe($("#doc_more", main));
  $$("[data-doc]", main).forEach((b) => (b.onclick = () => {
    docTab = b.dataset.doc;
    $$("[data-doc]", main).forEach((x) => x.classList.toggle("on", x === b));
    loadDocs(true);
  }));
  $("#dgo", main).onclick = () => loadDocs(true);
  $("#dq", main).addEventListener("keydown", (e) => e.key === "Enter" && loadDocs(true));

  /* 분석 결과: TF / N-gram */
  let wTab = "tf", wRows = [];  // [{before, after, tf}]
  const loadWords = async () => {
    const ng = $("#ng_sel", main).value;
    $("#ng_sel", main).hidden = $("#ai_tip", main).hidden = wTab !== "ngram";
    if (wTab === "tf") {
      const t = (await api(`${base}/tables?kinds=freq`)).freq;
      wRows = t.rows.map((r) => ({ before: r[0], tf: r[1] }));
    } else if (ng === "ai-auto") {
      const t = await api(`${base}/suggest?n=2&top=500`);
      const c = (k) => t.columns.indexOf(k);
      wRows = t.rows.map((r) => ({ before: r[c("ngram")], after: r[c("suggest")], tf: r[c("freq")] }));
    } else {
      const t = (await api(`${base}/tables?kinds=ngram&n=${ng}`)).ngram;
      const words = t.columns.filter((k) => /^word/.test(k) || k === "ngram"), f = t.columns.indexOf("freq");
      wRows = t.rows.map((r) => { const b = words.map((k) => r[t.columns.indexOf(k)]).join(" "); return { before: b, after: b.replace(/ /g, ""), tf: r[f] }; });
    }
    drawWords();
  };
  const drawWords = () => {
    const q = $("#wq", main).value.trim(), rows = q ? wRows.filter((r) => r.before.includes(q)) : wRows;
    $("#w_count", main).textContent = q ? rows.length.toLocaleString() : "-";
    $("#w_total", main).textContent = wRows.length.toLocaleString();
    $("#w_head", main).innerHTML = wTab === "tf" ? "<tr><th>선택</th><th>번호</th><th>단어</th><th>빈도</th></tr>"
      : "<tr><th>선택</th><th>번호</th><th>정제 전</th><th>정제 후</th><th>TF</th></tr>";
    const picked = new Set(befores());
    $("#w_body", main).innerHTML = rows.slice(0, 5000).map((r, i) => `<tr><td><input type="checkbox" data-b="${esc(r.before)}" data-a="${esc(r.after || "")}" ${picked.has(r.before) ? "checked" : ""} aria-label="${esc(r.before)} 선택"></td>
      <td>${i + 1}</td><td>${esc(r.before)}</td>${wTab === "tf" ? "" : `<td>${esc(r.after)}</td>`}<td>${r.tf}</td></tr>`).join("")
      || `<tr><td colspan="5" class="no_list">결과가 없습니다.</td></tr>`;
  };
  $$("[data-w]", main).forEach((b) => (b.onclick = () => {
    wTab = b.dataset.w;
    $$("[data-w]", main).forEach((x) => x.classList.toggle("on", x === b));
    loadWords();
  }));
  $("#ng_sel", main).onchange = loadWords;
  $("#wgo", main).onclick = drawWords;
  $("#wq", main).addEventListener("keydown", (e) => e.key === "Enter" && drawWords());

  /* 단어 변경: 표에서 체크한 단어는 변경할 단어 행으로 들어간다 */
  const beforeRow = (value = "", first = false) => `<div class="keyw_area"><input type="text" name="keyword_before" value="${esc(value)}"
    placeholder="변경할 단어를 위에서 선택하거나 입력하세요." aria-label="변경할 단어">${first
      ? `<button type="button" class="btn m_violet" data-addb title="키워드추가"><i class="fas fa-plus"></i></button>`
      : `<button type="button" class="btn m_grey" data-delb title="키워드삭제"><i class="fas fa-minus"></i></button>`}</div>`;
  const befores = () => $$("input[name=keyword_before]", main).map((i) => i.value.trim()).filter(Boolean);
  const resetBefores = () => { $("#before_list", main).innerHTML = beforeRow("", true); };
  resetBefores();
  const addBefore = (word) => {
    const empty = $$("input[name=keyword_before]", main).find((i) => !i.value.trim());
    if (empty) empty.value = word;
    else $("#before_list", main).insertAdjacentHTML("beforeend", beforeRow(word));
  };
  $("#before_list", main).addEventListener("click", (e) => {
    if (e.target.closest("[data-addb]")) $("#before_list", main).insertAdjacentHTML("beforeend", beforeRow());
    if (e.target.closest("[data-delb]")) e.target.closest(".keyw_area").remove();
  });
  $("#w_body", main).addEventListener("change", (e) => {
    const b = e.target.dataset.b;
    if (b === undefined) return;
    if (e.target.checked) {
      addBefore(b);
      if (e.target.dataset.a && !$("#after", main).value.trim()) $("#after", main).value = e.target.dataset.a;
    } else {
      const input = $$("input[name=keyword_before]", main).find((i) => i.value.trim() === b);
      if (input) { if (input.closest(".keyw_area").querySelector("[data-addb]")) input.value = ""; else input.closest(".keyw_area").remove(); }
    }
  });
  const mode = () => $("input[name=mode]:checked", main).value;
  $$("input[name=mode]", main).forEach((r) => (r.onchange = () => $$("[data-mode]", main).forEach((el) => (el.hidden = el.dataset.mode !== mode()))));

  /* 수정내역 */
  let log = (ver.changes || []).map((c) => ({ before: c.before, after: c.after || "", drop: !!c.drop, saved: true }));
  const drawLog = () => {
    $("#log_body", main).innerHTML = log.map((c, i) => `<tr class="${c.saved ? "saved" : ""}"><td><input type="checkbox" data-i="${i}" aria-label="${esc(c.before)} 선택"></td>
      <td>${esc(c.before)}</td><td>${c.drop ? '<span class="faint">(데이터 제거)</span>' : c.after ? esc(c.after) : '<span class="faint">(단어 제거)</span>'}</td></tr>`).join("");
    $("#log_all", main).checked = false;
  };
  const addLog = (entries) => {
    for (const e of entries) {
      log = log.filter((x) => x.saved || x.before !== e.before);
      log.push(e);
    }
    drawLog();
  };
  $("#push", main).onclick = () => {
    const words = befores();
    if (!words.length) return ui.alert("변경할 단어를 입력해주세요.");
    if (mode() === "change") {
      const after = $("#after", main).value.trim();
      if (!after) return ui.alert("수정할 단어를 입력해주세요.");
      addLog(words.filter((w) => w !== after).map((w) => ({ before: w, after, drop: false })));
    } else {
      const drop = $("#remove_doc", main).checked;
      addLog(words.map((w) => ({ before: w, after: "", drop })));
    }
    resetBefores();
    $("#after", main).value = "";
    $$("#w_body input:checked", main).forEach((b) => (b.checked = false));
  };
  $("#log_all", main).onchange = (e) => $$("#log_body input", main).forEach((b) => (b.checked = e.target.checked));
  $("#del_log", main).onclick = () => {
    const out = new Set($$("#log_body input:checked", main).map((b) => +b.dataset.i));
    if (!out.size) return ui.alert("삭제할 수정내역을 선택해주세요.");
    log = log.filter((_, i) => !out.has(i));
    drawLog();
  };
  $("#dict_btn", main).onclick = () => dictPopup(log.filter((c) => !c.saved), addLog);

  /* 저장 */
  const save = async (how) => {
    const fresh = log.filter((c) => !c.saved);
    if (!fresh.length) return ui.alert("수정내역이 없습니다.");
    if (how === "apply" && !(await ui.confirm("수정내역을 기존 버전에 적용하시겠습니까?\n변경 내용을 적용한 후에는 수정 전으로 되돌릴 수 없습니다."))) return;
    const body = { changes: fresh.filter((c) => !c.drop).map((c) => [c.before, c.after]), drop: fresh.filter((c) => c.drop).map((c) => c.before), mode: how };
    try {
      const r = await api(`${base}/edit`, { json: body });
      await ui.alert(how === "apply" ? "기존버전에 적용되었습니다." : "신규버전이 생성되었습니다.");
      refreshOpener();
      const before = location.href;
      location.hash = `#/edit?ds=${meta.id}&v=${r.v}`;
      // 기존버전 적용은 주소가 그대로라 hashchange 가 나지 않는다: 직접 띄워 서버 상태로 다시 그린다 (안 그러면 같은 수정내역이 다음 저장에 또 올라간다)
      if (location.href === before) window.dispatchEvent(new HashChangeEvent("hashchange"));
    } catch (e) {
      ui.alert(e.message);
    }
  };
  $("#save_new", main).onclick = () => save("new");
  $("#save_apply", main).onclick = () => save("apply");

  drawLog();
  loadDocs(true);
  loadWords();
}

// 사용자 사전: 불러오기(그룹의 사용 단어를 수정내역에) | 등록하기(새 사전으로 저장)
async function dictPopup(fresh, addLog) {
  const groups = await api("/api/dict").catch(() => []);
  const l = layer({ title: "사용자 사전", buttons: [{ label: "취소", cls: "grey" }, { label: "적용", cls: "violet", value: "ok" }], html: `
    <div class="tab02"><a data-t="load" class="on">불러오기</a><a data-t="create">등록하기</a></div>
    <div class="selc_area" data-p="load"><select id="dict_sel" aria-label="사전 선택">${groups.map((g) => `<option value="${esc(g.name)}">${esc(g.name)} (${g.used}/${g.count})</option>`).join("")
      || '<option value="">등록된 사전이 없습니다.</option>'}</select></div>
    <div class="selc_area" data-p="create" hidden><span class="faint">※ [데이터 제거]의 경우 사용자 사전에 등록되지 않습니다.</span>
      <input type="text" id="dict_name" placeholder="새 사전명을 입력해주세요" aria-label="새 사전명"></div>` });
  let tab = "load";
  $$(".tab02 a", l.body).forEach((a) => (a.onclick = () => {
    tab = a.dataset.t;
    $$(".tab02 a", l.body).forEach((x) => x.classList.toggle("on", x === a));
    $$("[data-p]", l.body).forEach((p) => (p.hidden = p.dataset.p !== tab));
  }));
  const ok = $(".pop_foot .violet", l.el);
  ok.onclick = async () => {
    try {
      if (tab === "load") {
        const name = $("#dict_sel", l.body).value;
        if (!name) return ui.alert("불러올 사전이 없습니다.");
        const rows = (await api(`/api/dict/${encodeURIComponent(name)}`)).filter((r) => r.use);
        addLog(rows.map((r) => ({ before: r.before, after: r.after || "", drop: false })));
      } else {
        const name = $("#dict_name", l.body).value.trim();
        const words = fresh.filter((c) => !c.drop).map((c) => [c.before, c.after]);
        if (!name) return ui.alert("새 사전명을 입력해주세요.");
        if (!words.length) return ui.alert("등록할 수정내역이 없습니다.");
        await api("/api/dict", { json: { name } });
        await api(`/api/dict/${encodeURIComponent(name)}/words`, { json: { words } });
        await ui.alert(`'${name}' 사전에 ${words.length}개 단어를 등록했습니다.`);
      }
      l.close();
    } catch (e) {
      ui.alert(e.message);
    }
  };
}
