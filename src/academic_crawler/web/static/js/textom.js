// TEXTOM 계정: TEXTOM 서버의 수집 등록·수집리스트·정제리스트. 정제 데이터는 [로컬로 가져오기]로 분석 콘솔에서 쓴다.
import { $, $$, api, esc, toast, withBusy, downloadUrl, ui } from "./util.js";
import { go } from "./app.js";

const list = { collect: { page: 1 }, clean: { page: 1 } };
let main;

export async function render(el) {
  main = el;
  const iso = (d) => d.toISOString().slice(0, 10);
  const today = new Date();
  main.innerHTML = `
  <div class="card notice"><b>TEXTOM 서버</b>에 요청하는 화면입니다. 로그인은 Chrome(DevTools 포트)에서 직접 합니다.
    수집 등록·전처리는 <b>계정 용량</b>을 씁니다. 정제 데이터는 [로컬로 가져오기]로 받아 이 프로그램의 분석 콘솔에서 무료로 분석할 수 있습니다.</div>
  <details class="card" id="collect-card">
    <summary><h3>수집 등록</h3><span class="note">계정 수집 용량을 사용합니다</span></summary>
    <form id="textom-collect-form" class="form-table">
      <div class="row"><div class="th">키워드 <small>쉼표로 여러 개</small></div><div class="td"><input name="keywords" required placeholder="디지털웰빙, 디지털 디톡스"></div></div>
      <div class="row"><div class="th">수집 기간</div><div class="td inline"><input type="date" name="start" required value="${iso(new Date(today - 90 * 864e5))}"> ~ <input type="date" name="end" required value="${iso(today)}"></div></div>
      <div class="row"><div class="th">채널</div><div class="td channels">
        <div class="channel-group"><b>네이버</b>
          <label class="chk"><input type="checkbox" name="ch" value="naver_blog" checked>블로그</label><label class="chk"><input type="checkbox" name="ch" value="naver_news" checked>뉴스</label>
          <label class="chk"><input type="checkbox" name="ch" value="naver_cafe">카페</label><label class="chk"><input type="checkbox" name="ch" value="naver_kin">지식iN</label>
          <label class="chk"><input type="checkbox" name="ch" value="naver_web">웹문서</label></div>
        <div class="channel-group"><b>다음</b>
          <label class="chk"><input type="checkbox" name="ch" value="daum_blog">블로그</label><label class="chk"><input type="checkbox" name="ch" value="daum_news">뉴스</label>
          <label class="chk"><input type="checkbox" name="ch" value="daum_cafe">카페</label><label class="chk"><input type="checkbox" name="ch" value="daum_web">웹문서</label></div>
        <div class="channel-group"><b>구글</b>
          <label class="chk"><input type="checkbox" name="ch" value="google_web">웹문서</label><label class="chk"><input type="checkbox" name="ch" value="google_news">뉴스</label>
          <label class="chk"><input type="checkbox" name="ch" value="google_facebook">페이스북</label></div></div></div>
      <div class="actions"><button class="btn violet lg" type="submit">수집 등록</button></div>
    </form>
  </details>
  <div class="card"><div class="card-head"><h3>수집리스트 <small>TEXTOM</small></h3><div class="tools">
    <input type="search" id="collect-search" placeholder="검색" aria-label="TEXTOM 수집리스트 검색"><button class="btn" id="collect-refresh">새로고침</button></div></div>
    <div class="table-wrap"><table class="list-table" id="collect-table"></table></div><div class="pager" id="collect-pager"></div>
    <div id="collect-detail" class="detail" hidden></div></div>
  <div class="card"><div class="card-head"><h3>정제리스트 <small>TEXTOM</small></h3><div class="tools">
    <input type="search" id="clean-search" placeholder="검색" aria-label="TEXTOM 정제리스트 검색"><button class="btn" id="clean-refresh">새로고침</button></div></div>
    <div class="table-wrap"><table class="list-table" id="clean-table"></table></div><div class="pager" id="clean-pager"></div></div>`;

  $("#collect-refresh").onclick = () => { list.collect.page = 1; loadCollects(); };
  $("#clean-refresh").onclick = () => { list.clean.page = 1; loadCleans(); };
  $("#collect-search").addEventListener("keydown", (e) => e.key === "Enter" && $("#collect-refresh").click());
  $("#clean-search").addEventListener("keydown", (e) => e.key === "Enter" && $("#clean-refresh").click());
  $("#textom-collect-form").addEventListener("submit", submitCollect);
  $("#collect-table").addEventListener("click", onCollectClick);
  $("#clean-table").addEventListener("click", onCleanClick);
  $("#clean-table").addEventListener("change", (e) => {
    const sel = e.target.closest("select[data-download]");
    if (!sel || !sel.value) return;
    downloadUrl(`/api/textom/download/${sel.dataset.download}/${sel.value}`);
    toast("TEXTOM에서 파일을 받는 중입니다");
    sel.value = "";
  });
  try {
    await api("/api/textom/session");
    loadCollects(); loadCleans();
  } catch (e) {
    $("#collect-table").innerHTML = $("#clean-table").innerHTML = `<tbody><tr><td class="empty">${esc(e.message)}<br>Chrome(DevTools 포트)에서 TEXTOM에 로그인한 뒤 새로고침하세요</td></tr></tbody>`;
  }
}

