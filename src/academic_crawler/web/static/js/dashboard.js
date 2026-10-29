// 대시보드 (TEXTOM /dashboard): 수집·정제 현황, 최근 수집리스트·정제리스트 5개.
// TEXTOM 의 용량 카드·공지사항 자리(상용 요소)에는 TEXTOM 계정·사용자사전 카드를 둔다.
import { $, api, esc, yymmdd, loadingHtml } from "./util.js";
import { go } from "./app.js";
import { groupsOf } from "./cleans.js";

const TYPE = { local: "포털/SNS", textom: "포털/SNS", merge: "포털/SNS", academic: "학술", upload: "보유데이터" };
const MONTH = 30 * 864e5;

export async function render(main) {
  main.innerHTML = `<div class="dashboard">
    <div class="col">
      <section class="box status_area">
        <div class="box_top"><h2>수집 · 정제 현황</h2><em class="sub">최근1개월 기준</em><span class="right">(<b>진행 완료</b> / 진행 중)</span></div>
        <ul id="stat">${loadingHtml()}</ul>
      </section>
      <section class="box">
        <div class="box_top"><h2>수집리스트</h2><em class="sub">등록된 최근 5개의 수집리스트만 보입니다.</em>
          <span class="right"><a class="btn viewmr" href="#/collects">더보기 <i class="fas fa-angle-right"></i></a></span></div>
        <div class="pd24"><table class="tbl02"><thead><tr><th>데이터명</th><th>수집유형</th><th>수집상태</th><th>수집일시</th></tr></thead>
          <tbody id="recent_collect"><tr><td colspan="4">${loadingHtml()}</td></tr></tbody></table></div>
      </section>
      <section class="box">
        <div class="box_top"><h2>정제리스트</h2><em class="sub">등록된 최근 5개의 정제리스트만 보입니다.</em>
          <span class="right"><a class="btn viewmr" href="#/cleans">더보기 <i class="fas fa-angle-right"></i></a></span></div>
        <div class="pd24"><table class="tbl02"><thead><tr><th>데이터명</th><th>버전</th><th>변경단어</th><th>정제상태</th><th>정제일시</th></tr></thead>
          <tbody id="recent_clean"><tr><td colspan="5">${loadingHtml()}</td></tr></tbody></table></div>
      </section>
    </div>
    <div class="col">
      <section class="box info_card">
        <div class="box_top"><h2>자동 모니터링</h2><span class="right"><a class="btn viewmr" href="#/monitors">바로가기 <i class="fas fa-angle-right"></i></a></span></div>
        <div class="pd24"><i class="fas fa-bell"></i><dl><dt>저장 조건 · 새 발견 알림</dt><dd id="monitor_state">확인 중…</dd></dl></div>
      </section>
      <section class="box info_card" id="textom_card" hidden>
        <div class="box_top"><h2>TEXTOM 계정</h2><span class="right"><a class="btn viewmr" href="#/textom">바로가기 <i class="fas fa-angle-right"></i></a></span></div>
        <div class="pd24"><i class="fas fa-exchange-alt"></i><dl><dt>연결 상태</dt><dd id="textom_state">확인 중…</dd></dl></div>
      </section>
      <section class="box info_card">
        <div class="box_top"><h2>사용자사전</h2><span class="right"><a class="btn viewmr" href="#/dict">바로가기 <i class="fas fa-angle-right"></i></a></span></div>
        <div class="pd24"><i class="fas fa-book-open"></i><dl><dt>사전 그룹</dt><dd id="dict_state">-</dd></dl></div>
      </section>
    </div>
  </div>`;
  const [all, jobs, groups] = await Promise.all([api("/api/datasets"), api("/api/jobs"), api("/api/dict").catch(() => [])]);
  const recent = (iso) => Date.now() - new Date(iso).getTime() < MONTH;
  const running = (kind) => jobs.filter((j) => j.kind === kind && j.state === "running");
  const count = (origins, kind) => {
    const done = all.filter((m) => origins.includes(m.origin) && recent(m.created)).length;
    return [done, done + (kind ? running(kind).length : 0)];
  };
  const cleanGroups = all.flatMap(groupsOf);  // 정제리스트 한 줄 = 전처리 한 번
  const refined = cleanGroups.filter((g) => recent(g.created)).length;
  const stats = [
    ["upload", "fas fa-book", "포털 데이터", count(["local", "textom", "merge"], "collect"), "collects"],
    ["collect", "fas fa-archive", "학술 데이터", count(["academic"], "academic"), "collects"],
    ["refine", "fas fa-sitemap", "보유 데이터", count(["upload"]), "collects"],
    ["analysis", "fas fa-chart-line", "정제 리스트", [refined, refined + running("refine").length], "cleans"],
  ];
  $("#stat", main).innerHTML = stats.map(([cls, ico, label, [done, total], to]) => `<li class="${cls}" data-go="${to}">
    <i class="${ico}"></i><span><strong><em>${done}</em> / ${total}</strong><b>${label}</b></span></li>`).join("");
  $("#stat", main).onclick = (e) => { const li = e.target.closest("li[data-go]"); if (li) go(li.dataset.go); };

  const ing = (label) => `<span class="badge-ing">${label} <i class="fas fa-spinner fa-spin"></i></span>`;
  const collectRows = [
    ...jobs.filter((j) => (j.kind === "collect" || j.kind === "academic") && j.state === "running").map((j) => `<tr><td>${esc(j.title)}</td>
      <td>${j.kind === "academic" ? "학술" : "포털/SNS"}</td><td>${ing("수집중")}</td><td>${yymmdd(j.created)}</td></tr>`),
    ...all.map((m) => `<tr><td>${esc(m.name)}</td><td>${TYPE[m.origin] || "-"}</td><td><span class="badge-done">수집완료</span></td><td>${yymmdd(m.created)}</td></tr>`),
  ].slice(0, 5);
  $("#recent_collect", main).innerHTML = collectRows.join("") || `<tr><td colspan="4" class="no_list">수집하신 이력이 없습니다.</td></tr>`;

  const cleanRows = [
    ...running("refine").map((j) => `<tr><td>${esc(j.title.replace(/^전처리_/, ""))}</td><td>-</td><td>-</td><td>${ing("진행중")}</td><td>${yymmdd(j.created)}</td></tr>`),
    ...cleanGroups.sort((a, b) => (b.created > a.created ? 1 : -1)).map((g) => `<tr><td>${esc(g.name)}</td><td>${g.versions.length}</td>
      <td>${(g.versions.at(-1).changes || []).length}개</td><td><span class="badge-done">진행완료</span></td><td>${yymmdd(g.updated)}</td></tr>`),
  ].slice(0, 5);
  $("#recent_clean", main).innerHTML = cleanRows.join("") || `<tr><td colspan="5" class="no_list">데이터가 존재하지 않습니다.</td></tr>`;

  $("#dict_state", main).textContent = groups.length ? `${groups.length}개 · 단어 ${groups.reduce((s, g) => s + g.count, 0).toLocaleString()}개` : "없음";
  api("/api/monitors").then((data) => {
    const active = data.monitors.filter((m) => m.enabled).length;
    const unread = data.monitors.reduce((n, m) => n + (m.unread_alerts || 0), 0);
    $("#monitor_state", main).textContent = `${data.monitors.length}개 저장 · ${active}개 활성 · 읽지 않은 알림 ${unread}개`;
  }, () => { $("#monitor_state", main).textContent = "모니터링 상태를 확인하지 못했습니다."; });
  fetch("/api/textom/session").then(async (res) => {
    if (res.status === 404) return; // ACRAWL_TEXTOM 이 꺼져 있으면 카드를 숨긴 채로 둔다
    $("#textom_card", main).hidden = false;
    $("#textom_state", main).textContent = res.ok ? `${(await res.json()).user_id} 연결됨`
      : "미연결 (Chrome 에서 TEXTOM 에 로그인하면 연결됩니다)";
  }, () => {});
}
