// 공용 도우미: DOM, API 호출, 알림, 작업(job) 대기, 모달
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
export function toast(msg, isErr = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = `toast show${isErr ? " err" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = "toast"), isErr ? 6000 : 3000);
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

export function openModal(title, html, onClose) {
  const m = $("#modal");
  $("#modal-title").textContent = title;
  $("#modal-body").innerHTML = html;
  m.hidden = false;
  const close = () => { m.hidden = true; $("#modal-body").innerHTML = ""; onClose?.(); };
  $$("[data-close]", m).forEach((b) => (b.onclick = close));
  m.onclick = (e) => e.target === m && close();
  return { body: $("#modal-body"), close };
}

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

export const ORIGIN_LABEL = { local: "포털/채널", upload: "보유데이터", textom: "TEXTOM", merge: "데이터 통합" };
export const SOURCE_LABEL = {
  naver: "네이버", daum: "다음", youtube: "YouTube", google: "구글", upload: "업로드",
  blog: "블로그", news: "뉴스", cafe: "카페", kin: "지식iN", web: "웹문서", video: "동영상", facebook: "페이스북",
};
export const sourceLabel = (s) => String(s).split(":").map((p) => SOURCE_LABEL[p] || p).join(" ");
