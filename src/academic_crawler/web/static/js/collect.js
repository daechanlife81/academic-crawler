// 데이터 수집: 포털/채널(공식 검색 API) · 보유데이터(xlsx/csv 업로드) → 수집리스트 생성
import { $, $$, api, esc, toast, withBusy, waitJob } from "./util.js";
import { go } from "./app.js";

const NAMES = { naver: "네이버", daum: "다음", youtube: "YouTube" };
const KINDS = { blog: "블로그", news: "뉴스", cafe: "카페", kin: "지식iN", web: "웹문서", video: "동영상" };
// 포털별 수집 한계 (2026-10 실측·공식 문서 기준) — 포털 이름 hover/focus 툴팁
const TIPS = {
  naver: "네이버 검색 API (NAVER API HUB)\n· 소스마다 최근 최대 1,000건까지만 받습니다.\n· 기간을 넣으면 최신순으로 받아 기간 밖은 버립니다. 오래전 기간은 적게 나옵니다.\n· 기간이 없으면 정확도순.\n· 하루 25,000회 호출 한도.",
  daum: "카카오(다음) 검색 API\n· 뉴스는 없습니다. 네이버 뉴스와 대부분 겹치고, 꼭 필요하면 TEXTOM 계정으로 수집하세요.\n· 블로그 = 티스토리·브런치 글.\n· 최대치 예 (키워드마다 다름): 블로그 588 · 카페 973 · 웹문서 621 · 동영상 450건.\n· 기간을 넣으면 최신순, 없으면 정확도순.",
  youtube: "YouTube Data API\n· 기간을 서버에서 걸러 주므로 오래전 기간도 됩니다.\n· 50건 검색 1회에 할당량 100, 하루 10,000 → 약 100회.",
};

export function render(main) {
  main.innerHTML = `
  <div class="card">
    <nav class="box-tabs" role="tablist">
      <button class="on" data-tab="portal">포털/채널</button>
      <button data-tab="file">보유데이터</button>
    </nav>

    <form id="portal-form" class="form-table" data-pane="portal">
      <div class="row"><div class="th">키워드</div><div class="td"><input name="keyword" required placeholder="디지털웰빙"></div></div>
      <div class="row"><div class="th">수집 기간 <small>선택</small></div><div class="td inline">
        <input type="date" name="start"> ~ <input type="date" name="end">
        <span class="note">비워 두면 기간 없이 정확도순으로 받습니다</span></div></div>
      <div class="row"><div class="th">수집 채널</div><div class="td"><div id="source-list" class="channels">불러오는 중…</div>
        <p class="note">포털 이름에 마우스를 올리면 수집 한계가 보입니다 <span id="key-note"></span></p></div></div>
      <div class="row"><div class="th">채널별 최대 건수</div><div class="td inline"><input type="number" name="limit" value="100" min="1" max="1000"></div></div>
      <div class="row"><div class="th">수집 범위</div><div class="td"><label class="chk"><input type="checkbox" name="full_text"> 원문 본문까지 수집 <small>(느림. 기본은 제목 + 검색 요약)</small></label></div></div>
      <div class="actions"><span class="status" id="collect-status"></span><button class="btn violet lg" type="submit">수집리스트생성</button></div>
    </form>

    <form id="file-form" class="form-table" data-pane="file" hidden>
      <div class="row"><div class="th">파일</div><div class="td">
        <label class="drop" id="drop"><input type="file" name="file" accept=".xlsx,.csv" required>
          <span class="drop-text">파일을 끌어다 놓거나 눌러서 고르세요 <small>.xlsx · .csv · TEXTOM 정제 데이터 xlsx 그대로 가능</small></span></label></div></div>
      <div class="row"><div class="th">데이터명</div><div class="td"><input name="name" required placeholder="파일 이름으로 채워집니다"></div></div>
      <div class="row"><div class="th">제목 컬럼 <small>없으면 비움</small></div><div class="td"><select name="title_col" disabled></select></div></div>
      <div class="row"><div class="th">본문 컬럼</div><div class="td"><select name="content_col" disabled required></select></div></div>
      <div class="actions"><button class="btn violet lg" type="submit" disabled>수집리스트생성</button></div>
    </form>
  </div>`;

  $$(".box-tabs button", main).forEach((b) => (b.onclick = () => {
    $$(".box-tabs button", main).forEach((x) => x.classList.toggle("on", x === b));
    $$("[data-pane]", main).forEach((p) => (p.hidden = p.dataset.pane !== b.dataset.tab));
  }));
  loadSources(main);
  $("#portal-form", main).addEventListener("submit", (e) => submitPortal(e, main));
  setupFile(main);
}

