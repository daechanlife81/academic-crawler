// 데이터 수집 (TEXTOM /collect/data): 포털/채널 · 학술(KCI) · 보유데이터 탭 → 수집리스트생성
// 수집은 뒤에서 돌고, 등록하면 TEXTOM 처럼 바로 수집리스트로 간다 (수집중 → 수집완료).
import { $, $$, api, esc, fmt, ui, layer, sourceLabel } from "./util.js";
import { go } from "./app.js";

const MAX_WORDS = 5;
// TEXTOM 채널 배치. 공식 API 가 없는 채널은 /api/sources 의 unavailable 로 비활성.
// 안내의 수치는 모두 /api/limits (local/limits.py) 에서 온다: L = { naver, daum, youtube, google_news, serper, kci }
const PORTALS = [
  { id: "naver", logo: `<b class="logo_naver">NAVER</b>`, kinds: [["naver:web", "웹문서"], ["naver:news", "뉴스"], ["naver:blog", "블로그"], ["naver:cafe", "카페"], ["naver:kin", "지식IN"]],
    guide: (L) => `네이버 검색 API 는 채널마다 최근 ${fmt(L.naver.max)}건까지 받고 (요청 1회 ${fmt(L.naver.page)}건), 기간 밖 문서는 버립니다.
      호출 한도는 NAVER API HUB 검색 API 를 모두 합쳐 월 ${fmt(L.naver.month)}회입니다.` },
  { id: "daum", logo: `<b class="logo_daum"><i>D</i><i>a</i><i>u</i><i>m</i></b>`, kinds: [["daum:web", "웹문서"], ["daum:news", "뉴스"], ["daum:blog", "티스토리"], ["daum:cafe", "카페"]],
    guide: (L) => `티스토리, 카페, 웹문서는 카카오 검색 API 가 열어 주는 문서까지 받습니다.
      검색어마다 다르고 보통 ${fmt(L.daum.typical_max)}건 미만입니다 (요청 1회 ${fmt(L.daum.page)}건). 하루 호출 한도는 API마다 ${fmt(L.daum.day)}회, 다음 검색 전체 ${fmt(L.daum.day_total)}회입니다.<br>
      뉴스는 카카오 검색 API 에 없어 수집할 수 없습니다. 빅카인즈(bigkinds.or.kr)에서 뉴스 검색 결과를 엑셀로 받아 보유데이터로 올리면 자동으로 인식합니다.` },
  { id: "google", logo: `<b class="logo_google"><i>G</i><i>o</i><i>o</i><i>g</i><i>l</i><i>e</i></b>`, kinds: [["google:web", "웹문서"], ["google:news", "뉴스"], ["google:facebook", "구글페이스북"]],
    guide: (L) => `<b>구글페이스북</b>은 구글에서 수집하는 페이스북 문서 입니다. 웹문서·구글페이스북은 Serper 검색 API 로 받습니다.
      요청 1회에 크레딧 1개(결과 ${fmt(L.serper.page)}건)가 들고,
      키워드·기간마다 최대 ${fmt(L.serper.page * L.serper.pages)}건(크레딧 ${fmt(L.serper.pages)}개)까지 받습니다.
      가입하면 무료 크레딧 ${fmt(L.serper.free)}개를 줍니다.<br>
      뉴스는 Google News RSS 로 요청마다 약 ${fmt(L.google_news.per_request)}건을 받습니다. 수집단위를 쓰면 기간마다 받습니다.<br>
      <span class="serper_balance">Serper 남은 크레딧 확인 중…</span>` },
  { id: "extra", logo: `<b class="logo_youtube"><i class="fab fa-youtube"></i>YouTube</b>`, kinds: [["youtube", "YouTube"], ["daum:video", "다음 동영상"]],
    guide: (L) => `acrawl 추가 채널입니다. YouTube 는 기간을 서버에서 걸러 오래전 기간도 됩니다
      (검색 1회 ${fmt(L.youtube.page)}건, 하루 검색 ${fmt(L.youtube.day_searches)}회까지).
      다음 동영상은 검색어마다 최대 ${fmt(L.daum.video_page * L.daum.video_pages)}건입니다.` },
];
const UNIT_RANGE = { N: "3년", Y: "10년", M: "3년", W: "6개월", D: "60일" };
const OPERATOR_TIP = `<strong>"" : 정확히 일치하는 단어/문장 </strong>입력한 단어와 정확하게 일치하는 단어가 포함된 데이터를 수집<br>예시) "빅데이터"<br><br>
  <strong>+ : 반드시 포함되어 있는 단어</strong>입력한 단어가 모두 포함되어 있는 데이터를 수집<br>예시) 빅데이터 +텍스톰 <br><br>
  <strong>- : 제외하는 단어</strong>입력한 단어를 제외하고 데이터를 수집<br>예시) 빅데이터 -텍스톰 <br>
  <em>* +, - 사용 시, 연산자 앞은 공백(띄어쓰기), <br>연산자 뒤에 위치하는 단어는 공백없이 위치해야 합니다.</em><br>
  <strong>| : 입력한 단어가 하나 이상 포함된 문서</strong>입력한 단어가 하나 이상 포함되어 있는 데이터를 수집<br>예시) 빅데이터 | 텍스톰 <br>
  <em>* | 사용 시, 연산자 앞/뒤 공백(띄어쓰기)이 필요합니다.</em><em>* 적용가능채널 : <b>네이버</b>, <b>구글</b></em>`;
