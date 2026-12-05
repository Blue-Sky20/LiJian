/* 理笺 LiJian · 前端交互与 PyWebView 通信 */
"use strict";

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

const SOURCE_LABEL = {
  crossref: "Crossref", arxiv: "arXiv", layout: "版面解析",
  metadata: "元数据", llm: "大模型", filename: "文件名", manual: "已手动编辑",
};

const state = {
  items: new Map(),   // id -> item
  order: [],          // id 列表
  seq: 0,
  mode: "folder",
  config: null,
  pending: [],        // 待识别队列
  activeExtracts: 0,
  conflictIds: [],
};

const api = () => (window.pywebview && window.pywebview.api) || null;

/* ============================================================ 初始化 */
window.addEventListener("pywebviewready", init);

async function init() {
  try {
    state.config = await api().get_config();
  } catch (e) {
    state.config = { output_dir: "", mode: "folder", template: "{title}", gen_notes: false, llm: {} };
  }
  state.mode = state.config.mode || "folder";
  bindUI();
  syncModeUI();
  renderOutdir();
  fillSettings();
}

function bindUI() {
  const dz = $("#dropzone");
  dz.addEventListener("click", pickFiles);
  dz.addEventListener("keydown", e => { if (e.key === "Enter") pickFiles(); });

  // 浏览器层兜底：阻止默认行为（真实路径由 Python 原生 drop 事件提供）
  document.addEventListener("dragover", e => {
    e.preventDefault();
    dz.classList.add("dragover");
  });
  document.addEventListener("dragleave", e => {
    if (e.relatedTarget === null) dz.classList.remove("dragover");
  });
  document.addEventListener("drop", e => {
    e.preventDefault();
    dz.classList.remove("dragover");
  });

  $("#mode-capsule").addEventListener("click", e => {
    const btn = e.target.closest(".cap");
    if (!btn) return;
    state.mode = btn.dataset.mode;
    state.config.mode = state.mode;
    api() && api().save_config({ mode: state.mode });
    syncModeUI();
    refreshPreviews();
  });

  $("#btn-exec").addEventListener("click", e => { inkRipple(e); execute("ask"); });
  $("#btn-target").addEventListener("click", pickOutdir);
  $("#btn-settings").addEventListener("click", () => openDrawer("settings"));
  $("#btn-history").addEventListener("click", () => { openDrawer("history"); loadHistory(); });
  $("#btn-clear-done").addEventListener("click", clearDone);

  $("#btn-conflict-skip").addEventListener("click", () => execute("skip", state.conflictIds));
  $("#btn-conflict-suffix").addEventListener("click", () => execute("suffix", state.conflictIds));

  $$("[data-close]").forEach(b => b.addEventListener("click", closeDrawers));
  $("#mask").addEventListener("click", closeDrawers);

  $("#btn-pick-outdir").addEventListener("click", pickOutdir);
  $("#btn-clear-outdir").addEventListener("click", () => {
    state.config.output_dir = "";
    saveSettings(); renderOutdir(); refreshPreviews();
    $("#cfg-outdir").value = "";
  });
  $("#btn-save-cfg").addEventListener("click", saveSettingsFromForm);
  $("#btn-undo-last").addEventListener("click", () => undo(null));
}

/* ============================================================ 文件导入 */
async function pickFiles() {
  if (!api()) return toast("请在桌面应用窗口中运行", true);
  const paths = await api().pick_files();
  if (paths && paths.length) addPaths(paths);
}

window.__onNativeDrop = function (paths) {
  $("#dropzone").classList.remove("dragover");
  if (paths && paths.length) addPaths(paths);
};

async function addPaths(paths) {
  let added = 0;
  for (const path of paths) {
    const info = await api().file_info(path);
    if (!info.ok) { toast(`无法读取：${path}`, true); continue; }
    const dup = state.order.some(id => state.items.get(id).hash === info.hash);
    if (dup) { toast(`「${info.name}」与列表中文件内容相同，已略过`, true); continue; }
    const item = {
      id: ++state.seq,
      path: info.path, fileName: info.name, size: info.size, hash: info.hash,
      status: "extracting", title: "", edited: null,
      source: null, year: null, doi: null, arxiv: null,
      message: "", newPath: "",
    };
    state.items.set(item.id, item);
    state.order.push(item.id);
    renderItem(item);
    state.pending.push(item);
    added++;
  }
  if (added) {
    $("#dropzone").classList.add("hidden");
    $("#workspace").classList.remove("hidden");
    pump();
    updateBar();
  }
}