async function loadSources(main) {
  try {
    const rows = await api("/api/sources");
    const groups = {};
    for (const s of rows) (groups[s.id.split(":")[0]] ??= []).push(s);
    $("#source-list", main).innerHTML = Object.entries(groups).map(([p, list]) => `<div class="channel-group">
      <b class="portal" tabindex="0" data-tip="${esc(TIPS[p] || "")}" aria-label="${esc(NAMES[p] + ". " + (TIPS[p] || ""))}">${esc(NAMES[p])}</b>
      ${list.map((s) => {
        const k = s.id.split(":")[1];
        return `<label class="chk ${s.has_key ? "" : "disabled"}" title="${s.has_key ? "" : ".env 에 API 키가 없습니다"}">
        <input type="checkbox" name="sources" value="${esc(s.id)}" ${s.has_key ? "" : "disabled"} ${s.has_key && p === "naver" && (k === "blog" || k === "news") ? "checked" : ""}>
        ${esc(k ? KINDS[k] : "동영상")}${s.has_key ? "" : ' <span class="tag">키 없음</span>'}</label>`;
      }).join("")}</div>`).join("");
    $("#key-note", main).textContent = rows.some((s) => !s.has_key) ? "· 키가 없는 채널은 .env 에 API 키를 넣으면 켜집니다 (README 참고)" : "";
  } catch (e) {
    toast(e.message, true);
  }
}

function submitPortal(e, main) {
  e.preventDefault();
  const f = new FormData(e.target);
  const sources = f.getAll("sources");
  if (!sources.length) return toast("수집 채널을 하나 이상 고르세요", true);
  const body = { keyword: f.get("keyword").trim(), sources, limit: +f.get("limit"),
    start: f.get("start") || null, end: f.get("end") || null, full_text: f.has("full_text") };
  const status = $("#collect-status", main);
  withBusy(e.submitter, async () => {
    const { job_id } = await api("/api/collect", { json: body });
    status.className = "status running";
    const job = await waitJob(job_id, (m) => (status.textContent = m)).catch((err) => { status.className = "status err"; status.textContent = err.message; throw err; });
    status.textContent = "";
    toast("수집리스트를 만들었습니다");
    go("collects", { ds: job.result.dataset });
  });
}

function setupFile(main) {
  const form = $("#file-form", main), drop = $("#drop", main), input = form.file;
  let uploadId = null;
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, () => drop.classList.remove("over")));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; input.dispatchEvent(new Event("change")); }
  });
  input.addEventListener("change", async () => {
    const file = input.files[0];
    if (!file) return;
    $(".drop-text", drop).textContent = `${file.name} 올리는 중…`;
    try {
      const fd = new FormData();
      fd.append("file", file);
      const up = await api("/api/upload", { method: "POST", body: fd });
      uploadId = up.upload_id;
      const opts = up.columns.map((c) => `<option>${esc(c)}</option>`).join("");
      form.title_col.innerHTML = `<option value="">(없음)</option>${opts}`;
      form.content_col.innerHTML = opts;
      form.title_col.value = up.detected.title || "";
      form.content_col.value = up.detected.content || up.columns[0];
      form.title_col.disabled = form.content_col.disabled = $("button[type=submit]", form).disabled = false;
      if (!form.name.value) form.name.value = file.name.replace(/\.(xlsx|csv)$/i, "");
      drop.classList.add("has-file");
      $(".drop-text", drop).innerHTML = `${esc(file.name)} <small>컬럼 ${up.columns.length}개${up.detected.content ? " · 제목/본문 자동 인식" : ""}${up.columns.includes("정제데이터") ? " · TEXTOM 정제데이터는 정제 버전 1로 들어갑니다" : ""}</small>`;
    } catch (err) {
      $(".drop-text", drop).textContent = "파일을 끌어다 놓거나 눌러서 고르세요";
      toast(err.message, true);
    }
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const f = new FormData(form);
    withBusy(e.submitter, async () => {
      const meta = await api("/api/upload/import", { json: { upload_id: uploadId, name: f.get("name").trim(),
        title_col: f.get("title_col") || null, content_col: f.get("content_col") } });
      toast(`${meta.count.toLocaleString()}건을 수집리스트에 넣었습니다`);
      go("collects", { ds: meta.id });
    });
  });
}