const unitTip = (L) => `<strong>수집단위 설정</strong>
  - 수집 단위는 일/주/월/년의 시간 단위마다 따로 요청해 더 많은 데이터를 모으는 기능입니다.<br><br>
  ※ 수집단위 기능을 사용할 수 있는 채널<br> - 구글 : 뉴스 (기간마다 약 ${fmt(L.google_news.per_request)}건),
  웹문서·구글페이스북 (기간마다 최대 ${fmt(L.serper.page * L.serper.pages)}건 = 크레딧 ${fmt(L.serper.pages)}개)<br>
  - YouTube (기간마다 ${fmt(L.youtube.page)}건 = 검색 1회)<br><br>
  ※ 네이버·다음 검색 API 는 기간을 지정할 수 없어 수집단위를 써도 늘지 않습니다 (최근 문서부터 받음).
  <em>예) 2026.01.01 ~ 2026.06.30 기간을 '월' 단위로 수집하면 구글 뉴스를 6번 나눠 최대 약 ${fmt(6 * L.google_news.per_request)}건 받습니다.</em>`;

const iso = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
const today = () => new Date();
const back = (unit, n) => { const d = today(); if (unit === "Y") d.setFullYear(d.getFullYear() - n); else if (unit === "M") d.setMonth(d.getMonth() - n); else d.setDate(d.getDate() - n); return d; };
const DEFAULT_START = { N: () => back("M", 3), Y: () => back("Y", 1), M: () => back("M", 1), W: () => back("D", 7), D: () => back("D", 7) };

const keywordRow = (first, placeholder) => `<div class="keyw_area">
  <input type="text" name="keyword" placeholder="${placeholder}" aria-label="수집 단어">
  ${first ? `<button type="button" class="btn m_violet" data-add title="단어추가"><i class="fas fa-plus"></i></button>`
    : `<button type="button" class="btn m_grey" data-remove title="단어삭제"><i class="fas fa-minus"></i></button>`}</div>`;
const keywordsOf = (pane) => $$("input[name=keyword]", pane).map((i) => i.value.trim()).filter(Boolean);
// 검증 알림 뒤 등록을 멈춘다 (ui.alert 는 true 로 끝나므로 따로 false 를 돌려준다)
const fail = async (msg) => { await ui.alert(msg); return false; };

