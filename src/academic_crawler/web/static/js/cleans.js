// 정제리스트: 데이터별 정제 버전 (바로편집 · 다운로드 · 정제 업로드), 전처리 정보 → 데이터 분석하기
import { $, $$, api, esc, toast, withBusy, downloadUrl } from "./util.js";
import { go } from "./app.js";
import { dataPanel, collectInfo } from "./datasets.js";
import { historyRows } from "./refine.js";

export function render(main, params) {
  main.innerHTML = `<div class="split">
    <div class="split-main">
      <div class="card title-card"><h2 id="sel-name">오른쪽 목록에서 데이터를 선택하세요.</h2></div>
      <div class="card"><div class="card-head"><h3>키워드 정제 목록</h3>
        <span class="note">정제 버전마다 분석할 수 있습니다. 데이터 전처리를 다시 하거나 바로편집·정제 업로드를 하면 새 버전이 생깁니다.</span>
        <div class="tools"><button class="btn light-violet" id="up-btn" title="[다운로드]로 받은 정제데이터 xlsx를 고쳐 올리면 선택한 버전으로 새 정제 버전을 만듭니다">⤒ 정제 업로드</button>
          <input type="file" id="up-file" accept=".xlsx,.xls" hidden><button class="btn violet" id="new-refine">+ 데이터 전처리</button></div></div>
        <div class="table-wrap"><table class="list-table" id="ver-table"><tbody><tr><td class="empty">데이터를 선택하세요</td></tr></tbody></table></div>
        <p class="note">※ 정제 업로드: 정제데이터에 매겨진 번호(A열)를 바꾸면 정확한 분석이 어렵습니다. 특수문자는 지워지며 단어 구분자로 쓰이지 않습니다.</p></div>
      <div class="card" id="pre-info" hidden></div>
    </div>
    <aside class="split-side card" id="side"></aside>
  </div>`;
  let ds = null, v = +params.v || null;
  const showInfo = () => {
    const ver = ds.versions.find((x) => x.v === v);
    const box = $("#pre-info", main);
    box.hidden = false;
    box.innerHTML = `<div class="card-head"><h3>전처리 정보 ${ver ? `<small>버전 ${ver.v}</small>` : ""}</h3></div>
      <h4 class="sub-title">수집정보</h4>${collectInfo(ds)}
      ${ver ? `<h4 class="sub-title">전처리</h4><table class="info-table"><tbody>
          ${historyRows(ver.options).map(([k, val]) => `<tr><th>${esc(k)}</th><td>${esc(val)}</td></tr>`).join("")}
          ${ver.from ? `<tr><th>원본 버전</th><td>${ver.from}</td></tr>` : ""}
          <tr><th>정제 건수</th><td>${ver.count.toLocaleString()}건</td></tr></tbody></table>
        ${(ver.changes || []).length ? `<h4 class="sub-title">변경단어 내역</h4><table class="list-table"><thead><tr><th>순번</th><th>변경 전</th><th>변경 후</th><th>적용 수</th></tr></thead>
          <tbody>${ver.changes.map((c, i) => `<tr><td>${i + 1}</td><td>${esc(c.before)}</td><td>${esc(c.after || "(제거)")}</td><td class="num">${c.count ?? "-"}</td></tr>`).join("")}</tbody></table>` : ""}` : ""}`;
  };
  const drawVersions = () => {
    $("#ver-table", main).innerHTML = `<thead><tr><th>바로편집</th><th class="num">버전</th><th>다운로드</th><th>정제일시</th><th class="num">건수</th><th class="num">변경단어</th><th>사용자사전</th><th>메모</th><th>분석</th><th>삭제</th></tr></thead>
      <tbody>${ds.versions.slice().reverse().map((x) => `<tr class="${x.v === v ? "sel" : ""}" data-v="${x.v}">
        <td><button class="btn sm blue" data-edit="${x.v}">편집</button></td><td class="num">${x.v}</td>
        <td><button class="btn sm gray" data-dl="${x.v}">다운로드</button></td>
        <td class="nowrap">${esc((x.updated || x.created).slice(2, 16).replace("T", " "))}</td><td class="num">${x.count.toLocaleString()}</td><td class="num">${(x.changes || []).length}개</td>
        <td>${esc(x.options?.dictionaries?.join(", ") || "미지정")}</td><td class="name memo">${esc(x.memo || "-")}</td>
        <td><button class="btn sm cyan" data-pick="${x.v}">분석</button></td>
        <td><button class="btn sm" data-del="${x.v}" aria-label="버전 ${x.v} 삭제">삭제</button></td></tr>`).join("")
        || `<tr><td colspan="10" class="empty">정제목록이 존재하지 않습니다. [데이터 전처리]에서 정제하세요.</td></tr>`}</tbody>`;
  };
  const reload = async () => {
    ds = await api(`/api/datasets/${ds.id}`);
    if (!ds.versions.some((x) => x.v === v)) v = ds.versions.at(-1)?.v || null;
    drawVersions(); showInfo();
    history.replaceState(null, "", `#/cleans?ds=${ds.id}${v ? `&v=${v}` : ""}`);
  };
  dataPanel($("#side", main), {
    selected: params.ds,
    button: { label: "데이터 분석하기", onClick: () => (ds && v ? go("analyze", { ds: ds.id, v }) : toast("정제 버전이 있는 데이터를 선택하세요", true)) },
    onSelect: async (m) => {
      ds = m;
      $("#sel-name", main).innerHTML = `<span class="ico-edit">✎</span> ${esc(m.name)}`;
      await reload();
    },
  });
  $("#new-refine", main).onclick = () => go("refine", { ds: ds?.id });
  $("#up-btn", main).onclick = () => (ds && v ? $("#up-file", main).click() : toast("정제 버전을 선택하세요", true));
  $("#up-file", main).onchange = (e) => {
    const file = e.target.files[0];
    if (!file) return;
    withBusy($("#up-btn", main), async () => {
      const fd = new FormData();
      fd.append("file", file);
      const meta = await api(`/api/datasets/${ds.id}/versions/${v}/upload`, { method: "POST", body: fd });
      toast(`정제 업로드로 버전 ${meta.v}을 만들었습니다`);
      v = meta.v;
      await reload();
    }).finally(() => (e.target.value = ""));
  };
  $("#ver-table", main).addEventListener("click", (e) => {
    const b = e.target.closest("button"), tr = e.target.closest("tr[data-v]");
    if (b?.dataset.edit) return go("edit", { ds: ds.id, v: b.dataset.edit });
    if (b?.dataset.dl) return downloadUrl(`/api/datasets/${ds.id}/versions/${b.dataset.dl}/refined`);
    if (b?.dataset.pick) return go("analyze", { ds: ds.id, v: b.dataset.pick });
    if (b?.dataset.del) {
      if (!confirm(`정제 버전 ${b.dataset.del}을 삭제합니다.`)) return;
      return withBusy(b, async () => { await api(`/api/datasets/${ds.id}/versions/${b.dataset.del}`, { method: "DELETE" }); await reload(); });
    }
    if (tr) {
      v = +tr.dataset.v;
      $$("#ver-table tbody tr", main).forEach((r) => r.classList.toggle("sel", r === tr));
      showInfo();
      history.replaceState(null, "", `#/cleans?ds=${ds.id}&v=${v}`);
    }
  });
}
