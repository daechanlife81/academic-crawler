// 키워드 정제 (TEXTOM 정제리스트 [바로편집]): 원문/정제 데이터, TF·N-gram 목록, 단어 변경/제거, 수정내역 → 신규버전 생성 / 기존버전 적용
import { $, $$, api, esc, fmt, toast, withBusy, openModal, dsName } from "./util.js";
import { go } from "./app.js";
import { pager } from "./datasets.js";

export async function render(main, params) {
  if (!params.ds || !params.v) return go("cleans");
  const meta = await api(`/api/datasets/${params.ds}`);
  const ver = meta.versions.find((x) => x.v === +params.v);
  if (!ver) return go("cleans", { ds: params.ds });
  const base = `/api/datasets/${params.ds}/versions/${params.v}`;
  let changes = [];
  main.innerHTML = `
    <div class="card title-card edit-title"><h2><span class="ico-edit">✎</span> ${esc(dsName(meta.name))} <small>정제 버전 ${ver.v} · ${ver.count.toLocaleString()}건</small></h2>
      <a class="btn" href="#/cleans?ds=${params.ds}&v=${params.v}">‹ 정제리스트</a></div>
    <div class="edit-grid">
      <section class="card docs-card">
        <h3>원문/정제 데이터</h3>
        <nav class="line-tabs" id="doc-tabs"><button data-t="raw">원문</button><button data-t="tok" class="on">정제</button></nav>
        <div class="search-row"><span class="note" id="doc-count">-</span><input type="search" id="doc-q" placeholder="검색할 단어" aria-label="문서 검색"></div>
        <div class="doc-list" id="doc-list"></div><div class="pager" id="doc-pager"></div>
      </section>
      <div class="edit-right">
        <section class="card">
          <h3>분석 결과</h3>
          <nav class="line-tabs" id="w-tabs"><button data-t="tf" class="on">TF</button><button data-t="ngram">N-gram</button></nav>
          <div class="search-row"><span class="note" id="w-count">-</span>
            <select id="ng-sel" hidden aria-label="N-gram 종류"><option value="auto">자동 추천 (PMI)</option><option value="2">Bigram</option><option value="3">Trigram</option><option value="4">Tetragram</option></select>
            <input type="search" id="w-q" placeholder="검색할 단어" aria-label="단어 검색"></div>
          <p class="note" id="ng-note" hidden>함께 붙어 나오는 연속어를 빈도 × PMI 점수로 추천합니다. 고르면 붙여 쓴 단어가 수정할 단어로 들어갑니다.</p>
          <div class="word-table-wrap short"><table class="word-table" id="w-table"></table></div>
        </section>
        <div class="edit-bottom">
          <section class="card change-box">
            <div class="box-head"><h3>단어 변경</h3><span class="note cyan">※ 정확한 일치, 대소문자 구분</span></div>
            <div><label class="chk"><input type="radio" name="mode" value="change" checked> 변경</label><label class="chk"><input type="radio" name="mode" value="remove"> 제거</label></div>
            <div class="in-row"><input id="before" placeholder="변경할 단어를 위에서 선택하거나 입력하세요. (쉼표로 여러 개)"><button class="btn violet sq" id="add-sel" title="위 표에서 체크한 단어 넣기">+</button></div>
            <div class="arrow">↓</div>
            <input id="after" placeholder="수정할 단어를 입력하세요.">
            <button class="btn cyan sq go" id="push" title="수정내역에 추가">»</button>
          </section>
          <section class="card log-box">
            <div class="box-head"><h3>수정내역</h3></div>
            <div class="tools spread"><button class="btn light-violet sm" id="dict-btn">📖 사용자 사전</button><button class="btn sm" id="del-sel">🗑 삭제</button></div>
            <div class="word-table-wrap short"><table class="word-table" id="log"></table></div>
          </section>
        </div>
      </div>
    </div>
    <div class="actions"><button class="btn gray-round" id="save-new">+ 신규버전 생성</button><button class="btn cyan round" id="save-apply">✓ 기존버전 적용</button></div>`;

  /* 원문/정제 */
  let docTab = "tok", docPage = 1;
  const loadDocs = async () => {
    const q = $("#doc-q", main).value.trim();
    const d = await api(`/api/datasets/${params.ds}/docs?page=${docPage}&size=30&q=${encodeURIComponent(q)}${docTab === "tok" ? `&v=${params.v}` : ""}`);
    $("#doc-count", main).textContent = `${q ? d.total.toLocaleString() + "건 검색 / " : ""}총 ${(q ? ver.count : d.total).toLocaleString()}건`;
    $("#doc-list", main).innerHTML = d.rows.map((r) => `<div class="doc"><b>${r.no}</b><p>${docTab === "tok" ? esc(r.tokens) : `<strong>${esc(r.title)}</strong> ${esc(r.content)}`}</p></div>`).join("") || `<p class="empty">없음</p>`;
    pager($("#doc-pager", main), docPage, Math.ceil(d.total / 30), (p) => { docPage = p; loadDocs(); });
  };
  $$("#doc-tabs button", main).forEach((b) => (b.onclick = () => { docTab = b.dataset.t; docPage = 1; $$("#doc-tabs button", main).forEach((x) => x.classList.toggle("on", x === b)); loadDocs(); }));
  $("#doc-q", main).addEventListener("keydown", (e) => { if (e.key === "Enter") { docPage = 1; loadDocs(); } });

  /* TF / N-gram */
  let wTab = "tf", wRows = [], wCols = [];
  const loadWords = async () => {
    const ng = $("#ng-sel", main).value;
    $("#ng-sel", main).hidden = $("#ng-note", main).hidden = wTab !== "ngram";
    let t;
    if (wTab === "tf") t = (await api(`${base}/tables?kinds=freq`)).freq;
    else if (ng === "auto") t = await api(`${base}/suggest?n=2&top=300`);
    else t = (await api(`${base}/tables?kinds=ngram&n=${ng}`)).ngram;
    wCols = t.columns; wRows = t.rows;
    drawWords();
  };
  const drawWords = () => {
    const q = $("#w-q", main).value.trim();
    const rows = (q ? wRows.filter((r) => String(r[0]).includes(q)) : wRows).slice(0, 2000);
    $("#w-count", main).textContent = `${q ? rows.length.toLocaleString() + "건 검색 / " : ""}총 ${wRows.length.toLocaleString()}건`;
    const head = { word: "단어", ngram: "단어", freq: "빈도", score: "점수", suggest: "추천어" };
    const show = wCols.filter((c) => c in head);
    $("#w-table", main).innerHTML = `<thead><tr><th class="ck">선택</th><th>번호</th>${show.map((c) => `<th>${head[c]}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r, i) => `<tr data-w="${esc(r[0])}" data-s="${esc(r[wCols.indexOf("suggest")] ?? "")}"><td class="ck"><input type="checkbox" aria-label="${esc(r[0])} 선택"></td><td class="num">${i + 1}</td>
        ${show.map((c) => { const v = r[wCols.indexOf(c)]; return `<td class="${c === "word" || c === "ngram" ? "w pick" : c === "suggest" ? "w" : "num"}">${typeof v === "number" ? fmt(v) : esc(v)}</td>`; }).join("")}</tr>`).join("")
        || `<tr><td colspan="6" class="empty">없음</td></tr>`}</tbody>`;
  };
  $$("#w-tabs button", main).forEach((b) => (b.onclick = () => { wTab = b.dataset.t; $$("#w-tabs button", main).forEach((x) => x.classList.toggle("on", x === b)); loadWords(); }));
  $("#ng-sel", main).onchange = loadWords;
  $("#w-q", main).addEventListener("input", drawWords);
  $("#w-table", main).addEventListener("click", (e) => {
    const td = e.target.closest("td.pick");
    if (!td) return;
    const tr = td.parentElement;
    $("#before", main).value = tr.dataset.w;
    if (tr.dataset.s || wTab === "ngram") $("#after", main).value = tr.dataset.s || tr.dataset.w.replace(/ /g, "");
  });

  /* 단어 변경 → 수정내역 */
  const sync = () => { $("#after", main).disabled = $("[name=mode]:checked", main).value === "remove"; };
  $$("[name=mode]", main).forEach((r) => (r.onchange = sync));
  $("#add-sel", main).onclick = () => {
    const sel = $$("#w-table tbody tr", main).filter((tr) => $("input", tr)?.checked).map((tr) => tr.dataset.w);
    if (!sel.length) return toast("위 표에서 단어를 체크하세요", true);
    $("#before", main).value = sel.join(", ");
  };
  const drawLog = () => {
    $("#log", main).innerHTML = `<thead><tr><th class="ck"><input type="checkbox" id="log-all" aria-label="전체 선택"></th><th>정제 전</th><th>정제 후</th></tr></thead>
      <tbody>${changes.map((c, i) => `<tr><td class="ck"><input type="checkbox" data-i="${i}" aria-label="${esc(c[0])} 선택"></td><td>${esc(c[0])}</td><td>${c[1] ? esc(c[1]) : '<span class="note">(제거)</span>'}</td></tr>`).join("")
        || `<tr><td colspan="3" class="empty">바꿀 단어를 추가하세요</td></tr>`}</tbody>`;
    $("#log-all", main).onchange = (e) => $$("#log tbody input", main).forEach((b) => (b.checked = e.target.checked));
  };
  const addPairs = (pairs) => {
    const map = new Map(changes);
    pairs.forEach(([b, a]) => b && b !== a && map.set(b, a));
    changes = [...map];
    drawLog();
  };
  $("#push", main).onclick = () => {
    const remove = $("[name=mode]:checked", main).value === "remove";
    const befores = $("#before", main).value.split(",").map((w) => w.trim()).filter(Boolean);
    const after = remove ? "" : $("#after", main).value.trim();
    if (!befores.length) return toast("변경할 단어를 입력하세요", true);
    if (!remove && !after) return toast("수정할 단어를 입력하세요 (지우려면 '제거')", true);
    addPairs(befores.map((b) => [b, after]));
    $("#before", main).value = $("#after", main).value = "";
  };
  $("#del-sel", main).onclick = () => {
    const drop = new Set($$("#log tbody input:checked", main).map((b) => +b.dataset.i));
    changes = changes.filter((_, i) => !drop.has(i));
    drawLog();
  };
  $("#dict-btn", main).onclick = () => dictModal(changes, addPairs);

  /* 저장 */
  const save = (mode, btn) => {
    if (!changes.length) return toast("수정내역이 비어 있습니다", true);
    if (mode === "apply" && !confirm(`정제 버전 ${ver.v}에 바로 적용합니다. 되돌릴 수 없습니다.\n(새 버전으로 남기려면 [신규버전 생성])`)) return;
    withBusy(btn, async () => {
      const r = await api(`${base}/edit`, { json: { changes, mode } });
      const n = r.changes.slice(-changes.length).reduce((s, c) => s + (c.count || 0), 0);
      toast(`${mode === "apply" ? `버전 ${r.v}에 적용` : `새 버전 ${r.v} 생성`} · ${n.toLocaleString()}곳을 바꿨습니다`);
      go("cleans", { ds: params.ds, v: r.v });
    });
  };
  $("#save-new", main).onclick = (e) => save("new", e.currentTarget);
  $("#save-apply", main).onclick = (e) => save("apply", e.currentTarget);

  sync(); drawLog(); loadDocs(); loadWords();
}

async function dictModal(changes, addPairs) {
  const groups = await api("/api/dict");
  const { body, close } = openModal("사용자 사전", `
    <div class="two-col">
      <div><h4 class="sub-title">불러오기</h4><p class="note">그룹의 사용 중인 단어를 수정내역에 넣습니다.</p>
        <select id="g-load">${groups.map((g) => `<option>${esc(g.name)}</option>`).join("") || "<option value=''>(그룹 없음)</option>"}</select>
        <button class="btn violet" id="do-load">불러오기</button></div>
      <div><h4 class="sub-title">등록하기</h4><p class="note">지금 수정내역 ${changes.length}개를 그룹에 저장합니다. 다음 전처리부터 [사용자 사전]으로 쓸 수 있습니다.</p>
        <input id="g-save" list="g-list" placeholder="그룹 이름 (없으면 새로 만듦)"><datalist id="g-list">${groups.map((g) => `<option>${esc(g.name)}</option>`).join("")}</datalist>
        <button class="btn cyan" id="do-save">등록하기</button></div>
    </div>`);
  $("#do-load", body).onclick = () => withBusy($("#do-load", body), async () => {
    const name = $("#g-load", body).value;
    if (!name) return toast("불러올 그룹이 없습니다", true);
    const rows = (await api(`/api/dict/${encodeURIComponent(name)}`)).filter((r) => r.use);
    addPairs(rows.map((r) => [r.before, r.after]));
    toast(`${rows.length}개를 불러왔습니다`);
    close();
  });
  $("#do-save", body).onclick = () => withBusy($("#do-save", body), async () => {
    const name = $("#g-save", body).value.trim();
    if (!name) return toast("그룹 이름을 입력하세요", true);
    if (!changes.length) return toast("수정내역이 비어 있습니다", true);
    const r = await api(`/api/dict/${encodeURIComponent(name)}/words`, { json: { words: changes } });
    toast(`'${name}'에 ${r.added}개를 등록했습니다`);
    close();
  });
}