export async function render(main) {
  const [sources, L] = await Promise.all([api("/api/sources").catch(() => []), api("/api/limits")]);
  main.innerHTML = `<div class="collect_page">
    <div class="tab_fd" role="tablist">
      <a class="on" data-tab="portal" role="tab">포털/채널</a><a data-tab="academic" role="tab">학술(KCI·OpenAlex)</a><a data-tab="data" role="tab">보유데이터</a>
    </div>
    <div class="scrollarea box"><div class="wrap_scroll pd32">
      <div data-pane="portal">${portalPane(L)}</div>
      <div data-pane="academic" hidden>${academicPane(L)}</div>
      <div data-pane="data" hidden>${dataPane()}</div>
    </div></div>
    <div class="btnarea_mainb"><button class="btn_main" id="collect_list">수집리스트생성 <i class="fas fa-angle-double-right"></i></button>
      <div class="state_loading" hidden><span class="spin"></span> 수집 등록 중입니다.</div></div>
  </div>`;
  let tab = "portal";
  $$(".tab_fd a", main).forEach((a) => (a.onclick = () => {
    tab = a.dataset.tab;
    $$(".tab_fd a", main).forEach((x) => x.classList.toggle("on", x === a));
    $$("[data-pane]", main).forEach((p) => (p.hidden = p.dataset.pane !== tab));
  }));
  // 단어추가 · 삭제 (최대 5개)
  main.addEventListener("click", (e) => {
    const pane = e.target.closest("[data-pane]");
    if (e.target.closest("[data-add]")) {
      const list = $(".keyword_input", pane);
      if (list.children.length >= MAX_WORDS) return ui.alert("최대 5개까지 등록 가능");
      list.insertAdjacentHTML("beforeend", keywordRow(false, "수집할 단어를 입력하세요."));
    }
    if (e.target.closest("[data-remove]")) e.target.closest(".keyw_area").remove();
    const tip = e.target.closest(".tipbtn > .btn");
    $$(".tipbtn.open", main).forEach((t) => t !== tip?.parentElement && t.classList.remove("open"));
    if (tip) tip.parentElement.classList.toggle("open");
  });
  setupPortal($("[data-pane=portal]", main), sources, L);
  loadSerperBalance($("[data-pane=portal]", main), L, sources);
  setupAcademic($("[data-pane=academic]", main), sources);
  setupData($("[data-pane=data]", main));
  const btn = $("#collect_list", main), loading = $(".state_loading", main);
  btn.onclick = async () => {
    const submit = { portal: submitPortal, academic: submitAcademic, data: submitData }[tab];
    const pane = $(`[data-pane=${tab}]`, main);
    btn.hidden = true;
    loading.hidden = false;
    try {
      if (await submit(pane, L)) { await ui.alert("수집이 등록되었습니다."); go("collects"); }
    } catch (err) {
      await ui.alert(err.message || "수집이 등록되지 않았습니다.");
    } finally {
      btn.hidden = false;
      loading.hidden = true;
    }
  };
}

/* ── 포털/채널 ── */
function portalPane(L) {
  return `<section class="boxcont tline mb20"><h5>단어 검색량</h5><div class="boxcont_body">
      <div class="keyw_area"><input type="text" id="preview_key" placeholder="검색할 단어를 입력하세요." aria-label="검색할 단어">
        <button type="button" class="btn violet" id="preview_btn">확인</button></div>
      <span class="guide">입력한 단어의 채널별 검색 결과 수를 조회합니다. 쉼표(,)로 나눠 ${MAX_WORDS}개까지 한 번에 볼 수 있습니다.<br>
        단어·채널마다 검색 API 를 1회씩 호출합니다 (네이버 월 ${fmt(L.naver.month)}회, 다음 API마다 하루 ${fmt(L.daum.day)}회 한도에 포함).</span></div></section>
    <section class="boxcont tline"><h5>수집 단어</h5><div class="boxcont_body">
      <div class="kw_line"><div class="keyword_input">${keywordRow(true, "수집할 단어를 입력하세요.")}</div>
        <span class="tipbtn"><button type="button" class="btn grey">연산자<i class="fas fa-angle-down"></i></button><span class="tip">${OPERATOR_TIP}</span></span></div>
      <span class="guide"><b>단어추가</b>를 사용하면 여러개의 <b>수집리스트</b>를 한번에 생성할 수 있습니다. <em>(동일한 수집조건, 다른 수집 단어의 리스트로 생성)</em></span></div></section>
    <section class="boxcont"><h5>수집단위</h5><div class="boxcont_body">
      <span class="seg_t"><input type="radio" id="unit_n" name="use_unit" value="N" checked><label for="unit_n">사용안함</label><input type="radio" id="unit_y" name="use_unit" value="Y"><label for="unit_y">사용</label></span>
      <span class="unit_kind" hidden><span class="boxcont_radio">${[["Y", "년"], ["M", "월"], ["W", "주"], ["D", "일"]].map(([v, t], i) =>
        `<input type="radio" id="kind_${v}" name="unit" value="${v}" ${i ? "" : "checked"}><label for="kind_${v}">${t}</label>`).join("")}</span>
        <span class="tipbtn"><button type="button" class="btn grey">수집단위 설정 <i class="fas fa-question-circle"></i></button><span class="tip">${unitTip(L)}</span></span></span></div></section>
    <section class="boxcont"><h5>기간</h5><div class="boxcont_body">
      <div class="termarea"><a data-pick="date_start" title="달력"><i class="fas fa-calendar-alt"></i></a><input type="date" id="date_start" aria-label="시작일">
        <em>~</em><a data-pick="date_end" title="달력"><i class="fas fa-calendar-alt"></i></a><input type="date" id="date_end" aria-label="종료일"></div>
      <span class="guide">수집기간은 최대 <b id="date_guide">3년</b>까지 설정 가능합니다.</span></div></section>
    <section class="boxcont noline"><h5>채널</h5><div class="boxcont_body"><ul class="list_ch" id="list_ch"></ul></div></section>
    <section class="boxcont"><h5>수집 범위</h5><div class="boxcont_body">
      <label><input type="checkbox" id="full_text">원문 본문까지 수집</label>
      <span class="guide">acrawl 추가 기능입니다. 기본은 제목 + 검색 요약이고, 켜면 원문 페이지 본문을 받아 느립니다 (YouTube·구글 뉴스·구글페이스북 제외).</span></div></section>`;
}

