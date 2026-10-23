// 사용자사전 (TEXTOM 마이페이지-사용자사전): 단어검색 · 일괄적용 · 변경할단어 → 수정단어 · 사용/미사용/이동 · 그룹선택
import { $, $$, api, esc, ui, downloadUrl } from "./util.js";
import { pager } from "./datasets.js";

export async function render(main, params) {
  main.innerHTML = `<div class="with-aside">
    <div class="contents dict_page">
      <div class="tab_fd"><a class="on">사용자사전</a></div>
      <div class="box dict_box">
        <div class="dict_top">
          <div class="dict_search"><div class="search_input"><input type="text" id="q" placeholder="단어검색" aria-label="단어검색"><a id="go" title="검색"><i class="fas fa-search fa-lg"></i></a></div>
            <span class="result">검색결과 <b id="hit">-</b> / <em id="all">-</em></span></div>
          <div class="dict_upload"><div class="file_input_route"><input type="text" readonly aria-label="파일 경로"><label title="파일 선택"><i class="fas fa-folder-open"></i><input type="file" id="file" accept=".xlsx,.xls,.csv"></label>
              <button class="btn violet" id="import"><i class="fas fa-file-excel"></i> 일괄적용</button></div>
            <a class="example_dl" id="example"><i class="fas fa-download"></i> 예시파일 다운로드</a>
            <span class="guide"><b>A열 :</b> 변경할단어 / <b>B열 :</b> 수정단어</span></div>
        </div>
        <div class="dict_band"><input type="text" id="before" placeholder="변경할단어" aria-label="변경할단어"><i class="fas fa-long-arrow-alt-right"></i>
          <input type="text" id="after" placeholder="수정단어" aria-label="수정단어"><button class="btn violet" id="add">변경</button></div>
        <div class="dict_tools"><i class="fas fa-bars"></i>
          <select id="size" aria-label="쪽당 개수"><option value="10">10개</option><option value="20">20개</option><option value="50">50개</option><option value="100">100개</option></select>
          <select id="filter" aria-label="사용여부"><option value="all">전체</option><option value="on">사용단어</option><option value="off">미사용단어</option></select>
          <button class="btn light_grey" data-use="1" disabled>사용</button><button class="btn light_grey" data-use="0" disabled>미사용</button>
          <select id="move" disabled aria-label="이동"><option value="">이동</option></select>
          <span class="spacer"></span>
          <button class="btn grey" id="export"><i class="fas fa-file-excel"></i> 다운</button><button class="btn_delete" id="del"><i class="fas fa-trash-alt"></i> 선택 삭제</button></div>
        <table class="tbl01 dict_table"><thead><tr><th><input type="checkbox" id="chk_all" aria-label="전체 선택"></th><th>번호</th><th>변경할단어</th><th>수정단어</th><th>등록일</th><th>사용여부</th></tr></thead>
          <tbody id="rows"></tbody></table>
        <p class="guide">사용하는 단어에 동일한 변경할단어, 다른 수정단어의 리스트가 여러 개일 경우 최근 등록한 수정단어로 적용됩니다.</p>
        <p class="tip">Tip. 새로운 단어를 등록할 때, 상단의 단어검색을 통해 중복단어를 확인할 수 있습니다. 띄어쓴 변경할단어(예: '디지털 웰빙')는 원문에서 수정단어 한 단어로 묶입니다.</p>
        <div class="pager" id="pager"></div>
      </div>
    </div>
    <aside class="aside">
      <div class="box_top"><h2>그룹선택</h2></div>
      <section class="pd20"><table class="tbl01 group_table"><thead><tr><th><input type="checkbox" id="g_all" aria-label="전체 선택"></th><th>그룹명</th><th>수정</th></tr></thead>
        <tbody id="groups"></tbody></table>
        <div class="group_btns"><button class="btn light_grey" id="new"><i class="fas fa-plus"></i> 새그룹 만들기</button>
          <button class="btn light_grey" id="drop"><i class="fas fa-trash-alt"></i> 사전 삭제</button></div></section>
    </aside></div>`;
  let groups = [], cur = params.g || null, rows = [], page = 1, q = "";
  const url = (p = "") => `/api/dict/${encodeURIComponent(cur)}${p}`;
  const loadGroups = async () => {
    groups = await api("/api/dict");
    if (!groups.some((g) => g.name === cur)) cur = groups[0]?.name || null;
    $("#groups", main).innerHTML = groups.map((g) => `<tr data-g="${esc(g.name)}" class="${g.name === cur ? "checked" : ""}">
      <td><input type="checkbox" value="${esc(g.name)}" aria-label="${esc(g.name)} 선택"></td>
      <td class="l"><span class="inp_modify_set"><input type="text" value="${esc(g.name)}" disabled aria-label="그룹명"><button data-ok hidden title="확인"><i class="fas fa-check"></i></button></span></td>
      <td><button class="btn_icon" data-rename title="수정"><i class="fas fa-edit"></i></button></td></tr>`).join("")
      || `<tr><td colspan="3" class="no_list">사용자 사전이 없습니다.</td></tr>`;
    $("#move", main).innerHTML = `<option value="">이동</option>${groups.filter((g) => g.name !== cur).map((g) => `<option value="${esc(g.name)}">${esc(g.name)}</option>`).join("")}`;
    rows = cur ? await api(url()) : [];
    draw();
  };
  const draw = () => {
    const f = $("#filter", main).value, size = +$("#size", main).value;
    const list = rows.slice().reverse().filter((r) => (!q || r.before.includes(q) || r.after.includes(q)) && (f === "all" || (f === "on") === r.use));
    const pages = Math.max(1, Math.ceil(list.length / size));
    page = Math.min(page, pages);
    $("#hit", main).textContent = list.length;
    $("#all", main).textContent = rows.length;
    $("#rows", main).innerHTML = list.slice((page - 1) * size, page * size).map((r, k) => `<tr><td><input type="checkbox" value="${esc(r.before)}" aria-label="${esc(r.before)} 선택"></td>
      <td>${list.length - (page - 1) * size - k}</td><td>${esc(r.before)}</td><td>${esc(r.after)}</td><td>${esc(r.created.replace("T", " "))}</td>
      <td><label class="switch" title="${r.use ? "사용" : "미사용"}"><input type="checkbox" data-toggle="${esc(r.before)}" ${r.use ? "checked" : ""}><span></span></label></td></tr>`).join("")
      || `<tr><td colspan="6" class="no_list">${cur ? "등록된 단어가 없습니다." : "사용자사전을 생성한 후 진행해주세요."}</td></tr>`;
    $("#chk_all", main).checked = false;
    syncTools();
    pager($("#pager", main), page, pages, (p) => { page = p; draw(); });
  };
  const picked = () => $$("#rows input[type=checkbox]:not([data-toggle]):checked", main).map((b) => b.value);
  const syncTools = () => { const none = !picked().length; $$("[data-use], #move", main).forEach((el) => (el.disabled = none)); };
  const need = () => (cur ? true : (ui.alert("사용자사전을 생성한 후 진행해주세요."), false));

  // 그룹: 선택 · 이름 수정 · 새로 만들기 · 삭제
  $("#groups", main).addEventListener("click", async (e) => {
    const tr = e.target.closest("tr[data-g]");
    if (!tr || e.target.matches("input[type=checkbox]")) return;
    const input = $("input[type=text]", tr);
    if (e.target.closest("[data-rename]")) { input.disabled = false; input.focus(); $("[data-ok]", tr).hidden = false; return; }
    if (e.target.closest("[data-ok]")) {
      const name = input.value.trim();
      if (!name) return ui.alert("사용자사전 이름을 입력해주세요");
      try { await api(`/api/dict/${encodeURIComponent(tr.dataset.g)}/rename`, { json: { name } }); } catch (err) { return ui.alert(err.message); }
      cur = name;
      await ui.alert("사용자사전 이름이 수정되었습니다.");
      return loadGroups();
    }
    if (input.disabled) { cur = tr.dataset.g; page = 1; loadGroups(); }
  });
  $("#g_all", main).onchange = (e) => $$("#groups input[type=checkbox]", main).forEach((b) => (b.checked = e.target.checked));
  $("#new", main).onclick = async () => {
    const name = (await ui.prompt("새 사용자사전 이름을 입력해주세요.", "", "새그룹 만들기"))?.trim();
    if (name === undefined || name === null) return;
    if (!name) return ui.alert("사용자 사전 이름을 입력해주세요.");
    try { await api("/api/dict", { json: { name } }); } catch (err) { return ui.alert(err.message); }
    cur = name;
    await ui.alert("새 사용자사전이 생성되었습니다.");
    loadGroups();
  };
  $("#drop", main).onclick = async () => {
    const names = $$("#groups input[type=checkbox]:checked", main).map((b) => b.value);
    if (!names.length) return ui.alert("삭제할 사용자사전을 선택해주세요.");
    if (!(await ui.confirm(`선택한 ${names.length}개의 사용자 사전을 삭제하시겠습니까?`))) return ui.alert("사용자 사전 삭제를 취소하였습니다.");
    for (const n of names) await api(`/api/dict/${encodeURIComponent(n)}`, { method: "DELETE" });
    await ui.alert("사용자사전이 삭제되었습니다.");
    loadGroups();
  };

  // 단어: 검색 · 등록 · 사용여부 · 이동 · 삭제 · 일괄적용 · 다운
  const search = () => { q = $("#q", main).value.trim(); page = 1; draw(); };
  $("#go", main).onclick = search;
  $("#q", main).addEventListener("keydown", (e) => e.key === "Enter" && search());
  ["size", "filter"].forEach((id) => ($(`#${id}`, main).onchange = () => { page = 1; draw(); }));
  $("#rows", main).addEventListener("change", async (e) => {
    const t = e.target.dataset.toggle;
    if (t !== undefined) { await api(url("/use"), { json: { befores: [t], use: e.target.checked } }); const r = rows.find((x) => x.before === t); if (r) r.use = e.target.checked; return; }
    syncTools();
  });
  $("#chk_all", main).onchange = (e) => { $$("#rows input[type=checkbox]:not([data-toggle])", main).forEach((b) => (b.checked = e.target.checked)); syncTools(); };
  $("#add", main).onclick = async () => {
    if (!need()) return;
    const before = $("#before", main).value, after = $("#after", main).value.trim();
    if (!before.trim()) return ui.alert("변경단어에 공백은 적용할 수 없습니다.");
    if (after.includes("\\")) return ui.alert("수정단어에 역슬래시('\\')를 입력할 수 없습니다.");
    await api(url("/words"), { json: { words: [[before.trim(), after]] } });
    $("#before", main).value = $("#after", main).value = "";
    await ui.alert(`(변경할단어:${before.trim()} -> 수정단어:${after}) 가 사전에 적용되었습니다.`);
    loadGroups();
  };
  $$("[data-use]", main).forEach((b) => (b.onclick = async () => {
    if (!picked().length) return ui.alert("선택된 단어가 없습니다.");
    await api(url("/use"), { json: { befores: picked(), use: b.dataset.use === "1" } });
    loadGroups();
  }));
  $("#move", main).onchange = async (e) => {
    const to = e.target.value;
    if (!to) return;
    if (!picked().length) { e.target.value = ""; return ui.alert("선택된 단어가 없습니다."); }
    await api(url("/move"), { json: { befores: picked(), to } });
    await ui.alert("사전단어가 이동되었습니다.");
    loadGroups();
  };
  $("#del", main).onclick = async () => {
    if (!need()) return;
    if (!picked().length) return ui.alert("선택된 단어가 없습니다.");
    await api(url("/remove"), { json: { befores: picked() } });
    await ui.alert("삭제되었습니다.");
    loadGroups();
  };
  $("#export", main).onclick = () => need() && downloadUrl(url("/export"));
  $("#example", main).onclick = () => downloadUrl("/api/dict-example");
  $("#file", main).onchange = (e) => ($(".dict_upload input[type=text]", main).value = e.target.files[0]?.name || "");
  $("#import", main).onclick = async () => {
    if (!need()) return;
    const file = $("#file", main).files[0];
    if (!file) return ui.alert("일괄적용할 파일을 선택해주세요.");
    try {
      const fd = new FormData();
      fd.append("file", file);
      await api(url("/import"), { method: "POST", body: fd });
      await ui.alert("엑셀이 일괄 등록되었습니다.");
    } catch {
      ui.alert("업로드에 실패하였습니다. 파일의 형식 또는 데이터 형태를 확인해주세요.");
    }
    $("#file", main).value = "";
    $(".dict_upload input[type=text]", main).value = "";
    loadGroups();
  };
  await loadGroups();
}
