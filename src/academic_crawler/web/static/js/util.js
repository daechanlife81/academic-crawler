// 공용 도우미: DOM, API 호출, 알림(레이어 팝업), 작업(job) 대기, 새 창, 차트
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
export const fmt = (v) => (typeof v === "number" ? (Number.isInteger(v) ? v.toLocaleString() : v.toFixed(3)) : esc(v));
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
export const dsName = (name) => String(name ?? "").replace(/^"|"$/g, "");

export async function api(path, opts = {}) {
  const init = { ...opts };
  if (opts.json !== undefined) {
    init.method = init.method || "POST";
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(opts.json);
  }
  const res = await fetch(path, init);
  const body = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
  if (!res.ok) {
    const d = body?.detail;
    throw new Error(Array.isArray(d) ? d.map((x) => `${x.loc?.slice(-1)[0]}: ${x.msg}`).join(", ") : d || `HTTP ${res.status}`);
  }
  return body;
}

let toastTimer;
// 성공 안내는 화면 아래 짧은 알림, 오류는 TEXTOM 처럼 레이어 팝업으로 띄운다.
export function toast(msg, isErr = false) {
  if (isErr) return ui.alert(msg);
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast show";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = "toast"), 3000);
}

export async function withBusy(btn, fn) {
  if (btn) btn.disabled = true;
  try { return await fn(); } catch (e) { toast(e.message, true); } finally { if (btn) btn.disabled = false; }
}

// 작업이 끝날 때까지 2초마다 확인. onMessage 로 진행 메시지를 받는다.
export async function waitJob(jobId, onMessage = () => {}) {
  for (;;) {
    const job = await api(`/api/jobs/${jobId}`);
    if (job.state === "done") return job;
    if (job.state === "error") throw new Error(job.message);
    onMessage(job.message);
    await sleep(2000);
  }
}

/* ── 레이어 팝업 (TEXTOM .wrap_lpop): 여러 개를 겹쳐 열 수 있다 ── */
const layers = [];
export function layer({ title = "", html = "", buttons = [], wide = false, white = false, onClose } = {}) {
  const dim = document.createElement("div");
  dim.className = "lpop_dim";
  dim.innerHTML = `<div class="wrap_lpop${wide ? " wide" : ""}" role="dialog" aria-modal="true">
    <div class="lpop_head"><h6>${esc(title)}</h6><button class="lpop_x" data-x aria-label="닫기"><i class="fas fa-times"></i></button></div>
    <div class="pop_body${white ? " bg_white" : ""}">${html}</div>
    ${buttons.length ? `<div class="pop_foot">${buttons.map((b, i) => `<button class="btn ${b.cls || "grey"}" data-i="${i}">${esc(b.label)}</button>`).join("")}</div>` : ""}</div>`;
  document.body.append(dim);
  layers.push(dim);
  let resolve;
  const done = new Promise((r) => (resolve = r));
  const close = (value) => {
    if (!dim.isConnected) return;
    dim.remove();
    layers.splice(layers.indexOf(dim), 1);
    onClose?.();
    resolve(value);
  };
  $("[data-x]", dim).onclick = () => close(undefined);
  $$(".pop_foot button", dim).forEach((b) => (b.onclick = () => close(buttons[+b.dataset.i].value)));
  return { body: $(".pop_body", dim), close, done, el: dim };
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && layers.length) $("[data-x]", layers.at(-1)).click(); });

export const ui = {
  alert: (msg, title = "알림") => layer({ title, white: true, html: `<p class="pop_msg">${esc(msg)}</p>`, buttons: [{ label: "확인", cls: "mint", value: true }] }).done,
  confirm: (msg, title = "확인") => layer({ title, white: true, html: `<p class="pop_msg">${esc(msg)}</p>`,
    buttons: [{ label: "취소", cls: "grey", value: false }, { label: "확인", cls: "mint", value: true }] }).done.then(Boolean),
  prompt(msg, value = "", title = "입력") {
    const l = layer({ title, white: true, html: `<p class="pop_msg">${esc(msg)}</p><input class="pop_input" value="${esc(value)}" style="width:100%">`,
      buttons: [{ label: "취소", cls: "grey", value: null }, { label: "확인", cls: "mint", value: "ok" }] });
    const input = $(".pop_input", l.body);
    input.focus();
    input.select();
    input.addEventListener("keydown", (e) => e.key === "Enter" && $(".pop_foot .mint", l.el).click());
    return l.done.then((v) => (v === "ok" ? input.value : null));
  },
};