function stateCell(state) {
  const label = { finish: "완료", wait: "대기", calc: "계산 중", working: "진행 중", ready: "준비" }[state] || state;
  return `<span class="state ${esc(state)}">${esc(label)}</span>`;
}

function pager(el, kind, count, pageSize) {
  const p = list[kind].page;
  el.innerHTML = `<button data-dir="-1" ${p <= 1 ? "disabled" : ""}>‹ 이전</button><span>${p}쪽</span><button data-dir="1" ${count < pageSize ? "disabled" : ""}>다음 ›</button>`;
  $$("button", el).forEach((b) => (b.onclick = () => { list[kind].page += +b.dataset.dir; kind === "collect" ? loadCollects() : loadCleans(); }));
}

async function loadCollects() {
  const table = $("#collect-table");
  table.innerHTML = `<tbody><tr><td class="empty">불러오는 중…</td></tr></tbody>`;
  try {
    const rows = await api(`/api/textom/collects?page=${list.collect.page}&keyword=${encodeURIComponent($("#collect-search").value)}`);
    table.innerHTML = `<thead><tr><th class="num">idx</th><th>제목</th><th>상태</th><th>기간</th><th>채널</th><th class="num">용량(KB)</th><th>등록일</th><th></th></tr></thead>
      <tbody>${rows.map((r) => `<tr>
        <td class="num">${esc(r.idx)}</td><td class="name">${esc(r.title)}</td><td>${stateCell(r.collect_state)}</td>
        <td>${esc(r.date_start)} ~ ${esc(r.date_end)}</td><td class="wrap">${esc(r.channel_kind)}</td>
        <td class="num">${r.total_size ? (+r.total_size).toFixed(1) : "-"}</td><td>${esc(r.regdate)}</td>
        <td><div class="row-actions"><button class="btn sm" data-detail="${esc(r.idx)}">상세</button>
          <button class="btn sm cyan" data-refine="${esc(r.idx)}" data-title="${esc(r.title)}" ${r.collect_state !== "finish" ? "disabled" : ""}>전처리</button></div></td>
      </tr>`).join("") || `<tr><td class="empty" colspan="8">수집 내역이 없습니다</td></tr>`}</tbody>`;
    pager($("#collect-pager"), "collect", rows.length, 10);
  } catch (e) {
    table.innerHTML = `<tbody><tr><td class="empty">${esc(e.message)}</td></tr></tbody>`;
  }
}

