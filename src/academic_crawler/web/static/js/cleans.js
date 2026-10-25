// 정제리스트 (TEXTOM /refine/clean_list): 데이터명 수정 · 키워드 정제 목록(버전) · 전처리 정보, 오른쪽 정제 데이터 목록
import { $, $$, api, esc, toast, ui, layer, openWin, downloadUrl, downloadCsv, fmtSize } from "./util.js";
import { go } from "./app.js";
import { pager, channelKind } from "./datasets.js";
import { historyOf } from "./refine.js";
import { openConsole } from "./analyze.js";

const UNIT = { D: "일", W: "주", M: "월", Y: "년" };

// 정제 그룹 (TEXTOM 정제리스트 한 줄 = 전처리 한 번). 버전 번호는 그룹 안에서 1부터 센다.
export function groupsOf(m) {
  const by = new Map();
  for (const ver of m.versions) (by.get(ver.root) ?? by.set(ver.root, []).get(ver.root)).push(ver);
  return [...by.entries()].map(([root, versions]) => ({
    ds: m, root, versions, key: `${m.id}:${root}`, name: versions[0].name || m.name,
    created: versions[0].created, updated: versions.at(-1).updated || versions.at(-1).created,
  }));
}
const PAGE_SIZE = 10;
let timer = null;
export const leave = () => clearTimeout(timer);
const deleting = new Set();

async function deleteVersions(g, versions, whole, onBusy) {
  if (!g || deleting.has(g.key)) return {};
  const key = g.key, ds = g.ds.id, name = g.name, root = g.root;
  // 확인창을 연 뒤 목록이 새로고침되어도 확인한 대상만 지운다. 최초 버전은 마지막에 지운다.
  const ids = versions.map((x) => x.v).sort((a, b) => (a === root) - (b === root) || b - a);
  const scope = whole ? `모든 정제 버전 ${ids.length}개` : `선택한 정제 버전 ${ids.length}개`;
  let changed = false, complete = false;
  deleting.add(key); onBusy();
  try {
    if (!(await ui.confirm(`“${name}”의 ${scope}와 해당 분석 결과를 삭제하시겠습니까? 수집 원문은 유지됩니다. 삭제한 정제 버전과 분석 결과는 복구할 수 없습니다.`, whole ? "정제 데이터 전체 삭제" : "선택 버전 삭제"))) return {};
    for (const v of ids) {
      await api(`/api/datasets/${ds}/versions/${v}`, { method: "DELETE" });
      changed = true;
    }
    complete = true;
    toast(whole ? "정제 데이터를 전체 삭제했습니다. 수집 원문은 유지됩니다." : `정제 버전 ${ids.length}개를 삭제했습니다.`);
  } catch (err) {
    ui.alert(`삭제하지 못했습니다. ${err.message}${changed ? " 이미 삭제된 버전을 제외하고 목록을 갱신합니다." : ""}`);
  } finally {
    deleting.delete(key); onBusy();
  }
  return { changed, complete };
}