// 예전 호출부 호환: 제목 + 내용 팝업 (닫기 버튼만)
export function openModal(title, html, onClose) {
  const l = layer({ title, html, wide: true, white: true, onClose });
  return { body: l.body, close: () => l.close() };
}

/* ── 새 창 (TEXTOM 은 콘솔·키워드 정제·미리보기를 새 창으로 연다). 클릭 핸들러에서 바로 불러야 팝업 차단이 안 걸린다 ── */
export function openWin(route, params = {}, name = route, w = 1400, h = 900) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ""));
  const url = `${location.pathname}#/${route}${q.toString() ? "?" + q : ""}`;
  return window.open(url, `acrawl_${name}`, `width=${w},height=${h},left=80,top=40`);
}

// 새 창에서 저장한 뒤 원래 창 화면을 다시 그린다
export function refreshOpener() {
  try { window.opener?.dispatchEvent(new HashChangeEvent("hashchange")); } catch { /* 다른 출처면 무시 */ }
}

/* ── 차트: 만들 때 크기 변화를 지켜본다 (숨긴 탭·사이드바 접기 뒤에도 맞게) ── */
const chartResize = new ResizeObserver((es) => es.forEach((e) => window.echarts?.getInstanceByDom(e.target)?.resize()));
export function initChart(el) {
  const chart = echarts.init(el);
  chartResize.observe(el);
  return chart;
}
// 차트가 든 요소를 비우거나 떼기 전에 부른다. ECharts 는 dispose() 전까지 인스턴스를 쥐고 있어 innerHTML 로만 지우면 창을 닫을 때까지 샌다
export function disposeCharts(root) {
  for (const el of [root, ...$$(".chart", root)]) { window.echarts?.getInstanceByDom(el)?.dispose(); chartResize.unobserve(el); }
}

export const loadingHtml = (msg = "데이터를 불러오고 있습니다.") => `<div class="loading_area"><span class="spin"></span><p>${esc(msg)}</p></div>`;
export const emptyHtml = (msg) => `<div class="empty_area"><i class="fas fa-tasks"></i><p>${esc(msg)}</p></div>`;

export function downloadUrl(url) {
  const a = document.createElement("a");
  a.href = url;
  a.download = "";
  document.body.append(a);
  a.click();
  a.remove();
}

export function downloadCsv(filename, columns, rows) {
  const q = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const csv = "﻿" + [columns, ...rows].map((r) => r.map(q).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  a.click();
  URL.revokeObjectURL(url);
}

export const ORIGIN_LABEL = { local: "포털/채널", upload: "보유데이터", textom: "TEXTOM", merge: "데이터 통합", academic: "학술" };
export const fmtSize = (b) => (b >= 1048576 ? `${(b / 1048576).toFixed(2)} MB` : `${(b / 1024).toFixed(2)} KB`);
export const yymmdd = (iso) => String(iso || "").slice(2, 10).replace(/-/g, ".");
export const SOURCE_LABEL = {
  naver: "네이버", daum: "다음", youtube: "YouTube", google: "구글", bigkinds: "빅카인즈", upload: "업로드",
  comment: "댓글", review: "리뷰", community: "커뮤니티", kci: "KCI", openalex: "OpenAlex", article: "논문", work: "학술자료",
  blog: "블로그", news: "뉴스", cafe: "카페", kin: "지식iN", web: "웹문서", video: "동영상", facebook: "페이스북",
};
export const sourceLabel = (s) => String(s).split(":").map((p) => SOURCE_LABEL[p] || p).join(" ");
