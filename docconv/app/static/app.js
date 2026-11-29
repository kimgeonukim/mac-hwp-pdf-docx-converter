"use strict";
const TOKEN = document.body.dataset.token;
const $ = (id) => document.getElementById(id);
const doc = $("doc"), page = $("page"), msg = $("msg"), status = $("status");
let sid = null, srcName = "";

// ---------- 서버 통신 ----------
async function api(path, body) {
  const r = await fetch(path, {
    method: "POST", headers: { "Content-Type": "application/json", "X-Token": TOKEN },
    body: JSON.stringify(body),
  });
  const j = await r.json().catch(() => ({ error: "응답을 읽을 수 없습니다" }));
  if (!r.ok) throw new Error(j.error || "오류가 발생했습니다");
  return j;
}
function say(text, kind) { msg.textContent = text; status.className = kind || ""; }

// 네이티브 앱(pywebview)이면 파일 대화상자를, 브라우저면 경로 입력창을 쓴다.
const native = () => window.pywebview && window.pywebview.api;
async function pickOpen() {
  if (native()) return await window.pywebview.api.pick_open();
  return prompt("열 파일의 전체 경로 (.hwp .hwpx .docx .pdf)");
}
async function pickSave(name, ext) {
  if (native()) return await window.pywebview.api.pick_save(name, ext);
  return prompt("저장할 전체 경로", `/tmp/${name}`);
}

// ---------- 문서 열기 ----------
async function openPath(path) {
  if (!path) return;
  say("여는 중…");
  try {
    const j = await api("/api/open", { path });
    sid = j.sid; srcName = j.name;
    const p = j.page;
    page.hidden = false; $("empty").hidden = true;
    page.style.width = p.width + "pt";
    page.style.padding = `${p.top}pt ${p.right}pt ${p.bottom}pt ${p.left}pt`;
    doc.innerHTML = j.html;
    const h = $("hdr"), f = $("ftr");
    if (h) { h.dataset.label = "머리말"; h.style.minHeight = p.header + "pt"; }
    if (f) { f.dataset.label = "꼬리말"; f.style.minHeight = p.footer + "pt"; }
    $("body").style.minHeight = Math.max(200, p.height - p.top - p.bottom - p.header - p.footer) + "pt";
    $("docname").textContent = j.name;
    $("btn-export").disabled = false;
    document.title = j.name + " — DocConv";
    say(`열었습니다: ${j.name}`, "ok");
    canvasTop();
  } catch (e) { say(e.message, "err"); }
}
const canvasTop = () => { $("canvas").scrollTop = 0; };

// ---------- 내보내기 ----------
async function exportAs(fmt) {
  if (!sid) return;
  const stem = srcName.replace(/\.[^.]+$/, "");
  const path = await pickSave(`${stem}.${fmt}`, fmt);
  if (!path) return;
  say("내보내는 중…");
  try {
    const j = await api("/api/export", { sid, html: doc.innerHTML, path });
    say(`저장했습니다: ${j.path} (${Math.round(j.bytes / 1024)}KB)`, "ok");
  } catch (e) { say(e.message, "err"); }
}

// ---------- 서식 ----------
// 크기/색 입력칸을 누르면 편집기가 포커스를 잃어 선택 영역이 풀린다. 마지막 선택을 기억했다가 되돌린다.
let lastRange = null;
function restoreSelection() {
  if (!lastRange) return;
  doc.focus();
  const s = window.getSelection();
  s.removeAllRanges();
  s.addRange(lastRange);
}
function exec(cmd, value) { document.execCommand(cmd, false, value); doc.focus(); refreshState(); }
function applySize(pt) {
  if (!(pt > 0)) return;
  restoreSelection();
  document.execCommand("fontSize", false, "7");  // 7단계 크기만 되므로 임시로 표시한 뒤 실제 크기로 바꾼다
  doc.querySelectorAll('font[size="7"], span[style*="xxx-large"], span[style*="x-xxx-large"]').forEach((el) => {
    const span = el.tagName === "FONT" ? document.createElement("span") : el;
    if (el.tagName === "FONT") {
      while (el.firstChild) span.appendChild(el.firstChild);
      el.replaceWith(span);
    }
    span.style.fontSize = pt + "pt";
    // 안쪽에 남은 임시 크기를 정리한다
    span.querySelectorAll("[style*='font-size']").forEach((c) => { c.style.fontSize = ""; });
  });
  refreshState();
}
function refreshState() {
  document.querySelectorAll("[data-cmd]").forEach((b) => {
    const c = b.dataset.cmd;
    if (["bold", "italic", "underline"].includes(c)) {
      let on = false; try { on = document.queryCommandState(c); } catch (e) {}
      b.classList.toggle("active", on);
    }
  });
  const sel = window.getSelection();
  if (sel && sel.anchorNode && doc.contains(sel.anchorNode)) {
    const el = sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement;
    if (el) {
      const px = parseFloat(getComputedStyle(el).fontSize);
      if (px) $("size").value = Math.round(px * 0.75 * 2) / 2;
    }
  }
}

// ---------- 이벤트 ----------
document.addEventListener("DOMContentLoaded", () => {
  try { document.execCommand("styleWithCSS", false, true); document.execCommand("defaultParagraphSeparator", false, "p"); } catch (e) {}
});
$("btn-open").onclick = $("btn-open2").onclick = async () => openPath(await pickOpen());
$("btn-export").onclick = (e) => { e.stopPropagation(); const m = $("export-menu"); m.hidden = !m.hidden; };
document.addEventListener("click", () => { $("export-menu").hidden = true; });
$("export-menu").querySelectorAll("button").forEach((b) => { b.onclick = () => exportAs(b.dataset.fmt); });
// 툴바 버튼은 눌러도 편집기의 선택 영역이 풀리지 않게 한다
$("toolbar").addEventListener("mousedown", (e) => {
  if (e.target.closest("button, label.color")) e.preventDefault();
});
document.querySelectorAll("[data-cmd]").forEach((b) => { b.onclick = () => exec(b.dataset.cmd); });
$("size").addEventListener("change", (e) => { applySize(parseFloat(e.target.value)); doc.focus(); });
$("color").addEventListener("input", (e) => { restoreSelection(); exec("foreColor", e.target.value); });
$("zoom").onchange = (e) => { page.style.zoom = e.target.value; };
document.addEventListener("selectionchange", () => {
  const s = window.getSelection();
  if (s.rangeCount && doc.contains(s.anchorNode)) lastRange = s.getRangeAt(0).cloneRange();
  refreshState();
});
// 붙여넣기는 글자만: 다른 문서의 서식이 섞여 들어와 문서가 망가지는 것을 막는다
doc.addEventListener("paste", (e) => {
  e.preventDefault();
  const t = (e.clipboardData || window.clipboardData).getData("text/plain");
  document.execCommand("insertText", false, t);
});
document.addEventListener("keydown", async (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "o") { e.preventDefault(); openPath(await pickOpen()); }
});
// 시작할 때 지정한 파일이 있으면 바로 연다 (실행할 때 파일을 넘긴 경우)
if (document.body.dataset.startup) openPath(document.body.dataset.startup);