function setupPortal(pane, sources, L) {
  const byId = Object.fromEntries(sources.map((s) => [s.id, s]));
  $("#list_ch", pane).innerHTML = PORTALS.map((p) => `<li data-portal="${p.id}"><span class="ch_logo">${p.logo}</span>
    <div class="ch_child_wrap"><span class="ch_child">${p.kinds.map(([id, label]) => {
      const s = byId[id] || {}, off = !s.has_key, why = s.unavailable || (off ? ".env 에 API 키가 없습니다 (README 참고)" : "");
      return `<input type="checkbox" id="ch_${id.replace(":", "_")}" value="${id}" ${off ? "disabled" : ""}><label for="ch_${id.replace(":", "_")}" title="${esc(why)}">${label}${
        s.unavailable ? ' <small class="tag">API 없음</small>' : off ? ' <small class="tag">키 없음</small>' : ""}</label>`;
    }).join("")}<input type="checkbox" id="all_${p.id}" data-all><label for="all_${p.id}">전체</label></span>
      <span class="guide">${p.guide(L)}</span></div></li>`).join("");
  $("#list_ch", pane).addEventListener("change", (e) => {
    const li = e.target.closest("li"), boxes = $$("input:not([data-all]):not(:disabled)", li);
    if (e.target.dataset.all !== undefined) boxes.forEach((b) => (b.checked = e.target.checked));
    else $("[data-all]", li).checked = boxes.length > 0 && boxes.every((b) => b.checked);
  });
  const start = $("#date_start", pane), end = $("#date_end", pane);
  const unit = () => ($("#unit_y", pane).checked ? $("input[name=unit]:checked", pane).value : "N");
  const setDates = () => {
    start.value = iso(DEFAULT_START[unit()]());
    end.value = iso(today());
    $("#date_guide", pane).textContent = UNIT_RANGE[unit()];
  };
  start.max = end.max = iso(today());
  setDates();
  $$("input[name=use_unit], input[name=unit]", pane).forEach((r) => r.addEventListener("change", () => {
    $(".unit_kind", pane).hidden = !$("#unit_y", pane).checked;
    setDates();
  }));
  start.addEventListener("change", () => (end.min = start.value));
  $$("[data-pick]", pane).forEach((a) => (a.onclick = () => { const i = $(`#${a.dataset.pick}`, pane); i.focus(); i.showPicker?.(); }));
  $("#preview_btn", pane).onclick = () => previewCounts($("#preview_key", pane).value.trim(), L);
  $("#preview_key", pane).addEventListener("keydown", (e) => e.key === "Enter" && $("#preview_btn", pane).click());
}