async function loadCleans() {
  const table = $("#clean-table");
  table.innerHTML = `<tbody><tr><td class="empty">불러오는 중…</td></tr></tbody>`;
  try {
    const rows = await api(`/api/textom/cleans?page=${list.clean.page}&keyword=${encodeURIComponent($("#clean-search").value)}`);
    table.innerHTML = `<thead><tr><th class="num">no</th><th>데이터</th><th>상태</th><th class="num">버전</th><th>생성일</th><th></th></tr></thead>
      <tbody>${rows.map((r) => {
        const ok = r.state === "finish" ? "" : "disabled";
        return `<tr><td class="num">${esc(r.no)}</td><td class="name">${esc(r.data_name)}</td><td>${stateCell(r.state)}</td>
          <td class="num">${esc(r.version_no)}</td><td>${esc(r.created_at)}</td>
          <td><div class="row-actions">
            <button class="btn sm violet" data-import="${esc(r.no)}" data-title="${esc(r.data_name)}" ${ok}>로컬로 가져오기</button>
            <select data-download="${esc(r.no)}" aria-label="TEXTOM 파일 다운로드" ${ok}>
              <option value="">다운로드…</option><option value="content">정제 데이터</option><option value="word_freq">단어 빈도</option>
              <option value="tfidf">TF-IDF</option><option value="bigram">bigram</option><option value="trigram">trigram</option></select>
          </div></td></tr>`;
      }).join("") || `<tr><td class="empty" colspan="6">정제 내역이 없습니다</td></tr>`}</tbody>`;
    pager($("#clean-pager"), "clean", rows.length, 5);
  } catch (e) {
    table.innerHTML = `<tbody><tr><td class="empty">${esc(e.message)}</td></tr></tbody>`;
  }
}

async function submitCollect(e) {
  e.preventDefault();
  const f = new FormData(e.target);
  const body = { keywords: f.get("keywords").split(",").map((k) => k.trim()).filter(Boolean), start: f.get("start"), end: f.get("end"), channels: f.getAll("ch") };
  if (!body.channels.length) return toast("채널을 하나 이상 고르세요", true);
  if (!(await ui.confirm(`TEXTOM에 수집을 등록합니다.\n키워드: ${body.keywords.join(", ")}\n기간: ${body.start} ~ ${body.end}\n채널: ${body.channels.join(", ")}\n\n계정 수집 용량을 사용합니다.`))) return;
  withBusy(e.submitter, async () => {
    await api("/api/textom/collect", { json: body });
    toast("수집을 등록했습니다. 완료되면 상태가 '완료'로 바뀝니다.");
    list.collect.page = 1;
    loadCollects();
  });
}

async function onCollectClick(e) {
  const btn = e.target.closest("button");
  if (!btn) return;
  if (btn.dataset.detail) {
    withBusy(btn, async () => {
      const d = await api(`/api/textom/collects/${btn.dataset.detail}`);
      const ch = (d.channels || []).map((c) => `${esc(c.channel)}·${esc(c.sub_channel)} <b>${(+c.data_size).toFixed(1)}KB</b>`).join(" &nbsp;/&nbsp; ");
      const box = $("#collect-detail");
      box.hidden = false;
      box.innerHTML = `<b>${esc(d.overview?.[0]?.keyword)}</b> (idx ${esc(btn.dataset.detail)}) — ${ch || "수집된 데이터 없음"}`;
    });
  }
  if (btn.dataset.refine) {
    if (!(await ui.confirm(`'${btn.dataset.title}' 수집 데이터를 TEXTOM에서 전처리합니다.\n(명사 형태소 분석 + 완전일치 중복 제거)\n\n정제리스트에 새 버전이 생깁니다.`))) return;
    withBusy(btn, async () => {
      await api("/api/textom/refine", { json: { idx: +btn.dataset.refine } });
      toast("전처리를 등록했습니다. 몇 분 뒤 정제리스트에 새 버전이 나타납니다.");
      setTimeout(loadCleans, 3000);
    });
  }
}

function onCleanClick(e) {
  const btn = e.target.closest("button[data-import]");
  if (!btn) return;
  withBusy(btn, async () => {
    toast("TEXTOM에서 정제 데이터를 받는 중입니다");
    const meta = await api(`/api/textom/import/${btn.dataset.import}`, { json: { name: `${btn.dataset.title} (TEXTOM ${btn.dataset.import})` } });
    toast(`${meta.count.toLocaleString()}건을 가져왔습니다. TEXTOM 정제데이터는 정제 버전 1입니다.`);
    go("cleans", { ds: meta.id });
  });
}