function pump() {
  while (state.pending.length && state.activeExtracts < 3) {
    const item = state.pending.shift();
    state.activeExtracts++;
    api().extract(item.path, false)
      .then(res => {
        if (res.ok) {
          item.title = res.title || "";
          item.source = res.source;
          item.year = res.year; item.doi = res.doi; item.arxiv = res.arxiv;
          item.status = "ready";
        } else {
          item.status = "error";
          item.message = res.error || "识别失败";
        }
      })
      .catch(e => { item.status = "error"; item.message = String(e); })
      .finally(() => {
        state.activeExtracts--;
        renderItem(item);
        updateBar();
        pump();
      });
  }
}

/* ============================================================ 预览与清洗（与后端一致的轻量镜像） */
function sanitizeJs(t) {
  t = String(t || "")
    .replace(/[:：]{2,}/g, ":")
    .replace(/[:：]/g, " - ")
    .replace(/[\\/:*?"<>|]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (t.length > 150) {
    let cut = t.slice(0, 150);
    const sp = cut.lastIndexOf(" ");
    if (sp > 90) cut = cut.slice(0, sp);
    t = cut;
  }
  t = t.replace(/^[ .]+/, "").replace(/[ .\-–—]+$/, "");
  return t || "untitled";
}

function dirOf(p) {
  const i = Math.max(p.lastIndexOf("\\"), p.lastIndexOf("/"));
  return i > 0 ? p.slice(0, i) : p;
}

function displayName(item) {
  let t = item.edited || item.title || "untitled";
  if (state.config.template === "year_title" && item.year) t = `[${item.year}] ${t}`;
  return sanitizeJs(t);
}

function previewOf(item) {
  const name = displayName(item);
  if (state.mode === "rename") return dirOf(item.path) + "\\" + name + ".pdf";
  const base = state.config.output_dir || dirOf(item.path);
  return base + "\\" + name + "\\" + name + ".pdf";
}

function refreshPreviews() {
  state.order.forEach(id => {
    const it = state.items.get(id);
    if (it && it.status !== "done") renderItem(it);
  });
}

/* ============================================================ 渲染 */
function badgeHtml(item) {
  if (item.edited) return `<span class="badge manual">${SOURCE_LABEL.manual}</span>`;
  const s = item.source || "";
  return s ? `<span class="badge ${s}">${SOURCE_LABEL[s] || s}</span>` : "";
}

function statusHtml(item) {
  switch (item.status) {
    case "extracting": return `<div class="statusline breathing">识别中……</div>`;
    case "ready": return "";
    case "conflict": return `<div class="statusline warn">目标已存在，等待处理</div>`;
    case "skipped": return `<div class="statusline warn">${esc(item.message || "已跳过")}</div>`;
    case "done": return `<div class="statusline ok">${esc(item.message || "已完成")}</div>`;
    case "error": return `<div class="statusline err">${esc(item.message || "出错")}</div>`;
    default: return "";
  }
}

function renderItem(item) {
  let li = $(`li.card[data-id="${item.id}"]`);
  if (!li) {
    li = document.createElement("li");
    li.className = "card";
    li.dataset.id = item.id;
    $("#queue").appendChild(li);
  }
  li.classList.toggle("done", item.status === "done");
  li.classList.toggle("extracting", item.status === "extracting");

  const titleText = item.status === "extracting"
    ? item.fileName : (item.edited || item.title || item.fileName);

  li.innerHTML = `
    <div class="card-main">
      <div class="title-row">
        <div class="title" title="点击编辑">${esc(titleText)}</div>
        ${badgeHtml(item)}
      </div>
      <div class="meta-row">
        <span class="orig">${esc(item.fileName)}</span>
        ${item.status !== "extracting" && item.status !== "error"
          ? `<span class="arrow">→</span><span class="dest">${esc(previewOf(item))}</span>` : ""}
      </div>
      ${statusHtml(item)}
    </div>
    <div class="card-ops">
      <button class="opbtn re" title="重新识别">重析</button>
      <button class="opbtn rm" title="从列表移除">移去</button>
    </div>`;

  const titleEl = $(".title", li);
  titleEl.addEventListener("click", () => startEdit(item, titleEl));
  $(".re", li).addEventListener("click", () => reextract(item));
  $(".rm", li).addEventListener("click", () => removeItem(item.id));
}

function startEdit(item, el) {
  if (item.status === "extracting" || el.isContentEditable) return;
  el.contentEditable = "true";
  el.focus();
  const range = document.createRange();
  range.selectNodeContents(el);
  const sel = getSelection();
  sel.removeAllRanges(); sel.addRange(range);

  const commit = () => {
    el.contentEditable = "false";
    const v = el.textContent.trim();
    if (v && v !== (item.edited || item.title)) {
      item.edited = v;
      if (item.status === "conflict" || item.status === "skipped") item.status = "ready";
    }
    renderItem(item);
    updateBar();
  };
  el.addEventListener("blur", commit, { once: true });
  el.addEventListener("keydown", function onKey(e) {
    if (e.key === "Enter") { e.preventDefault(); el.blur(); }
    if (e.key === "Escape") { el.textContent = item.edited || item.title; el.blur(); }
  });
}

async function reextract(item) {
  item.status = "extracting";
  renderItem(item); updateBar();
  try {
    const res = await api().extract(item.path, true);
    if (res.ok) {
      item.title = res.title || "";
      item.source = res.source;
      item.year = res.year; item.doi = res.doi; item.arxiv = res.arxiv;
      item.edited = null;
      item.status = "ready";
      item.message = "";
    } else {
      item.status = "error";
      item.message = res.error || "识别失败";
    }
  } catch (e) {
    item.status = "error";
    item.message = String(e);
  }
  renderItem(item); updateBar();
}

function removeItem(id) {
  const li = $(`li.card[data-id="${id}"]`);
  if (li) li.remove();
  state.items.delete(id);
  state.order = state.order.filter(x => x !== id);
  state.pending = state.pending.filter(it => it.id !== id);
  if (!state.order.length) {
    $("#workspace").classList.add("hidden");
    $("#dropzone").classList.remove("hidden");
  }
  updateBar();
}

function clearDone() {
  [...state.order].forEach(id => {
    const it = state.items.get(id);
    if (it && (it.status === "done" || it.status === "skipped")) removeItem(id);
  });
}

/* ============================================================ 执行 */
function eligibleItems(ids) {
  const list = ids || state.order;
  return list.map(id => state.items.get(id))
    .filter(it => it && ["ready", "conflict"].includes(it.status));
}

async function execute(policy, ids = null) {
  if (!api()) return toast("请在桌面应用窗口中运行", true);
  const targets = eligibleItems(ids);
  if (!targets.length) { hideConflictBar(); return; }

  $("#btn-exec").disabled = true;
  const payload = targets.map(it => ({
    id: it.id, path: it.path,
    title: it.edited || it.title,
    year: it.year, doi: it.doi, arxiv: it.arxiv,
  }));
  const options = {
    output_dir: state.config.output_dir || "",
    template: state.config.template || "{title}",
    gen_notes: !!state.config.gen_notes,
  };

  let res;
  try {
    res = await api().execute(payload, state.mode, options, policy);
  } catch (e) {
    $("#btn-exec").disabled = false;
    return toast("执行失败：" + e, true);
  }
  $("#btn-exec").disabled = false;

  let done = 0, conflicts = [];
  for (const r of res.results) {
    const it = state.items.get(r.id);
    if (!it) continue;
    if (r.status === "done") { it.status = "done"; it.newPath = r.new_path; it.message = r.message; done++; }
    else if (r.status === "unchanged") { it.status = "done"; it.message = r.message; done++; }
    else if (r.status === "conflict") { it.status = "conflict"; conflicts.push(it.id); }
    else if (r.status === "skipped") { it.status = "skipped"; it.message = r.message; }
    else { it.status = "error"; it.message = r.message; }
    renderItem(it);
  }

  state.conflictIds = conflicts;
  if (conflicts.length) {
    $("#conflict-text").textContent = `${conflicts.length} 项目标已存在`;
    $("#conflict-bar").classList.remove("hidden");
  } else {
    hideConflictBar();
    if (done) toast(`已完成 ${done} 项归档`);
  }
  updateBar();
}

function hideConflictBar() {
  state.conflictIds = [];
  $("#conflict-bar").classList.add("hidden");
}

function updateBar() {
  const ready = state.order.filter(id => {
    const s = state.items.get(id).status;
    return s === "ready" || s === "conflict";
  }).length;
  const total = state.order.length;
  if (total) {
    $("#actionbar").classList.remove("hidden");
    $("#count-label").textContent = `待处理 ${ready} 项 · 共 ${total} 项`;
    $("#btn-exec").textContent = state.mode === "folder" ? "落印归档" : "落印更名";
  } else {
    $("#actionbar").classList.add("hidden");
    hideConflictBar();
  }
}

function syncModeUI() {
  $$("#mode-capsule .cap").forEach(b =>
    b.classList.toggle("active", b.dataset.mode === state.mode));
  updateBar();
}

/* ============================================================ 目标目录 */
async function pickOutdir() {
  if (!api()) return;
  const dir = await api().pick_folder();
  if (dir) {
    state.config.output_dir = dir;
    saveSettings();
    renderOutdir();
    refreshPreviews();
    $("#cfg-outdir").value = dir;
    toast(`归档根目录：${dir}`);
  }
}

function renderOutdir() {
  const label = state.config.output_dir || "默认：各 PDF 所在目录";
  const el = $("#outdir-label");
  el.textContent = label;
  el.title = label;
}

/* ============================================================ 设置 */
function fillSettings() {
  const c = state.config;
  $("#cfg-outdir").value = c.output_dir || "";
  $("#cfg-template").value = c.template || "{title}";
  $("#cfg-notes").checked = !!c.gen_notes;
  const llm = c.llm || {};
  $("#cfg-llm-on").checked = !!llm.enabled;
  $("#cfg-llm-url").value = llm.base_url || "";
  $("#cfg-llm-key").value = llm.api_key || "";
  $("#cfg-llm-model").value = llm.model || "";
}

function collectSettings() {
  return {
    output_dir: state.config.output_dir || "",
    mode: state.mode,
    template: $("#cfg-template").value,
    gen_notes: $("#cfg-notes").checked,
    llm: {
      enabled: $("#cfg-llm-on").checked,
      base_url: $("#cfg-llm-url").value.trim(),
      api_key: $("#cfg-llm-key").value.trim(),
      model: $("#cfg-llm-model").value.trim(),
    },
  };
}

async function saveSettings() {
  if (api()) state.config = await api().save_config(state.config);
}

async function saveSettingsFromForm() {
  const cfg = collectSettings();
  if (api()) state.config = await api().save_config(cfg);
  else state.config = cfg;
  renderOutdir();
  refreshPreviews();
  toast("设置已保存");
}

/* ============================================================ 历史与撤回 */
async function loadHistory() {
  const list = $("#history-list");
  const batches = api() ? await api().get_history() : [];
  if (!batches.length) {
    list.innerHTML = `<li class="history-empty">暂无归档记录</li>`;
    return;
  }
  list.innerHTML = batches.map(b => `
    <li class="history-item">
      <div class="info">
        <span class="time">${esc(b.created_at)}</span>
        <span class="desc">${b.mode === "folder" ? "建夹归档" : "仅重命名"} · ${b.count} 项</span>
      </div>
      <button class="textbtn strong undo-one" data-bid="${b.batch_id}">撤回</button>
    </li>`).join("");
  $$(".undo-one", list).forEach(btn =>
    btn.addEventListener("click", () => undo(btn.dataset.bid)));
}

async function undo(batchId) {
  if (!api()) return;
  const res = await api().undo(batchId);
  if (!res.ok) { toast(res.message || "撤回失败", true); return; }
  let msg = `已撤回 ${res.restored} 项`;
  if (res.removed_folders) msg += `，清理空文件夹 ${res.removed_folders} 个`;
  if (res.skipped && res.skipped.length) msg += `；${res.skipped.length} 项未能撤回`;
  toast(msg, !!(res.skipped && res.skipped.length));
  loadHistory();
}

/* ============================================================ 抽屉 */
function openDrawer(name) {
  $("#mask").classList.remove("hidden");
  $(`#drawer-${name}`).classList.add("open");
}

function closeDrawers() {
  $("#mask").classList.add("hidden");
  $$(".drawer").forEach(d => d.classList.remove("open"));
}

/* ============================================================ 反馈 */
function toast(text, warn = false) {
  const el = document.createElement("div");
  el.className = "toast" + (warn ? " ochre" : "");
  el.textContent = text;
  $("#toasts").appendChild(el);
  setTimeout(() => {
    el.style.transition = "opacity 300ms";
    el.style.opacity = "0";
    setTimeout(() => el.remove(), 320);
  }, 3200);
}

function inkRipple(e) {
  const btn = e.currentTarget;
  const rect = btn.getBoundingClientRect();
  const span = document.createElement("span");
  span.className = "ink";
  const size = Math.max(rect.width, rect.height);
  span.style.width = span.style.height = size + "px";
  span.style.left = (e.clientX - rect.left - size / 2) + "px";
  span.style.top = (e.clientY - rect.top - size / 2) + "px";
  btn.appendChild(span);
  setTimeout(() => span.remove(), 600);
}

function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