// 구글 줄의 Serper 남은 크레딧. 탭을 막지 않고 나중에 채우며, 실패하면 글만 바뀐다.
// 크레딧을 다 쓰면 Serper 채널(웹문서·구글페이스북)을 끄고 경고를 띄운다 (구글 뉴스는 RSS 라 그대로)
async function loadSerperBalance(pane, L, sources) {
  const b = await api("/api/serper/balance").catch(() => ({ state: "error" })), free = L.serper.free;
  const line = $(".serper_balance", pane), out = b.state === "ok" && b.balance < 1;
  line.classList.toggle("out", out);
  line.innerHTML = out ? "Serper 크레딧을 모두 썼습니다 (남은 0개). 웹문서·구글페이스북은 serper.dev 에서 크레딧을 충전한 뒤 쓸 수 있습니다."
    : b.state === "ok" ? `Serper 남은 크레딧 <b>${fmt(b.balance)}</b>개${b.balance <= free ? ` / 무료 ${fmt(free)}개` : ""}`
    : b.state === "no_key" ? `.env 에 SERPER_API_KEY 가 없습니다. serper.dev 에 가입하면 무료 크레딧 ${fmt(free)}개를 줍니다 (README 참고).`
    : `Serper 남은 크레딧을 확인하지 못했습니다.${b.message ? ` ${esc(b.message)}` : ""}`;
  if (!out) return;
  for (const s of sources.filter((x) => x.serper && x.has_key)) {
    const box = $(`#ch_${s.id.replace(":", "_")}`, pane), label = $(`label[for=${box.id}]`, pane);
    box.checked = false;
    box.disabled = true;
    label.title = "Serper 크레딧을 모두 썼습니다.";
    label.insertAdjacentHTML("beforeend", ' <small class="tag">크레딧 없음</small>');
    box.dispatchEvent(new Event("change", { bubbles: true }));  // '전체' 체크 상태를 다시 맞춘다
  }
}