// 정제 데이터 목록 (정제리스트·데이터 분석 오른쪽 패널 공용): 키워드검색 · 총 N건 · 데이터명/정제일/버전/삭제 · 페이지
export function cleanSide(aside, { button, onSelect, onDeleted, onDeleteState = () => {} }) {
  aside.innerHTML = `<div class="pd20 aside_sec">
      <div class="search_input w100p"><input type="text" data-q placeholder="키워드검색" aria-label="키워드검색"><a data-go-q title="검색"><i class="fas fa-search fa-lg"></i></a></div>
      <h3 class="side_total">총 <b><em data-total>-</em> 건</b></h3>
      <table class="tbl01 side_list"><thead><tr><th>데이터명</th><th>정제일</th><th>버전</th><th></th></tr></thead><tbody data-body></tbody></table>
      <div class="pager"></div></div>
    <div class="btnarea_aside pd20"><button class="btn_violet_round" data-go>${button} <i class="fas fa-angle-double-right"></i></button></div>`;
  const st = { all: [], jobs: [], key: null, page: 1, q: "" };
  const running = () => st.jobs.filter((j) => j.state === "running");
  const groups = () => st.all.flatMap(groupsOf).filter((g) => !st.q || g.name.includes(st.q)).sort((a, b) => (b.created > a.created ? 1 : -1));
  const draw = () => {
    const ing = running().filter((j) => !st.q || j.title.includes(st.q));
    // 정제중 작업과 정제 그룹을 한 목록으로 묶어 페이지를 나눈다 (작업이 첫 페이지 자리를 차지해도 그룹이 빠지지 않게)
    const rows = [...ing.map((j) => `<tr class="ing"><td class="l"><a class="link_layer" title="${esc(j.title)}">${esc(j.title.replace(/^전처리_/, ""))}</a></td>
      <td>-</td><td><span class="badge-ing sm">정제중</span></td><td></td></tr>`), ...groups().map((g) =>
      `<tr data-key="${g.key}" class="${g.key === st.key ? "checked" : ""}"><td class="l"><a class="link_layer" title="${esc(g.name)}">${esc(g.name)}</a></td>
        <td>${esc(g.created.slice(2, 10))}</td><td>${g.versions.length}</td>
        <td><button class="btn_del_row" data-del="${g.key}" title="정제 데이터 전체 삭제" ${deleting.has(g.key) ? "disabled" : ""}><i class="fas fa-trash-alt"></i> 삭제</button></td></tr>`)];
    const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
    st.page = Math.min(st.page, pages);
    $("[data-total]", aside).textContent = rows.length;
    $("[data-body]", aside).innerHTML = rows.slice((st.page - 1) * PAGE_SIZE, st.page * PAGE_SIZE).join("")
      || `<tr><td colspan="4" class="no_list">등록된 데이터가 존재하지 않습니다.<br>[데이터 전처리] 메뉴에서 정제할 데이터를 등록해주세요.</td></tr>`;
    pager($(".pager", aside), st.page, pages, (n) => { st.page = n; draw(); });
  };
  $("[data-body]", aside).addEventListener("click", async (e) => {
    const del = e.target.closest("[data-del]");
    if (del) {
      const g = groups().find((x) => x.key === del.dataset.del);
      const result = await deleteVersions(g, g?.versions || [], true, () => { draw(); onDeleteState(); });
      if (result.complete) return onDeleted?.(g);
      if (result.changed) {
        await load();
        onSelect(st.all.flatMap(groupsOf).find((x) => x.key === st.key) || groups()[0] || null);
      }
      return;
    }
    const tr = e.target.closest("tr[data-key]");
    if (tr) { st.key = tr.dataset.key; draw(); onSelect(groups().find((g) => g.key === tr.dataset.key)); }
  });
  const search = () => { st.q = $("[data-q]", aside).value.trim(); st.page = 1; draw(); };
  $("[data-go-q]", aside).onclick = search;
  $("[data-q]", aside).addEventListener("keydown", (e) => e.key === "Enter" && search());
  const load = async () => { [st.all, st.jobs] = await Promise.all([api("/api/datasets"), api("/api/jobs?kind=refine")]); draw(); };
  return {
    load,
    groups, running,
    find: (ds, v) => st.all.filter((m) => m.id === ds).flatMap(groupsOf).find((g) => g.versions.some((x) => x.v === v)),
    mark(key) { st.key = key; draw(); },
    goButton: $("[data-go]", aside),
  };
}

