// 사용자사전 (TEXTOM 마이페이지-사용자사전): 그룹, 변경할단어 → 수정단어, 사용여부, 엑셀 일괄적용
import { $, $$, api, esc, toast, withBusy, downloadUrl } from "./util.js";
import { pager } from "./datasets.js";

export async function render(main, params) {
  main.innerHTML = `<div class="dict-grid">
    <section class="card">
      <div class="card-head"><h3>사용자사전</h3><div class="tools"><input type="search" id="q" placeholder="단어검색" aria-label="단어 검색"></div></div>
      <div class="dict-tools">
        <div class="upload-row"><span class="label">일괄적용</span><input type="file" id="file" accept=".xlsx,.xls,.csv" aria-label="일괄적용 파일">
          <button class="btn violet sm" id="import">일괄적용</button><button class="btn sm" id="example">예시파일 다운로드</button>
          <span class="note">A열: 변경할단어 / B열: 수정단어</span></div>
        <div class="upload-row"><input id="before" placeholder="변경할단어"><span>→</span><input id="after" placeholder="수정단어 (비우면 제거)"><button class="btn cyan sm" id="add">변경</button></div>
      </div>
      <div class="list-tools">
        <select id="size" aria-label="쪽당 개수"><option>10</option><option selected>20</option><option>50</option><option>200</option><option>500</option></select>
        <select id="filter" aria-label="사용여부"><option value="all">전체</option><option value="on">사용단어</option><option value="off">미사용단어</option></select>
        <span class="spacer"></span>
        <button class="btn sm" data-use="1">사용</button><button class="btn sm" data-use="0">미사용</button>
        <button class="btn sm" id="export">다운</button><button class="btn sm" id="del">선택 삭제</button>
      </div>
      <div class="table-wrap"><table class="list-table" id="rows"></table></div><div class="pager" id="pager"></div>
      <p class="note">같은 변경할단어를 다시 등록하면 최근 등록한 수정단어로 바뀝니다. 띄어쓴 변경할단어(예: '디지털 웰빙')는 원문에서 한 단어(수정단어)로 묶입니다.<br>
        Tip. 새 단어를 등록할 때 위 단어검색으로 중복을 확인할 수 있습니다.</p>
    </section>
    <aside class="card">
      <div class="card-head"><h3>그룹선택</h3></div>
      <ul class="group-list" id="groups"></ul>
      <div class="in-row"><input id="new-name" placeholder="새 그룹 이름"><button class="btn violet sm" id="new">새그룹 만들기</button></div>
      <button class="btn sm block" id="drop">사전 삭제</button>
    </aside>
  </div>`;
  let groups = [], cur = params.g || null, rows = [], page = 1;
  const loadGroups = async () => {
    groups = await api("/api/dict");
    if (!groups.some((g) => g.name === cur)) cur = groups[0]?.name || null;
    $("#groups", main).innerHTML = groups.map((g) => `<li class="${g.name === cur ? "on" : ""}" data-g="${esc(g.name)}" tabindex="0">${esc(g.name)} <small>${g.used}/${g.count}</small></li>`).join("")
      || `<li class="empty">그룹이 없습니다. 아래에서 만드세요.</li>`;
    await loadRows();
  };
  const loadRows = async () => {
    rows = cur ? await api(`/api/dict/${encodeURIComponent(cur)}`) : [];
    draw();
  };
  const draw = () => {
    const q = $("#q", main).value.trim(), f = $("#filter", main).value, size = +$("#size", main).value;
    const list = rows.map((r, i) => ({ ...r, i })).reverse().filter((r) => (!q || r.before.includes(q) || r.after.includes(q)) && (f === "all" || (f === "on") === r.use));
    const pages = Math.max(1, Math.ceil(list.length / size));
    page = Math.min(page, pages);
    $("#rows", main).innerHTML = `<thead><tr><th class="ck"><input type="checkbox" id="all" aria-label="전체 선택"></th><th>번호</th><th>변경할단어</th><th>수정단어</th><th>등록일</th><th>사용여부</th></tr></thead>
      <tbody>${list.slice((page - 1) * size, page * size).map((r, k) => `<tr><td class="ck"><input type="checkbox" value="${esc(r.before)}" aria-label="${esc(r.before)} 선택"></td>
        <td class="num">${list.length - (page - 1) * size - k}</td><td class="name">${esc(r.before)}</td><td class="name">${r.after ? esc(r.after) : '<span class="note">(제거)</span>'}</td>
        <td>${esc(r.created.slice(0, 10))}</td><td><span class="state ${r.use ? "finish" : ""}">${r.use ? "사용" : "미사용"}</span></td></tr>`).join("")
        || `<tr><td colspan="6" class="empty">${cur ? "등록된 단어가 없습니다" : "그룹을 먼저 만드세요"}</td></tr>`}</tbody>`;
    $("#all", main).onchange = (e) => $$("#rows tbody input", main).forEach((b) => (b.checked = e.target.checked));
    pager($("#pager", main), page, pages, (p) => { page = p; draw(); }, list.length);
  };
  const picked = () => $$("#rows tbody input:checked", main).map((b) => b.value);
  const need = () => { if (!cur) { toast("그룹을 먼저 만드세요", true); return false; } return true; };
  const url = (p = "") => `/api/dict/${encodeURIComponent(cur)}${p}`;

  $("#groups", main).addEventListener("click", (e) => { const li = e.target.closest("li[data-g]"); if (li) { cur = li.dataset.g; page = 1; loadGroups(); } });
  ["q", "filter", "size"].forEach((id) => $(`#${id}`, main).addEventListener("input", () => { page = 1; draw(); }));
  $("#new", main).onclick = () => withBusy($("#new", main), async () => {
    const name = $("#new-name", main).value.trim();
    if (!name) return toast("그룹 이름을 입력하세요", true);
    await api("/api/dict", { json: { name } });
    cur = name; $("#new-name", main).value = "";
    await loadGroups();
  });
  $("#drop", main).onclick = () => need() && confirm(`'${cur}' 사전을 삭제합니다.`) && withBusy($("#drop", main), async () => { await api(url(), { method: "DELETE" }); cur = null; await loadGroups(); });
  $("#add", main).onclick = () => need() && withBusy($("#add", main), async () => {
    const before = $("#before", main).value.trim();
    if (!before) return toast("변경할단어를 입력하세요", true);
    await api(url("/words"), { json: { words: [[before, $("#after", main).value.trim()]] } });
    $("#before", main).value = $("#after", main).value = "";
    await loadGroups();
  });
  $$("[data-use]", main).forEach((b) => (b.onclick = () => {
    if (!need() || !picked().length) return toast("단어를 선택하세요", true);
    withBusy(b, async () => { await api(url("/use"), { json: { befores: picked(), use: b.dataset.use === "1" } }); await loadGroups(); });
  }));
  $("#del", main).onclick = () => {
    if (!need() || !picked().length) return toast("단어를 선택하세요", true);
    withBusy($("#del", main), async () => { await api(url("/remove"), { json: { befores: picked() } }); await loadGroups(); });
  };
  $("#export", main).onclick = () => need() && downloadUrl(url("/export"));
  $("#example", main).onclick = () => downloadUrl("/api/dict-example");
  $("#import", main).onclick = () => {
    const file = $("#file", main).files[0];
    if (!need()) return;
    if (!file) return toast("파일을 고르세요", true);
    withBusy($("#import", main), async () => {
      const fd = new FormData();
      fd.append("file", file);
      const r = await api(url("/import"), { method: "POST", body: fd });
      toast(`${r.added}개를 적용했습니다`);
      $("#file", main).value = "";
      await loadGroups();
    });
  };
  await loadGroups();
}