async function previewCounts(keyword, L) {
  if (keyword.replace(/[^가-힣a-zA-Z0-9]/g, "").length < 2) return ui.alert("2자 이상의 키워드를 입력해주세요.");
  if (keyword.split(",").filter((w) => w.trim()).length > MAX_WORDS) return ui.alert("네이버 API 제한으로 인해, 5개 이하의 키워드만 동시에 미리보기가 가능합니다.");
  const l = layer({ title: "키워드 미리보기", wide: true, white: true, html: `<div class="loading_area"><span class="spin"></span><p>검색 결과 수를 조회하고 있습니다.</p></div>` });
  try {
    const res = await api(`/api/collect/counts?keyword=${encodeURIComponent(keyword)}`);
    const rows = res[0].rows.map((r, i) => `<tr><td>${esc(sourceLabel(r.source).split(" ")[0])}</td><td>${esc(sourceLabel(r.source).split(" ").slice(1).join(" "))}</td>
      ${res.map((k) => { const t = k.rows[i].total; return `<td class="r">${t == null ? '<small class="tag">키 없음</small>' : t.toLocaleString()}</td>`; }).join("")}</tr>`).join("");
    l.body.innerHTML = `<table class="tbl01"><thead><tr><th>채널</th><th>섹션</th>${res.map((k) => `<th>${esc(k.keyword)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>
      <p class="guide">검색 API 가 알려 주는 전체 검색 결과 수입니다. 실제로 받을 수 있는 건수는 네이버 채널마다 ${fmt(L.naver.max)}건,
        다음은 보통 ${fmt(L.daum.typical_max)}건 미만입니다. 구글 웹문서·구글페이스북은 조회할 때마다 Serper 크레딧이 들어 여기서는 조회하지 않습니다.</p>`;
  } catch (e) {
    l.close();
    ui.alert(e.message || "키워드 미리보기를 등록할 수 없습니다.");
  }
}

async function submitPortal(pane, L) {
  const keywords = keywordsOf(pane);
  if (!keywords.length) return fail("키워드를 입력해주세요");
  if (new Set(keywords).size !== keywords.length) return fail("중복된 키워드가 있습니다.");
  const start = $("#date_start", pane).value, end = $("#date_end", pane).value;
  if (!start) return fail("시작일자를 지정해 주세요");
  if (!end) return fail("종료일자를 지정해 주세요");
  const sources = $$("#list_ch input:checked:not([data-all])", pane).map((b) => b.value);
  if (!sources.length) return fail("채널을 선택해주세요");
  const unit = $("#unit_y", pane).checked ? $("input[name=unit]:checked", pane).value : null;
  const body = { keywords, sources, start, end, unit, full_text: $("#full_text", pane).checked };
  // 유료 크레딧·하루 할당량을 쓰는 채널은 서버가 계산한 최대 사용량을 같은 확인창에 보인다
  const est = await api("/api/collect/estimate", { json: body }), msg = ["수집리스트를 등록하시겠습니까?"];
  if (est.serper_credits) {
    const left = est.serper_balance;
    if (left != null && left < 1) return fail("Serper 크레딧을 모두 써서 구글 웹문서·구글페이스북은 수집할 수 없습니다. 두 채널을 빼고 다시 등록해 주세요.");
    msg.push(`구글 웹문서·구글페이스북: Serper 크레딧 최대 ${fmt(est.serper_credits)}개${left == null ? "" : ` (남은 ${fmt(left)}개)`}`);
    if (left != null && est.serper_credits > left) msg.push("남은 크레딧보다 많아, 크레딧이 떨어지면 그 뒤 구글 수집은 멈춥니다.");
  }
  if (est.youtube_searches) {
    msg.push(`YouTube: 검색 최대 ${fmt(est.youtube_searches)}회 (하루 ${fmt(L.youtube.day_searches)}회까지)`);
    if (est.youtube_searches > L.youtube.day_searches) msg.push("하루 검색 한도를 넘으면 그 뒤 YouTube 수집은 멈춥니다 (다른 채널은 계속 받습니다).");
  }
  if (!(await ui.confirm(msg.join("\n")))) return false;
  await api("/api/collect", { json: body });
  return true;
}

/* ── 학술(KCI) ── */
function academicPane(L) {
  const year = today().getFullYear();
  return `<section class="boxcont tline"><h5>학술 출처</h5><div class="boxcont_body">
      <label>제공처 <select id="academic_provider"><option value="kci">KCI</option><option value="openalex">OpenAlex</option></select></label>
      <label>단어별 최대 건수 <input type="number" id="academic_limit" min="1" max="${L.kci.max}" value="${L.kci.max}" aria-label="학술 수집 최대 건수"></label>
      <label id="academic_account" hidden><input type="checkbox" id="academic_use_key"> 기존 OpenAlex 계정 키 사용 (선불 잔액 차감 가능)</label>
      <p class="guide" id="academic_scope"></p></div></section>
    <p class="notice_line" id="kci_notice" hidden></p>
    <section class="boxcont tline"><h5>수집 단어</h5><div class="boxcont_body">
      <div class="keyword_input">${keywordRow(true, "수집 단어를 입력하세요.")}</div>
      <span class="guide">KCI 최대 ${fmt(L.kci.max)}건 (요청당 ${fmt(L.kci.page)}건), OpenAlex 최대 ${fmt(L.openalex.max)}건 (요청당 ${fmt(L.openalex.page)}건).
        수집된 자료에서 DOI·인용·공저자 관계를 확인할 수 있습니다.</span></div></section>
    <section class="boxcont tline"><h5>기간</h5><div class="boxcont_body">
      <div class="termarea"><a title="연도"><i class="fas fa-calendar-alt"></i></a><input type="number" id="year_start" min="1950" max="${year}" placeholder="시작 연도" aria-label="시작 연도">
        <em>~</em><a title="연도"><i class="fas fa-calendar-alt"></i></a><input type="number" id="year_end" min="1950" max="${year}" placeholder="종료 연도" aria-label="종료 연도"></div></div></section>`;
}

// 키가 없으면 안내를 띄운다. .env 에 신청일(KCI_KEY_REQUESTED)을 적어 두었으면 '신청 중'으로 보인다
function setupAcademic(pane, sources) {
  const kci = sources.find((s) => s.id === "kci:article") || {}, notice = $("#kci_notice", pane);
  pane.dataset.kci = kci.has_key ? "" : kci.requested ? "pending" : "none";
  notice.innerHTML = kci.requested
    ? `<i class="fas fa-hourglass-half"></i> KCI Open API 인증키 <b>신청 중</b>입니다 (${esc(kci.requested)} 신청 · 발급 대기).
      승인 메일을 받으면 발급된 키를 .env 의 KCI_API_KEY 에 넣고 서버를 다시 켜면 수집할 수 있습니다.`
    : `<i class="fas fa-info-circle"></i> KCI Open API 키(KCI_API_KEY)가 없습니다. KCI 포털(www.kci.go.kr)의 KCI 데이터 제공 &gt; OPEN API 에서
      인증키를 신청하고, 발급되면 .env 에 넣은 뒤 서버를 다시 켜면 수집할 수 있습니다 (README 참고).`;
  const update = () => {
    const oa = $("#academic_provider", pane).value === "openalex";
    notice.hidden = oa || !!kci.has_key;
    $("#academic_account", pane).hidden = !oa;
    $("#academic_use_key", pane).disabled = !sources.find((s) => s.id === "openalex:work")?.has_key;
    if (!oa) $("#academic_use_key", pane).checked = false;
    $("#academic_scope", pane).textContent = oa
      ? "OpenAlex: 제목·초록·전문 색인·키워드를 검색합니다. 저장은 제목·제공 초록·학술 메타데이터이며 전문은 내려받지 않습니다. 익명 검색이 기본입니다. 한국 논문도 포함됩니다."
      : "KCI: 논문명·키워드·초록에서 찾습니다. KCI는 하루 호출 한도를 따로 밝히지 않습니다.";
  };
  $("#academic_provider", pane).onchange = update;
  update();
}

async function submitAcademic(pane) {
  const provider = $("#academic_provider", pane).value;
  if (provider === "kci" && pane.dataset.kci) {
    return fail(pane.dataset.kci === "pending" ? "KCI Open API 인증키가 아직 발급되지 않아 학술 데이터를 수집할 수 없습니다."
      : "KCI Open API 키(KCI_API_KEY)가 없어 학술 데이터를 수집할 수 없습니다.");
  }
  const keywords = keywordsOf(pane);
  if (!keywords.length) return fail("키워드를 입력해주세요");
  if (new Set(keywords).size !== keywords.length) return fail("중복된 키워드가 있습니다.");
  const s = $("#year_start", pane).value, e = $("#year_end", pane).value;
  if (!s) return fail("시작일자를 지정해 주세요");
  if (!e) return fail("종료일자를 지정해 주세요");
  if (+s > +e) return fail("종료일자는 시작일자보다 커야합니다.");
  const limit = +$("#academic_limit", pane).value, use_api_key = provider === "openalex" && $("#academic_use_key", pane).checked;
  if (!Number.isInteger(limit) || limit < 1 || limit > +$("#academic_limit", pane).max) return fail("최대 건수를 허용 범위 안의 정수로 지정해 주세요.");
  const body = { keywords, start_year: +s, end_year: +e, provider, limit, use_api_key };
  if (provider === "openalex") {
    const est = await api("/api/collect/academic/estimate", { json: body });
    const msg = [`OpenAlex에 검색어 ${keywords.join(", ")} / ${s}~${e}년 조건을 전송합니다.`,
      `최대 ${fmt(est.requests)}회 요청 · 사용량 최대 $${est.usd.toFixed(3)} (${use_api_key ? "계정" : "익명"}).`,
      use_api_key ? "무료 예산을 소진하면 선불 잔액이 차감될 수 있습니다." : "익명 무료 한도에 도달하면 받은 결과까지 저장하고 중단합니다.",
      "상한·오류로 일부만 수집될 수 있습니다. 이 조건으로 수집합니까?"];
    if (!(await ui.confirm(msg.join("\n")))) return false;
    body.approved_usage = use_api_key;
  }
  await api("/api/collect/academic", { json: body });
  return true;
}

/* ── 보유데이터 ── */
const fileRow = (first) => `<div class="file_input_route"><input type="text" readonly aria-label="파일 경로">
  <label title="파일 선택"><i class="fas fa-folder-open"></i><input type="file" accept=".txt,.xlsx,.csv"></label>
  ${first ? `<button type="button" class="btn m_violet" data-addfile title="파일 추가"><i class="fas fa-plus"></i></button>
    <a class="btn light_grey" href="/api/upload/example" download><i class="fas fa-download"></i> 예시파일</a>`
    : `<button type="button" class="btn m_grey" data-delfile title="파일 삭제"><i class="fas fa-minus"></i></button>`}</div>`;

function dataPane() {
  return `<section class="boxcont tline"><h5>데이터업로드</h5><div class="boxcont_body">
      <div id="file_list">${fileRow(true)}</div>
      <p class="guide"><a class="btn light_grey" href="#/research-import">리뷰·커뮤니티 파일 컬럼 매핑 가져오기</a></p>
      <span class="guide"><b>txt, xlsx, csv</b> 파일만 업로드 가능합니다.<br>한 번에 최대 5개 파일까지 선택이 가능합니다.<br>※ 분리된 수집리스트로 등록</span>
      <div class="upload_guide">
        <p>스프레드시트 파일의 경우 지정된 <u><b>컬럼에 맞는 데이터를 업로드</b></u>하여 시계열 분석 등 추가적인 분석 기능을 활용할 수 있습니다.</p>
        <p>※ A컬럼 - 제목, B컬럼 - 본문, C컬럼 - 채널, D컬럼 - 날짜</p><p>※ 업 로드 파일 예시</p>
        <table class="sheet_ex"><thead><tr><th class="blank"></th><th class="c1">제목 컬럼</th><th class="c2">본문 컬럼</th><th class="c3">채널 컬럼</th><th class="c4">날짜 컬럼</th></tr>
          <tr><th class="corner"></th><th>A</th><th>B</th><th>C</th><th>D</th></tr></thead>
          <tbody><tr><th>1</th><td>제목</td><td>본문</td><td>채널</td><td>날짜</td></tr>
            <tr><th>2</th><td>디지털 웰빙 확산…</td><td>스마트폰 사용 시간을…</td><td>news</td><td>2026-01-31</td></tr>
            <tr><th>3</th><td>청소년 디지털 디톡스…</td><td>방학을 맞아 학교들이…</td><td>blog</td><td>2026-01-31</td></tr></tbody></table>
        <p>위의 양식에 맞지 않는 스프레드 시트 데이터의 경우 분석 대상 데이터는 <u><b>A컬럼에 입력</b></u>해주세요.</p>
        <p class="guide">※ txt 파일은 한 줄을 문서 하나로 읽습니다. TEXTOM에서 내려받은 정제 데이터 xlsx(정제데이터 컬럼)는 정제 버전 1로 함께 들어갑니다.</p>
        <p class="guide">※ 빅카인즈(bigkinds.or.kr) 뉴스 검색 결과 엑셀은 그대로 올리면 제목·본문·일자·URL 을 읽고, 채널은 빅카인즈(뉴스)로 들어갑니다.</p>
      </div></div></section>`;
}

function setupData(pane) {
  const list = $("#file_list", pane);
  pane.addEventListener("click", (e) => {
    if (e.target.closest("[data-addfile]")) {
      if (list.children.length >= MAX_WORDS) return ui.alert("최대 5개까지 등록 가능");
      list.insertAdjacentHTML("beforeend", fileRow(false));
    }
    if (e.target.closest("[data-delfile]")) e.target.closest(".file_input_route").remove();
  });
  pane.addEventListener("change", (e) => {
    if (e.target.type !== "file") return;
    const f = e.target.files[0], text = e.target.closest(".file_input_route").querySelector("input[type=text]");
    if (f && !/\.(xlsx|csv|txt)$/i.test(f.name)) {
      e.target.value = "";
      text.value = "";
      return ui.alert("xlsx,csv,txt 확장자 파일만 사용 가능합니다.");
    }
    text.value = f ? f.name : "";
  });
}

async function submitData(pane) {
  const files = $$("input[type=file]", pane).map((i) => i.files[0]).filter(Boolean);
  if (!files.length) return fail("데이터를 업로드 해주세요.");
  const failed = [];
  for (const file of files) {
    try {
      const fd = new FormData();
      fd.append("file", file);
      const up = await api("/api/upload", { method: "POST", body: fd });
      await api("/api/upload/import", { json: { upload_id: up.upload_id, name: file.name.replace(/\.(xlsx|csv|txt)$/i, "") } });
    } catch (e) {
      failed.push(`${file.name}: ${e.message}`);
    }
  }
  if (failed.length) {
    await ui.alert(failed.join("\n"));
    return failed.length < files.length;
  }
  return true;
}