// 전처리 정보 12항목 [이름, 값(HTML)] — 복사·다운로드에도 쓴다
function infoRows(m, ver) {
  const h = historyOf(ver?.options || {}), p = h.pos_analysis, c = h.preprocess;
  const spam = c.spam_filtering.apply === "True"
    ? `적용(${c.spam_filtering.column.join(", ")})<br>${c.spam_filtering.keyword_list.map((k, i) =>
      `${i ? `<b>${(k.connect_type || "and").toUpperCase()}</b> ` : ""}${esc(k.keyword)}(${k.filter_type === "include" ? "포함" : "제외"})`).join(" ")}` : "-";
  const imported = ver?.options?.source;
  return [
    ["키워드", esc(m.info?.merged?.map((x) => x.name).join(",") || m.info?.keywords?.join(",") || m.name)],
    ["수집 채널", esc(channelKind(m))],
    ["수집 기간", esc(m.info?.start ? `${m.info.start} ~ ${m.info.end}` : m.period ? `${m.period[0]} ~ ${m.period[1]}` : "-")],
    ["수집 단위", UNIT[m.info?.unit] || "단위없음"],
    ["수집 범위", m.origin === "academic" ? "제목, 국문 초록, 다국어 초록, URL" : m.origin === "local" ? (m.info?.full_text ? "제목, 본문(원문), URL" : "제목, 본문(검색 요약), URL") : "제목, 본문, URL"],
    ["수집 용량", fmtSize(m.size)],
    ["수집 일시", esc(m.created.slice(0, 10))],
    ["분석기", imported ? esc(imported) : p.apply === "True" ? esc(ver.analyzer || p.pos_tagger) : "-"],
    ["분석품사", p.apply === "True" ? esc(p.pos_select.join(",")) : "-"],
    ["사용자 사전", p.apply === "True" && p.user_dictionary.apply === "True" ? "사용" : "-"],
    ["중복제거", c.apply === "True" && c.duplicate.apply === "True" ? `적용(${c.duplicate.column.join(", ")})` : "-"],
    ["스팸 필터링", c.apply === "True" ? spam : "-"],
  ];
}
const plain = (html) => String(html).replace(/<br>/g, " ").replace(/<[^>]+>/g, "").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'");

