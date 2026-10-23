// 정제리스트: 데이터별 정제 버전, 다운로드, 전처리 정보 → 데이터 분석하기
import { $, $$, api, esc, toast, withBusy, downloadUrl } from "./util.js";
import { go } from "./app.js";
import { dataPanel, collectInfo } from "./datasets.js";

const POS = { noun: "명사", verb: "동사", adjective: "형용사", foreign: "외국어", number: "숫자" };

export function optionsText(o = {}) {
  if (o.source) return { morph: o.source, pos: "-", dict: "-", dedup: "-", extra: "-" };
  const lines = (s) => (s || "").split("\n").map((x) => x.trim()).filter(Boolean).length;
  return {
    morph: "Kiwi (한국어)",
    pos: (o.pos || ["noun"]).map((p) => POS[p] || p).join(", ") + ` · ${o.min_len ?? 2}글자 이상`,
    dict: lines(o.user_words) ? `사용자 단어 ${lines(o.user_words)}개` : "-",
    dedup: o.dedup === false ? "-" : "적용(제목, 본문 완전일치)",
    extra: [lines(o.stopwords) && `불용어 ${lines(o.stopwords)}개`, lines(o.synonyms) && `유의어 ${lines(o.synonyms)}줄`].filter(Boolean).join(", ") || "-",
  };
}

export function render(main, params) {
  main.innerHTML = `<div class="split">
    <div class="split-main">
      <div class="card title-card"><h2 id="sel-name">오른쪽 목록에서 데이터를 선택하세요.</h2></div>
      <div class="card"><div class="card-head"><h3>키워드 정제 목록</h3>
        <span class="note">정제 버전마다 분석할 수 있습니다. 데이터 전처리를 다시 하면 새 버전이 생깁니다.</span>
        <div class="tools"><button class="btn violet" id="new-refine">+ 데이터 전처리</button></div></div>
        <div class="table-wrap"><table class="list-table" id="ver-table"><tbody><tr><td class="empty">데이터를 선택하세요</td></tr></tbody></table></div></div>
      <div class="card" id="pre-info" hidden></div>
    </div>
    <aside class="split-side card" id="side"></aside>
  </div>`;
  let ds = null, v = +params.v || null;
  const showInfo = (m) => {
    const ver = m.versions.find((x) => x.v === v) || m.versions.at(-1);
    const box = $("#pre-info", main);
    box.hidden = false;
    const t = optionsText(ver?.options);
    box.innerHTML = `<div class="card-head"><h3>전처리 정보 ${ver ? `<small>버전 ${ver.v}</small>` : ""}</h3></div>
      <h4 class="sub-title">수집정보</h4>${collectInfo(m)}
      ${ver ? `<div class="two-col"><div><h4 class="sub-title">형태소 분석</h4><table class="info-table"><tbody>
          <tr><th>분석기</th><td>${esc(t.morph)}</td></tr><tr><th>분석품사</th><td>${esc(t.pos)}</td></tr><tr><th>사용자 사전</th><td>${esc(t.dict)}</td></tr></tbody></table></div>
        <div><h4 class="sub-title">데이터 정제</h4><table class="info-table"><tbody>
          <tr><th>중복제거</th><td>${esc(t.dedup)}</td></tr><tr><th>불용어·유의어</th><td>${esc(t.extra)}</td></tr><tr><th>정제 건수</th><td>${ver.count.toLocaleString()}건</td></tr></tbody></table></div></div>` : ""}`;
  };
  const drawVersions = (m) => {
    $("#ver-table", main).innerHTML = `<thead><tr><th class="num">버전</th><th>다운로드</th><th>정제일시</th><th class="num">건수</th><th class="num">변경단어</th><th>사용자사전</th><th>선택</th><th>삭제</th></tr></thead>
      <tbody>${m.versions.slice().reverse().map((x) => `<tr class="${x.v === v ? "sel" : ""}" data-v="${x.v}">
        <td class="num">${x.v}</td><td><button class="btn sm gray" data-dl="${x.v}">다운로드</button></td>
        <td>${esc(x.created.replace("T", " "))}</td><td class="num">${x.count.toLocaleString()}</td><td class="num">${(x.changes || []).length}개</td>
        <td>${esc(optionsText(x.options).dict === "-" ? "미지정" : optionsText(x.options).dict)}</td>
        <td><button class="btn sm cyan" data-pick="${x.v}">분석</button></td>
        <td><button class="btn sm" data-del="${x.v}" aria-label="버전 ${x.v} 삭제">삭제</button></td></tr>`).join("")
        || `<tr><td colspan="8" class="empty">정제목록이 존재하지 않습니다. [데이터 전처리]에서 정제하세요.</td></tr>`}</tbody>`;
  };
  dataPanel($("#side", main), {
    selected: params.ds,
    button: { label: "데이터 분석하기", onClick: () => (ds && v ? go("analyze", { ds: ds.id, v }) : toast("정제 버전이 있는 데이터를 선택하세요", true)) },
    onSelect: async (m) => {
      ds = await api(`/api/datasets/${m.id}`);
      if (!ds.versions.some((x) => x.v === v)) v = ds.versions.at(-1)?.v || null;
      $("#sel-name", main).innerHTML = `<span class="ico-edit">✎</span> ${esc(ds.name)}`;
      drawVersions(ds);
      showInfo(ds);
      history.replaceState(null, "", `#/cleans?ds=${ds.id}${v ? `&v=${v}` : ""}`);
    },
  });
  $("#new-refine", main).onclick = () => go("refine", { ds: ds?.id });
  $("#ver-table", main).addEventListener("click", (e) => {
    const b = e.target.closest("button"), tr = e.target.closest("tr[data-v]");
    if (b?.dataset.dl) return downloadUrl(`/api/datasets/${ds.id}/versions/${b.dataset.dl}/refined`);
    if (b?.dataset.pick) return go("analyze", { ds: ds.id, v: b.dataset.pick });
    if (b?.dataset.del) {
      if (!confirm(`정제 버전 ${b.dataset.del}을 삭제합니다.`)) return;
      return withBusy(b, async () => {
        await api(`/api/datasets/${ds.id}/versions/${b.dataset.del}`, { method: "DELETE" });
        ds = await api(`/api/datasets/${ds.id}`);
        v = ds.versions.at(-1)?.v || null;
        drawVersions(ds); showInfo(ds);
      });
    }
    if (tr) {
      v = +tr.dataset.v;
      $$("#ver-table tbody tr", main).forEach((r) => r.classList.toggle("sel", r === tr));
      showInfo(ds);
    }
  });
}
