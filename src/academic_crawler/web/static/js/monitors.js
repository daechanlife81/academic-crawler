// 저장 조건 → 사용량 승인 → 주기적 관측. 알림과 실행 원문은 로컬에 보관한다.
import { $, $$, api, esc, fmt, sourceLabel, toast, ui, layer } from "./util.js";
import { safeResearchUrl } from "./research.js";
import { pager } from "./datasets.js";

let poll;
export const leave = () => clearTimeout(poll);
const states = { done: "관측 완료", partial: "일부·범위 확인 필요", error: "실행 오류", interrupted: "중단 · 확인 필요", running: "실행 중" };
const utc = (s) => s ? `${s.replace("T", " ").slice(0, 19)} UTC` : "-";
const table = (heads, rows) => `<div class="research_table"><table class="tbl01"><thead><tr>${heads.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
  <tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("") || `<tr><td colspan="${heads.length}">기록이 없습니다.</td></tr>`}</tbody></table></div>`;
const sourceLink = (value) => { const u = safeResearchUrl(value); return u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">원문 링크</a>` : ""; };

export async function render(main, params) {
  const [sources, datasets] = await Promise.all([api("/api/sources"), api("/api/datasets")]);
  const freeSources = sources.filter((s) => !s.serper && !s.unavailable && !["kci:article", "openalex:work"].includes(s.id));
  const baseline = datasets.find((d) => d.id === params.ds), info = baseline?.info || {};
  let selected = params.id || "", runId = params.run || "", page = 1, runData = null, loading = false, drawSequence = 0;
  main.innerHTML = `<div class="research contents monitor_page"><section class="research_card"><h2>자동 모니터링</h2>
    <p>검색 조건을 저장하고 새로 발견한 문서·변경 문서를 확인합니다. 같은 원문이 검색에 없더라도 삭제로 판단하지 않습니다.</p>
    <p class="guide" data-scheduler>웹 서버가 실행 중일 때 일정을 확인합니다. 놓친 일정은 한 번으로 합칩니다. 모든 시각과 검색 기간은 UTC 기준입니다.</p>
    <details data-create-box ${params.ds ? "open" : ""}><summary>새 모니터링 조건 저장</summary><form data-create>
      <div class="research_controls"><label>이름 <input data-name required maxlength="200" value="${esc(baseline ? baseline.name + " 모니터링" : "")}"></label>
        <label class="research_grow">검색어 <input data-keyword required maxlength="300" value="${esc(info.keywords?.[0] || baseline?.name || "")}"></label>
        <label>자료 유형 <select data-kind><option value="portal">포털·채널</option><option value="academic">학술</option></select></label>
        <label data-provider-box hidden>제공처 <select data-provider><option value="openalex">OpenAlex (익명)</option><option value="kci">KCI</option></select></label></div>
      <fieldset data-sources><legend>무료 수집 채널 (최대 5개)</legend>${freeSources.map((s) => `<label class="monitor_source"><input type="checkbox" data-source="${esc(s.id)}" ${s.id === "google:news" ? "checked" : ""}> ${esc(sourceLabel(s.id))}${s.has_key ? "" : " (키 없음)"}</label>`).join("")}</fieldset>
      <div class="research_controls"><label>실행 간격 (시간) <input type="number" data-interval value="24" min="1" max="168" required></label>
        <label>검색할 최근 일수 <input type="number" data-lookback value="7" min="1" max="30" required></label>
        <label>출처별 최대 문서 <input type="number" data-limit value="100" min="1" max="1000" required></label>
        <label>새 발견 알림 기준 (건) <input type="number" data-threshold value="1" min="1" max="1000" required></label></div>
      <label>비교 기준 데이터셋 <select data-baseline><option value="">기준 없이 시작</option>${datasets.map((d) => `<option value="${esc(d.id)}" ${d.id === params.ds ? "selected" : ""}>${esc(d.name)}</option>`).join("")}</select></label>
      <p class="guide">무료 채널·익명 OpenAlex를 사용합니다. 정의는 일시정지 상태로 저장됩니다. 수정할 조건은 새 정의로 저장해 이전 실행 조건을 보존하세요.</p>
      <div class="research_controls"><button type="button" class="btn light_grey" data-preview-new>사용량 미리보기</button><button class="btn violet">일시정지 상태로 저장</button></div><div data-new-estimate></div>
    </form></details></section><section class="research_card"><h3>저장된 모니터링</h3><div data-list></div></section><div data-detail></div></div>`;
  const detail = $("[data-detail]", main), form = $("[data-create]", main);
  if (baseline?.origin === "academic") {
    $("[data-kind]", form).value = "academic";
    $("[data-provider]", form).value = info.provider || (baseline.channels["kci:article"] ? "kci" : "openalex");
  } else if (info.sources) {
    $$("[data-source]", form).forEach((el) => { el.checked = info.sources.includes(el.dataset.source); });
  }
  const changeKind = () => {
    const academic = $("[data-kind]", form).value === "academic";
    $("[data-provider-box]", form).hidden = !academic;
    $("[data-sources]", form).hidden = academic;
  };
  $("[data-kind]", form).onchange = changeKind;
  changeKind();
  const spec = () => ({ name: $("[data-name]", form).value.trim(), keyword: $("[data-keyword]", form).value.trim(),
    kind: $("[data-kind]", form).value, provider: $("[data-provider]", form).value,
    ...($("[data-kind]", form).value === "portal" ? { sources: $$("[data-source]:checked", form).map((i) => i.dataset.source) } : {}),
    interval_hours: +$("[data-interval]", form).value, lookback_days: +$("[data-lookback]", form).value,
    limit: +$("[data-limit]", form).value, alert_threshold: +$("[data-threshold]", form).value });
  const estimateHtml = (est) => `<p>기간 ${esc(est.window.start)} ~ ${esc(est.window.end)} UTC · 최대 ${fmt(est.calls_upper_bound)}회 요청 / 1회 실행 · 사용량 $${Number(est.usd).toFixed(3)}
    · 하루 최대 ${fmt(est.per_day_runs_upper_bound)}회 실행 · YouTube 검색 최대 ${fmt(est.youtube_searches)}회 / 실행</p><p class="guide">${esc(est.coverage_notice)}</p>`;
  $("[data-preview-new]", form).onclick = async () => {
    try { $("[data-new-estimate]", form).innerHTML = estimateHtml(await api("/api/monitors/estimate", { json: spec() })); }
    catch (e) { toast(e.message, true); }
  };
  form.onsubmit = async (e) => {
    e.preventDefault();
    try {
      const ds = $("[data-baseline]", form).value;
      const saved = await api("/api/monitors", { json: { ...spec(), ...(ds ? { baseline_dataset: ds } : {}) } });
      selected = saved.id; runId = ""; $("[data-create-box]", main).open = false;
      toast("일시정지 상태로 저장했습니다."); await refresh();
    } catch (err) { toast(err.message, true); }
  };

  const graph = (runs) => {
    const rows = runs.slice(0, 20).reverse(), max = Math.max(1, ...rows.map((r) => (r.stats?.new || 0) + (r.stats?.updated || 0)));
    return rows.length ? `<figure class="monitor_chart"><figcaption>실행별 새 발견·변경 문서 수 (최근 20회, 관측한 범위)</figcaption>
      <svg viewBox="0 0 800 ${rows.length * 32 + 12}" role="img" aria-label="보라색은 새 발견, 청록색은 변경 문서 수">
      ${rows.map((r, i) => { const n = r.stats?.new || 0, u = r.stats?.updated || 0, y = i * 32 + 20; return `<text x="0" y="${y}" font-size="12">${esc(utc(r.started).slice(0, 16))}</text>
        <rect x="165" y="${y - 12}" width="${n / max * 440}" height="16" fill="#7951a3"/><rect x="${165 + n / max * 440}" y="${y - 12}" width="${u / max * 440}" height="16" fill="#00a3ad"/>
        <text x="625" y="${y}" font-size="12">새 발견 ${n} · 변경 ${u}</text>`; }).join("")}</svg></figure>` : "";
  };

  const drawRun = async () => {
    if (!runId || !selected) return;
    const mid = selected, rid = runId, sequence = ++drawSequence;
    const data = await api(`/api/monitors/${mid}/runs/${rid}?page=${page}&size=25`);
    if (sequence !== drawSequence || mid !== selected || rid !== runId || !main.isConnected) return;
    runData = data;
    const box = $("[data-run]", detail);
    box.innerHTML = `<h4>실행 원문과 변화 · ${esc(states[data.status] || data.status)}</h4><p>${esc(utc(data.started))} · 새 발견 ${fmt(data.stats.new)} · 변경 ${fmt(data.stats.updated)} · 변함없음 ${fmt(data.stats.unchanged)}</p>
      <p class="guide">${esc(data.collection?.scope || "제한된 검색 반환 범위의 관측입니다.")}</p>
      ${table(["출처", "관측 수", "범위", "사유"], (data.collection?.channels || []).map((c) => [esc(sourceLabel(c.source)), fmt(c.returned), c.complete === true ? "전체 결과 확인" : c.complete === false ? "일부 결과" : "전수 여부 알 수 없음", esc(c.reason || "-")]))}
      <div class="research_controls"><a class="btn light_grey" href="/api/monitors/${mid}/runs/${rid}/export" download>원문·조건 JSON 내보내기</a>
        ${data.dataset ? `<a class="btn light_grey" href="#/collects?ds=${esc(data.dataset)}">새 발견·변경 데이터셋</a><a class="btn light_grey" href="#/research?ds=${esc(data.dataset)}">연구·근거</a>` : ""}
        ${data.alert && !data.acknowledged ? '<button class="btn mint" data-ack>알림 읽음 처리</button>' : ""}</div>
      ${table(["구분", "출처", "제목", "근거"], data.changes.map((c, i) => [c.kind === "new" ? "새 발견" : "변경", esc(sourceLabel(c.document.source)), esc(c.document.title || "제목 없음"), `<button class="btn line sm" data-evidence="${i}">원문 보기</button>`]))}<div data-changes-pager></div>`;
    pager($("[data-changes-pager]", box), page, Math.ceil(data.total_changes / 25), (p) => { page = p; drawRun().catch((e) => toast(e.message, true)); });
    $("[data-ack]", box)?.addEventListener("click", async () => {
      try { await api(`/api/monitors/${mid}/runs/${rid}/ack`, { json: {} }); await refresh(); }
      catch (e) { toast(e.message, true); }
    });
  };
  detail.addEventListener("click", (e) => {
    const b = e.target.closest("[data-evidence]");
    if (!b || !runData) return;
    const change = runData.changes[+b.dataset.evidence], d = change.document;
    layer({ title: change.kind === "new" ? "새로 발견한 원문" : "변경된 원문", wide: true, white: true,
      html: `<h3>${esc(d.title || "제목 없음")}</h3><p>${esc(sourceLabel(d.source))} · ${esc(d.date || "날짜 미제공")} ${sourceLink(d.url)}</p>
        ${d.source === "kci:article" ? '<p class="guide">KCI 날짜는 월·연도에서 추정된 값일 수 있습니다.</p>' : ""}<p class="academic_original">${esc(d.content || "본문·초록 미제공")}</p>
        <details><summary>식별과 출처 메타데이터</summary><pre class="academic_original">${esc(JSON.stringify({ identity: change.identity,
          previous_fingerprint: change.previous_fingerprint, doi: d.doi, openalex_id: d.openalex_id, platform_id: d.platform_id, provenance: d.provenance }, null, 2))}</pre></details>` });
  });

  const showDetail = async () => {
    if (!selected) { detail.innerHTML = ""; return; }
    const mid = selected;
    const [meta, history] = await Promise.all([api(`/api/monitors/${mid}`), api(`/api/monitors/${mid}/runs`)]);
    if (mid !== selected || !main.isConnected) return;
    if (!history.runs.some((r) => r.id === runId)) { runId = history.runs[0]?.id || ""; page = 1; }
    detail.innerHTML = `<section class="research_card"><h3>${esc(meta.config.name)}</h3><p>검색어 ${esc(meta.config.keyword)} · ${meta.config.kind === "academic" ? esc(meta.config.provider) : esc(meta.config.sources.map(sourceLabel).join(", "))}
      · ${meta.config.interval_hours}시간마다 최근 ${meta.config.lookback_days}일 관측 · 출처별 최대 ${fmt(meta.config.limit)}건</p>
      <p>${meta.enabled ? "활성" : "일시정지"}${meta.active_run ? " · 실행 중" : ""} · 다음 확인 ${esc(utc(meta.next_run))}</p>
      <div class="research_controls"><button class="btn light_grey" data-estimate>조건·사용량 확인</button><button class="btn violet" data-toggle>${meta.enabled ? "자동 실행 일시정지" : "자동 실행 활성화"}</button>
        <button class="btn mint" data-run-now ${meta.active_run ? "disabled" : ""}>한 번 수집</button><span data-job-status role="status"></span></div><div data-estimate-box></div>
      <p class="guide">서버 종료·절전 중에는 실행하지 않습니다. 중단된 실행을 발견하면 기록을 남기고 일시정지합니다. 진행 중에 일시정지해도 이미 시작한 수집은 결과를 저장합니다.</p>
      ${graph(history.runs)}<h4>실행 이력</h4>${table(["시작 UTC", "상태", "새 발견", "변경", "알림", "보기"], history.runs.map((r) => [esc(utc(r.started)), esc(states[r.status] || r.status), fmt(r.stats?.new || 0), fmt(r.stats?.updated || 0), r.alert && !r.acknowledged ? "읽지 않음" : "-", `<button class="btn line sm" data-history="${esc(r.id)}">실행 보기</button>`]))}<div data-run></div></section>`;
    $("[data-estimate]", detail).onclick = async () => {
      try { $("[data-estimate-box]", detail).innerHTML = estimateHtml(await api(`/api/monitors/${mid}/estimate`, { json: {} })); }
      catch (e) { toast(e.message, true); }
    };
    const approve = async (recurring) => {
      const est = await api(`/api/monitors/${mid}/estimate`, { json: {} });
      $("[data-estimate-box]", detail).innerHTML = estimateHtml(est);
      const msg = [`검색어: ${meta.config.keyword}`, `검색 기간: ${est.window.start} ~ ${est.window.end} UTC (최근 ${meta.config.lookback_days}일)`,
        `최대 ${fmt(est.calls_upper_bound)}회 요청 · 사용량 $${Number(est.usd).toFixed(3)} / 실행`,
        recurring ? `${meta.config.interval_hours}시간 간격 · 하루 최대 ${est.per_day_runs_upper_bound}회, 웹 서버 실행 중 반복합니다.` : "지금 한 번 실행합니다.",
        "무료 API 쿼터가 소모됩니다. 검색 상한·제공 범위 때문에 일부 자료만 관측할 수 있습니다.", "위 조건으로 수집을 승인합니까?"];
      return (await ui.confirm(msg.join("\n"))) ? est : null;
    };
    $("[data-toggle]", detail).onclick = async () => {
      try {
        const est = meta.enabled ? null : await approve(true);
        if (!meta.enabled && !est) return;
        await api(`/api/monitors/${mid}/enabled`, { json: { enabled: !meta.enabled, approved: !!est, config_hash: est?.config_hash || "" } }); await refresh();
      } catch (e) { toast(e.message, true); }
    };
    $("[data-run-now]", detail).onclick = async () => {
      try {
        const est = await approve(false); if (!est) return;
        const started = await api(`/api/monitors/${mid}/run`, { json: { approved: true, input_hash: est.input_hash } });
        $("[data-run-now]", detail).disabled = true; $("[data-job-status]", detail).textContent = "수집 중…";
        const follow = async () => {
          if (!main.isConnected) return;
          const job = await api(`/api/jobs/${started.job_id}`);
          if (job.state === "running") { setTimeout(() => follow().catch((e) => toast(e.message, true)), 1000); return; }
          if (job.state === "error") toast(job.message, true);
          else if (selected === mid) { runId = job.result.run_id; page = 1; }
          await refresh();
        };
        await follow();
      } catch (e) { toast(e.message, true); }
    };
    $$("[data-history]", detail).forEach((b) => { b.onclick = () => { runId = b.dataset.history; page = 1; drawRun().catch((e) => toast(e.message, true)); }; });
    if (runId) await drawRun();
  };
  async function refresh() {
    if (loading || !main.isConnected) return;
    loading = true; clearTimeout(poll);
    try {
      const data = await api("/api/monitors");
      $("[data-scheduler]", main).textContent = `${data.scheduler.running ? "웹 일정 확인 중" : "웹 일정 확인기 미실행 (웹 서버 또는 CLI tick 필요)"}. ${data.scheduler.notice} 시각은 UTC 기준입니다.`;
      if (!data.monitors.some((m) => m.id === selected)) selected = data.monitors[0]?.id || "";
      $("[data-list]", main).innerHTML = table(["이름", "상태", "다음 확인 UTC", "읽지 않은 알림", "보기"], data.monitors.map((m) => [esc(m.config.name), m.active_run ? "실행 중" : m.enabled ? "활성" : "일시정지", esc(utc(m.next_run)), fmt(m.unread_alerts || 0), `<button class="btn line sm" data-select="${esc(m.id)}">조건·이력 보기</button>`]));
      $$("[data-select]", main).forEach((b) => { b.onclick = () => { selected = b.dataset.select; runId = ""; page = 1; showDetail().catch((e) => toast(e.message, true)); }; });
      await showDetail();
    } catch (e) { toast(e.message, true); }
    finally { loading = false; if (main.isConnected) poll = setTimeout(refresh, 15000); }
  }
  await refresh();
}