export async function render(main, params) {
  main.innerHTML = `<div class="with-aside">
    <div class="contents clean_page">
      <div class="box analist_tit"><span class="inp_modify_set dataname">
        <button id="btn_name_edit" title="데이터명 수정"><i class="fas fa-edit"></i></button>
        <input id="item_data_name" type="text" value="데이터를 선택해주세요." disabled aria-label="데이터명">
        <button id="btn_name_ok" title="확인" hidden><i class="fas fa-check"></i></button></span></div>
      <div class="box mt24">
        <div class="box_top"><h2>키워드 정제 목록</h2><span class="right"><button class="btn viewmr" id="refresh_btn"><i class="fas fa-undo"></i> 새로고침</button></span></div>
        <div class="pd32">
          <div class="box_sub"><label><b id="selectedVers">0개</b> 선택 / 총 <em id="totalCount">-</em> 개</label>
            <div class="right_btns"><button class="btn purple" id="btn_upload"><i class="fas fa-upload"></i> 정제 업로드
              <span class="tooltip right"><i class="fas fa-question-circle"></i><span>※ 키워드 정제 목록에서 데이터를<br>다운로드 받아 직접 정제 후<br>엑셀 파일로 업로드 해주세요.<br>
                ※ 정제데이터에 매겨진 번호(A열)를<br>임의로 변경할 경우 정확한 분석이 어렵습니다.<br>꼭 일치하도록 데이터를 업로드 해주세요.</span></span></button>
              <button class="btn_delete" id="btn_remove_vers" disabled><i class="fas fa-trash-alt"></i> 선택 버전 삭제</button></div></div>
          <div class="refine_delete_guide" id="version_delete_guide"><p>최초 정제 버전(버전 1)은 개별 삭제할 수 없습니다. 최초 버전까지 지우려면 ‘정제 데이터 전체 삭제’를 이용하세요.<br>정제 버전과 해당 분석 결과가 삭제되며, 수집 원문은 유지됩니다.</p>
            <button class="btn_delete" id="btn_remove_group" disabled><i class="fas fa-trash-alt"></i> 정제 데이터 전체 삭제</button></div>
          <table class="tbl02 vers_table"><thead><tr><th class="w2p"><input type="checkbox" id="select_all_vers" aria-label="삭제 가능한 버전 전체 선택" aria-describedby="version_delete_guide"></th><th>바로편집</th><th>버전</th>
            <th>다운로드 <span class="tooltip"><i class="fas fa-question-circle"></i><span>전처리에서 ‘중복 제거’를 선택하면, 중복된 데이터는 한 개만 남기고 비웁니다.<br>
              이로 인해 원문/정제데이터 [다운로드] 시 일부 셀이 비어 있을 수 있으나,<br>이는 오류가 아닌 정상적인 중복 제거 결과입니다.</span></span></th>
            <th>정제일시</th><th>변경단어</th><th>사용자사전</th><th>메모</th></tr></thead>
            <tbody id="vers_list"><tr><td colspan="8">정제목록이 존재하지 않습니다.</td></tr></tbody></table>
        </div></div>
      <div class="box mt24">
        <div class="box_top"><h2>전처리 정보 <small id="info_ver"></small></h2><span class="right">
          <button class="btn viewmr" id="btn_copy"><i class="far fa-copy"></i> 복사</button><button class="btn viewmr" id="btn_down"><i class="fas fa-file-download"></i> 다운</button></span></div>
        <div class="pd32" id="info_box"><div class="info_empty">데이터를 선택해주세요.</div></div></div>
    </div>
    <aside class="aside" id="side"></aside></div>`;

  let cur = null, curV = null;  // cur = 정제 그룹
  const picked = new Set();
  const side = cleanSide($("#side", main), {
    button: "데이터 분석하기",
    onSelect: (g) => select(g),
    onDeleted: (g) => {
      const current = cur?.key === g.key;
      if (current) cur = null;
      return refresh(current);
    },
    onDeleteState: () => syncSelection(),
  });
  const { groups, running, find } = side;
  const no = (g, v) => g.versions.findIndex((x) => x.v === v) + 1;  // 그룹 안 버전 번호
  const syncSelection = () => {
    const count = cur?.versions.filter((x) => x.v !== cur.root).length || 0, busy = deleting.has(cur?.key);
    const all = $("#select_all_vers", main), remove = $("#btn_remove_vers", main);
    $("#selectedVers", main).textContent = `${picked.size}개`;
    all.disabled = busy || !count;
    all.checked = count > 0 && picked.size === count;
    all.indeterminate = picked.size > 0 && picked.size < count;
    remove.disabled = busy || !picked.size;
    remove.title = !count ? "최초 버전까지 지우려면 정제 데이터 전체 삭제를 이용하세요." : !picked.size ? "삭제할 버전을 체크해주세요." : "선택한 정제 버전과 해당 분석 결과 삭제";
    $("#btn_remove_group", main).disabled = !cur || busy;
    $$("input[name=item_chk_ver]", main).forEach((b) => { b.disabled = busy || +b.value === cur?.root; });
  };

  const drawVersions = () => {
    const body = $("#vers_list", main);
    if (!cur) { body.innerHTML = `<tr><td colspan="8">정제목록이 존재하지 않습니다.</td></tr>`; $("#totalCount", main).textContent = "-"; syncSelection(); return; }
    body.innerHTML = cur.versions.slice().reverse().map((x) => `<tr data-v="${x.v}" class="${x.v === curV ? "on" : ""}">
      <td title="${x.v === cur.root ? "최초 정제 버전은 개별 삭제할 수 없습니다. 정제 데이터 전체 삭제를 이용하세요." : "삭제할 버전 선택"}"><input type="checkbox" name="item_chk_ver" value="${x.v}" ${x.v === cur.root ? "disabled" : ""} ${picked.has(x.v) ? "checked" : ""} aria-label="${x.v === cur.root ? "버전 1: 최초 정제 버전은 개별 삭제할 수 없습니다." : `버전 ${no(cur, x.v)} 선택`}" aria-describedby="version_delete_guide"></td>
      <td><button class="btn pblue sm" data-edit="${x.v}">편집</button></td><td>${no(cur, x.v)}</td>
      <td><button class="btn grey sm" data-dl="${x.v}">다운로드</button></td>
      <td>${esc((x.updated || x.created).replace("T", " "))}</td>
      <td><a class="link_layer" data-words="${x.v}">${(x.changes || []).length}개</a></td>
      <td><a class="link_layer" data-dict="${x.v}">${esc(x.options?.dictionary || (x.options?.dictionaries || []).join(", ") || "미지정")}</a></td>
      <td><span class="inp_modify_set memo"><input type="text" value="${esc(x.memo || "")}" placeholder="-" disabled aria-label="메모">
        <button data-memo="${x.v}" title="메모 수정"><i class="fas fa-edit"></i></button><button data-memook="${x.v}" title="확인" hidden><i class="fas fa-check"></i></button></span></td></tr>`).join("");
    $("#totalCount", main).textContent = cur.versions.length;
    syncSelection();
  };

  const drawInfo = () => {
    const ver = cur?.versions.find((x) => x.v === curV);
    $("#info_ver", main).textContent = ver ? `버전 ${no(cur, ver.v)}` : "";
    if (!cur) { $("#info_box", main).innerHTML = `<div class="info_empty">데이터를 선택해주세요.</div>`; return; }
    const r = infoRows(cur.ds, ver), row = (i) => `<th>${r[i][0]}</th><td>${r[i][1]}</td>`;
    $("#info_box", main).innerHTML = `<h3 class="info_h">수집정보</h3>
      <table class="tbl04"><tr>${row(0).replace("<td>", '<td colspan="3">')}</tr><tr>${row(1)}${row(2)}</tr><tr>${row(3)}${row(4)}</tr><tr>${row(5)}${row(6)}</tr></table>
      <div class="wrap02"><div><h3 class="info_h">형태소 분석</h3><table class="tbl04"><tr>${row(7)}</tr><tr>${row(8)}</tr><tr>${row(9)}</tr></table></div>
        <div><h3 class="info_h">데이터 정제</h3><table class="tbl04"><tr>${row(10)}</tr><tr>${row(11)}</tr></table></div></div>`;
  };

  const select = (g, v) => {
    const same = !!g && g.key === cur?.key;
    cur = g;
    curV = g && g.versions.some((x) => x.v === v) ? v : g?.versions.at(-1).v ?? null;
    // 체크한 버전은 같은 그룹을 다시 그릴 때(자동 새로고침)는 남기고 사라진 버전만 뺀다
    for (const x of picked) if (!same || !g.versions.some((y) => y.v === x)) picked.delete(x);
    $("#item_data_name", main).value = g ? g.name : "데이터를 선택해주세요.";
    side.mark(g?.key ?? null); drawVersions(); drawInfo();
    if (g) history.replaceState(null, "", `#/cleans?ds=${g.ds.id}&v=${curV}`);
  };
  const editing = () => !$("#item_data_name", main).disabled || $$("#vers_list input[type=text]", main).some((i) => !i.disabled);
  const refresh = async (force = false) => {
    await side.load();
    if (force === true) {
      $("#item_data_name", main).disabled = true;
      $("#btn_name_edit", main).hidden = false;
      $("#btn_name_ok", main).hidden = true;
    }
    if (force === true || !editing()) select((cur && find(cur.ds.id, curV)) || groups()[0] || null, curV);  // 삭제 후에는 목록을 갱신하고, 평소에는 편집 중인 입력을 보존한다
    clearTimeout(timer);
    timer = setTimeout(refresh, running().length ? 5000 : 30000);  // TEXTOM 은 30초마다 새로고침
  };
  $("#refresh_btn", main).onclick = refresh;

  // 데이터명 수정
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
    await api(`/api/datasets/${cur.ds.id}/versions/${cur.root}`, { method: "PATCH", json: { name } });  // 정제 그룹 이름
    nameInput.disabled = true;
    $("#btn_name_edit", main).hidden = false;
    $("#btn_name_ok", main).hidden = true;
    refresh();
  };
  $("#btn_name_ok", main).onclick = saveName;
  nameInput.addEventListener("keyup", (e) => e.key === "Enter" && saveName());

  // 버전 표
  $("#vers_list", main).addEventListener("click", async (e) => {
    const t = e.target.closest("button, a, input");
    if (t?.dataset.edit) return openWin("edit", { ds: cur.ds.id, v: t.dataset.edit }, "edit", 1400, 900);
    if (t?.dataset.dl) return downloadUrl(`/api/datasets/${cur.ds.id}/versions/${t.dataset.dl}/refined`);
    if (t?.dataset.words) {
      const ver = cur.versions.find((x) => x.v === +t.dataset.words);
      return layer({ title: "변경단어 내역", white: true, buttons: [{ label: "닫기", cls: "grey" }], html: `<div class="pop_scroll"><table class="tbl02">
        <thead><tr><th>순번</th><th>변경 전</th><th>변경 후</th></tr></thead><tbody>${(ver.changes || []).map((c, i) =>
          `<tr><td>${i + 1}</td><td>${esc(c.before)}</td><td>${esc(c.after || "(제거)")}</td></tr>`).join("") || `<tr><td colspan="3">변경단어가 없습니다.</td></tr>`}</tbody></table></div>` });
    }
    if (t?.dataset.dict) {
      const d = await api(`/api/datasets/${cur.ds.id}/versions/${t.dataset.dict}/dict`);
      return layer({ title: "사용자 사전", white: true, buttons: [{ label: "닫기", cls: "grey" }], html: `<table class="tbl02"><thead><tr><th>그룹명</th><th>단어개수</th></tr></thead>
        <tbody><tr><td>${esc(d.name || "미지정")}</td><td>${(d.words || []).length}</td></tr></tbody></table>
        <div class="pop_scroll mt20"><table class="tbl02"><thead><tr><th>순번</th><th>변경 전</th><th>변경 후</th><th>사용여부</th></tr></thead>
        <tbody>${(d.words || []).map(([b, a], i) => `<tr><td>${i + 1}</td><td>${esc(b)}</td><td>${esc(a || "(제거)")}</td><td>사용</td></tr>`).join("")
          || `<tr><td colspan="4">정제 때 사용자 사전을 쓰지 않았습니다.</td></tr>`}</tbody></table></div>` });
    }
    if (t?.dataset.memo) {
      const row = t.closest("tr"), input = $("input[type=text]", row);
      input.disabled = false;
      input.focus();
      t.hidden = true;
      $("[data-memook]", row).hidden = false;
      input.onkeyup = (ev) => ev.key === "Enter" && $("[data-memook]", row).click();
      return;
    }
    if (t?.dataset.memook) {
      const row = t.closest("tr"), input = $("input[type=text]", row);
      await api(`/api/datasets/${cur.ds.id}/versions/${t.dataset.memook}`, { method: "PATCH", json: { memo: input.value } });
      input.disabled = true; t.hidden = true; $("[data-memo]", row).hidden = false;  // 편집을 끝내야 새로고침이 표를 다시 그린다
      return refresh();
    }
    if (t?.name === "item_chk_ver") {
      if (t.checked) picked.add(+t.value); else picked.delete(+t.value);
      syncSelection();
      return;
    }
    const tr = e.target.closest("tr[data-v]");
    if (tr && !t) { curV = +tr.dataset.v; drawVersions(); drawInfo(); history.replaceState(null, "", `#/cleans?ds=${cur.ds.id}&v=${curV}`); }
  });
  $("#select_all_vers", main).onchange = (e) => {
    $$("input[name=item_chk_ver]:not(:disabled)", main).forEach((b) => { b.checked = e.target.checked; if (b.checked) picked.add(+b.value); else picked.delete(+b.value); });
    syncSelection();
  };
  const remove = async (whole) => {
    if (!cur) return;
    const g = cur, versions = g.versions.filter((x) => whole || (x.v !== g.root && picked.has(x.v)));
    if (!versions.length) return;
    const result = await deleteVersions(g, versions, whole, () => { syncSelection(); side.mark(cur?.key ?? null); });
    if (result.changed) {
      const current = cur?.key === g.key;
      if (whole && result.complete && current) cur = null;
      await refresh(current);
    }
  };
  $("#btn_remove_vers", main).onclick = () => remove(false);
  $("#btn_remove_group", main).onclick = () => remove(true);

  // 정제 업로드 (선택한 버전으로 새 버전)
  $("#btn_upload", main).onclick = (e) => {
    if (e.target.closest(".tooltip")) return;
    if (!cur || !curV) return ui.alert("데이터를 선택해주세요.");
    const l = layer({ title: "정제 업로드 버전 추가", white: true, buttons: [{ label: "취소", cls: "grey" }, { label: "확인", cls: "mint", value: "ok" }], html: `
      <ul class="pop_info"><li><strong>데이터명</strong> <b>${esc(cur.name)} (버전 ${no(cur, curV)})</b></li>
        <li><strong>업로드</strong> <span class="file_input_route"><input type="text" readonly aria-label="파일 경로"><label title="파일 선택"><i class="fas fa-folder-open"></i><input type="file" accept=".xlsx,.xls"></label></span></li></ul>
      <div class="guide mt16"><p>* 허용 확장자 : xlsx, xls</p><p>* 선택된 버전으로 새로운 정제 버전을 생성합니다.</p><p>* 업로드 데이터 적용시 특수문자는 제거되며, 단어의 구분자로 활용되지 않습니다.</p></div>` });
    const file = $("input[type=file]", l.body);
    file.onchange = () => ($("input[type=text]", l.body).value = file.files[0]?.name || "");
    const ok = $(".pop_foot .mint", l.el);
    ok.onclick = async () => {
      if (!file.files[0]) return ui.alert("업로드할 파일을 선택해주세요.");
      ok.disabled = true;
      ok.textContent = "정제 업로드 중…";
      try {
        const fd = new FormData();
        fd.append("file", file.files[0]);
        const meta = await api(`/api/datasets/${cur.ds.id}/versions/${curV}/upload`, { method: "POST", body: fd });
        l.close();
        toast("정제 업로드로 새 버전을 만들었습니다");
        curV = meta.v;
        refresh();
      } catch (err) {
        ok.disabled = false;
        ok.textContent = "확인";
        ui.alert(err.message);
      }
    };
  };

  // 전처리 정보 복사 · 다운
  $("#btn_copy", main).onclick = async () => {
    if (!cur) return ui.alert("데이터를 선택해주세요.");
    const text = infoRows(cur.ds, cur.versions.find((x) => x.v === curV)).map(([k, v]) => `${k}\t${plain(v)}`).join("\n");
    try { await navigator.clipboard.writeText(text); toast("전처리 정보를 복사했습니다."); } catch { ui.alert("클립보드에 복사할 수 없습니다."); }
  };
  $("#btn_down", main).onclick = () => {
    if (!cur) return ui.alert("데이터를 선택해주세요.");
    downloadCsv("정제리스트 전처리 정보.csv", ["항목", "값"], infoRows(cur.ds, cur.versions.find((x) => x.v === curV)).map(([k, v]) => [k, plain(v)]));
  };

  side.goButton.onclick = () => {
    if (!cur) return ui.alert("데이터를 선택해주세요.");
    if (!curV) return ui.alert("정제중입니다. 완료된 후 다시 시도해 주세요.");
    openConsole(cur.ds.id, curV);
  };

  await side.load();
  const want = params.ds && (find(params.ds, +params.v) || groups().filter((g) => g.ds.id === params.ds).at(0));
  select(want || groups()[0] || null, +params.v || null);
  clearTimeout(timer);
  timer = setTimeout(refresh, running().length ? 5000 : 30000);
}
