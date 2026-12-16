"use strict";

const PRIORITY = {
  critical: { label: "Очень важно", color: "#ff6b6b" },
  high: { label: "Важно", color: "#ffa94d" },
  normal: { label: "Нормально", color: "#4dabf7" },
  low: { label: "Не срочно", color: "#868e96" },
};

const state = {
  board: { columns: [], tasks: [] },
  filters: { q: "", priority: "", status: "", tag: "", column: "" },
  editing: null,          // id задачи или "new"
  newTaskColumn: null,
  notified: {},           // taskId -> tier уже показанного напоминания
  currentDb: "",
};

const $ = (id) => document.getElementById(id);

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: opts.body ? { "Content-Type": "application/json" } : {},
    ...opts,
  });
  const ct = res.headers.get("content-type") || "";
  const data = ct.includes("application/json") ? await res.json() : await res.text();
  if (!res.ok) {
    throw new Error((data && data.error) || `Ошибка ${res.status}`);
  }
  return data;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function highlightTags(text) {
  return esc(text).replace(/#([\wа-яА-ЯёЁ0-9_-]+)/g, '<span class="tag">#$1</span>');
}

function parseDue(s) {
  if (!s) return null;
  const d = new Date(s);
  return isNaN(d.getTime()) ? null : d;
}

function formatDue(s) {
  const d = parseDue(s);
  if (!d) return "";
  return d.toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

function dueState(task) {
  if (!task.due || task.done) return null;
  const d = parseDue(task.due);
  if (!d) return null;
  const diff = d.getTime() - Date.now();
  if (diff < 0) return "overdue";
  if (diff <= 30 * 60 * 1000) return "soon";
  return null;
}

/* ================= Инициализация ================= */

async function init() {
  try {
    const cfg = await api("/api/config");
    state.currentDb = cfg.currentDb || "";
    if (cfg.currentDb) {
      await openBoard();
    } else {
      showSelect();
      await loadSelectScreen();
    }
  } catch (e) {
    toast("Ошибка запуска: " + e.message, "overdue");
  }
  bindSelectEvents();
  bindBoardEvents();
}

/* ================= Экран выбора БД ================= */

function showSelect() {
  $("screen-board").classList.add("hidden");
  $("screen-select").classList.remove("hidden");
}

function showBoard() {
  $("screen-select").classList.add("hidden");
  $("screen-board").classList.remove("hidden");
}

async function loadSelectScreen() {
  try {
    const cfg = await api("/api/config");
    $("sync-dir").value = cfg.syncDir || "";
    const dbs = await api("/api/dbs");
    renderDbList($("db-files"), dbs.files || [], "name", "path");
    $("db-files-empty").classList.toggle("hidden", (dbs.files || []).length > 0);
    renderDbList($("db-recent"), dbs.recent || [], null, null);
    $("db-recent-empty").classList.toggle("hidden", (dbs.recent || []).length > 0);
  } catch (e) {
    toast("Не удалось загрузить список баз: " + e.message, "overdue");
  }
}

function renderDbList(el, items, nameField, pathField) {
  el.innerHTML = "";
  for (const it of items) {
    const li = document.createElement("li");
    const name = nameField ? it[nameField] : basename(it);
    const path = pathField ? it[pathField] : it;
    li.innerHTML = `<span class="db-name">📁 ${esc(name)}</span><span class="db-path">${esc(path)}</span>`;
    li.addEventListener("click", () => openDbPath(path));
    el.appendChild(li);
  }
}

function basename(p) {
  const parts = String(p).split(/[\\/]/);
  return parts[parts.length - 1] || p;
}

async function openDbPath(path) {
  try {
    const board = await api("/api/dbs/open", { method: "POST", body: JSON.stringify({ path }) });
    state.board = board;
    await refreshFilters();
    showBoard();
    render();
  } catch (e) {
    toast("Не удалось открыть базу: " + e.message, "overdue");
  }
}

function bindSelectEvents() {
  $("btn-save-dir").addEventListener("click", async () => {
    const syncDir = $("sync-dir").value.trim();
    try {
      await api("/api/config", { method: "POST", body: JSON.stringify({ syncDir }) });
      toast("Папка сохранена");
      await loadSelectScreen();
    } catch (e) {
      toast("Ошибка: " + e.message, "overdue");
    }
  });

  $("btn-create-db").addEventListener("click", async () => {
    const name = $("new-db-name").value.trim();
    if (!name) { toast("Введите имя базы", "soon"); return; }
    try {
      const board = await api("/api/dbs/create", { method: "POST", body: JSON.stringify({ name }) });
      state.board = board;
      await refreshFilters();
      showBoard();
      render();
    } catch (e) {
      toast("Не удалось создать базу: " + e.message, "overdue");
    }
  });

  $("btn-browse-dir").addEventListener("click", async () => {
    try {
      const r = await api("/api/dirs/pick", { method: "POST" });
      if (r.path) {
        $("sync-dir").value = r.path;
        await api("/api/config", { method: "POST", body: JSON.stringify({ syncDir: r.path }) });
        toast("Папка сохранена");
        await loadSelectScreen();
      }
    } catch (e) {
      toast("Ошибка: " + e.message, "overdue");
    }
  });

  $("btn-browse-db").addEventListener("click", async () => {
    try {
      const r = await api("/api/dbs/pick", { method: "POST" });
      if (r.path) await openDbPath(r.path);
    } catch (e) {
      toast("Ошибка: " + e.message, "overdue");
    }
  });

  $("btn-switch").addEventListener("click", async () => {
    showSelect();
    await loadSelectScreen();
  });
}

/* ================= Доска ================= */

async function openBoard() {
  try {
    state.board = await api("/api/board");
    await refreshFilters();
    showBoard();
    render();
  } catch (e) {
    toast("Ошибка: " + e.message, "overdue");
  }
}

function filteredTasks() {
  const f = state.filters;
  return state.board.tasks.filter((t) => {
    if (f.q) {
      const hay = ((t.title || "") + " " + (t.description || "")).toLowerCase();
      if (!hay.includes(f.q.toLowerCase())) return false;
    }
    if (f.priority && t.priority !== f.priority) return false;
    if (f.status === "done" && !t.done) return false;
    if (f.status === "active" && t.done) return false;
    if (f.tag && !t.tags.some((x) => x.toLowerCase() === f.tag.toLowerCase())) return false;
    if (f.column && String(t.column_id) !== String(f.column)) return false;
    return true;
  });
}

function sortTasks(tasks) {
  return tasks.sort((a, b) => {
    if (a.done !== b.done) return a.done ? 1 : -1;
    const da = a.due || "9999", db = b.due || "9999";
    if (da !== db) return da < db ? -1 : 1;
    return (a.created_at || "") < (b.created_at || "") ? 1 : -1;
  });
}

function render() {
  const board = $("board");
  board.innerHTML = "";
  const tasks = filteredTasks();

  for (const col of state.board.columns) {
    const colEl = document.createElement("div");
    colEl.className = "column";
    colEl.dataset.columnId = col.id;

    const head = document.createElement("div");
    head.className = "column-head";
    const colTasks = sortTasks(tasks.filter((t) => String(t.column_id) === String(col.id)));
    head.innerHTML = `
      <span class="column-dot" style="background:${esc(col.color)}"></span>
      <span class="column-title">${esc(col.title)}</span>
      <span class="column-count">${colTasks.length}</span>
      <span class="col-actions">
        <button class="icon-btn col-move-left" title="Влево">◀</button>
        <button class="icon-btn col-move-right" title="Вправо">▶</button>
        <button class="icon-btn col-rename" title="Переименовать">✎</button>
        <button class="icon-btn col-delete" title="Удалить">🗑</button>
      </span>`;
    colEl.appendChild(head);

    const cards = document.createElement("div");
    cards.className = "cards";
    for (const t of colTasks) {
      cards.appendChild(renderCard(t));
    }
    colEl.appendChild(cards);

    const addBtn = document.createElement("button");
    addBtn.className = "add-card";
    addBtn.textContent = "+ Добавить задачу";
    addBtn.addEventListener("click", () => openNewTask(col.id));
    colEl.appendChild(addBtn);

    board.appendChild(colEl);
  }

  const addCol = document.createElement("button");
  addCol.className = "add-column";
  addCol.textContent = "+ Добавить колонку";
  addCol.addEventListener("click", addColumn);
  board.appendChild(addCol);

  bindColumnEvents();
  bindCardEvents();
}

function renderCard(t) {
  const el = document.createElement("div");
  el.className = "card";
  el.dataset.taskId = t.id;
  el.draggable = true;

  const p = PRIORITY[t.priority] || PRIORITY.normal;
  const ds = dueState(t);
  if (t.done) el.classList.add("done");
  if (ds === "overdue") el.classList.add("overdue");
  if (ds === "soon") el.classList.add("soon");

  const dueTxt = t.due ? `<span class="due ${ds || ""}">🕑 ${formatDue(t.due)}</span>` : "";
  const attachBadge = t.attachments_count ? `<span class="attach-badge">📎 ${t.attachments_count}</span>` : "";
  el.innerHTML = `
    <div class="card-title">${highlightTags(t.title)}</div>
    <div class="card-meta">
      <span class="priority-dot" style="background:${p.color}" title="${p.label}"></span>
      <span>${p.label}</span>
      ${dueTxt}
      ${attachBadge}
    </div>`;

  el.addEventListener("click", (e) => {
    if (e.target.closest("button")) return;
    openEditTask(t.id);
  });
  return el;
}

function bindCardEvents() {
  const cards = document.querySelectorAll(".card");
  for (const card of cards) {
    card.addEventListener("dragstart", (e) => {
      card.classList.add("dragging");
      e.dataTransfer.setData("text/plain", card.dataset.taskId);
      e.dataTransfer.effectAllowed = "move";
    });
    card.addEventListener("dragend", () => card.classList.remove("dragging"));

    const checkbox = card.querySelector("input[type=checkbox]");
    if (checkbox) checkbox.addEventListener("click", (e) => e.stopPropagation());
  }

  document.querySelectorAll(".cards").forEach((cardsEl) => {
    cardsEl.addEventListener("dragover", (e) => {
      e.preventDefault();
      cardsEl.closest(".column").classList.add("drop-target");
      e.dataTransfer.dropEffect = "move";
    });
    cardsEl.addEventListener("dragleave", (e) => {
      if (!cardsEl.contains(e.relatedTarget)) cardsEl.closest(".column").classList.remove("drop-target");
    });
    cardsEl.addEventListener("drop", async (e) => {
      e.preventDefault();
      const col = cardsEl.closest(".column");
      col.classList.remove("drop-target");
      const taskId = e.dataTransfer.getData("text/plain");
      if (!taskId) return;
      await moveTask(taskId, col.dataset.columnId);
    });
  });
}

function bindColumnEvents() {
  document.querySelectorAll(".column").forEach((col) => {
    const id = col.dataset.columnId;
    col.querySelector(".col-move-left").addEventListener("click", () => moveColumn(id, "left"));
    col.querySelector(".col-move-right").addEventListener("click", () => moveColumn(id, "right"));
    col.querySelector(".col-rename").addEventListener("click", () => renameColumn(id));
    col.querySelector(".col-delete").addEventListener("click", () => deleteColumn(id));
  });
}

async function moveTask(taskId, columnId) {
  try {
    const t = await api(`/api/tasks/${taskId}`, { method: "PATCH", body: JSON.stringify({ column_id: Number(columnId) }) });
    await openBoard();
  } catch (e) {
    toast("Ошибка перемещения: " + e.message, "overdue");
  }
}

async function addColumn() {
  const title = prompt("Название новой колонки:");
  if (!title) return;
  try {
    await api("/api/columns", { method: "POST", body: JSON.stringify({ title }) });
    await openBoard();
  } catch (e) {
    toast("Ошибка: " + e.message, "overdue");
  }
}

async function renameColumn(id) {
  const title = prompt("Новое название колонки:");
  if (!title) return;
  try {
    await api(`/api/columns/${id}`, { method: "PATCH", body: JSON.stringify({ title }) });
    await openBoard();
  } catch (e) {
    toast("Ошибка: " + e.message, "overdue");
  }
}

async function moveColumn(id, direction) {
  try {
    await api(`/api/columns/${id}/move`, { method: "PATCH", body: JSON.stringify({ direction }) });
    await openBoard();
  } catch (e) {
    toast("Ошибка: " + e.message, "overdue");
  }
}

async function deleteColumn(id) {
  if (!confirm("Удалить колонку? Задачи из неё переместятся в первую колонку.")) return;
  try {
    await api(`/api/columns/${id}`, { method: "DELETE" });
    await openBoard();
  } catch (e) {
    toast("Ошибка: " + e.message, "overdue");
  }
}

/* ================= Модальное окно задачи ================= */

function openNewTask(columnId) {
  state.editing = "new";
  state.newTaskColumn = columnId;
  $("modal-title").textContent = "Новая задача";
  $("task-title").value = "";
  $("task-desc").value = "";
  $("task-due").value = "";
  $("task-priority").value = "normal";
  $("task-done").checked = false;
  $("task-delete").classList.add("hidden");
  $("attach-section").classList.add("hidden");
  renderAttachments([]);
  fillColumnSelect(columnId);
  $("modal").classList.remove("hidden");
  $("task-title").focus();
}

function openEditTask(id) {
  const t = state.board.tasks.find((x) => x.id === id);
  if (!t) return;
  state.editing = id;
  $("modal-title").textContent = "Редактирование задачи";
  $("task-title").value = t.title || "";
  $("task-desc").value = t.description || "";
  $("task-due").value = (t.due || "").slice(0, 16);
  $("task-priority").value = t.priority || "normal";
  $("task-done").checked = !!t.done;
  $("task-delete").classList.remove("hidden");
  $("attach-section").classList.remove("hidden");
  loadAttachments();
  fillColumnSelect(t.column_id);
  $("modal").classList.remove("hidden");
}

function fillColumnSelect(selected) {
  const sel = $("task-column");
  sel.innerHTML = "";
  for (const c of state.board.columns) {
    const o = document.createElement("option");
    o.value = c.id;
    o.textContent = c.title;
    if (String(c.id) === String(selected)) o.selected = true;
    sel.appendChild(o);
  }
}

function closeModal() {
  $("modal").classList.add("hidden");
  state.editing = null;
  state.newTaskColumn = null;
}

async function saveTask() {
  const title = $("task-title").value.trim();
  if (!title) { toast("Введите текст задачи", "soon"); return; }
  const payload = {
    title,
    description: $("task-desc").value.trim(),
    column_id: Number($("task-column").value),
    priority: $("task-priority").value,
    due: $("task-due").value || null,
    done: $("task-done").checked,
  };
  try {
    if (state.editing === "new") {
      await api("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
    } else {
      await api(`/api/tasks/${state.editing}`, { method: "PATCH", body: JSON.stringify(payload) });
    }
    closeModal();
    await openBoard();
  } catch (e) {
    toast("Ошибка сохранения: " + e.message, "overdue");
  }
}

async function deleteTask() {
  if (!state.editing || state.editing === "new") return;
  if (!confirm("Удалить задачу?")) return;
  try {
    await api(`/api/tasks/${state.editing}`, { method: "DELETE" });
    closeModal();
    await openBoard();
  } catch (e) {
    toast("Ошибка удаления: " + e.message, "overdue");
  }
}

/* ================= Вложения ================= */

function formatSize(bytes) {
  if (bytes < 1024) return bytes + " Б";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " КБ";
  return (bytes / (1024 * 1024)).toFixed(1) + " МБ";
}

async function loadAttachments() {
  if (!state.editing || state.editing === "new") { renderAttachments([]); return; }
  try {
    const list = await api(`/api/tasks/${state.editing}/attachments`);
    renderAttachments(list);
    const t = state.board.tasks.find((x) => x.id === state.editing);
    if (t) { t.attachments_count = list.length; render(); }
  } catch (e) {
    toast("Не удалось загрузить вложения: " + e.message, "overdue");
  }
}

function renderAttachments(list) {
  const box = $("attach-list");
  box.innerHTML = "";
  if (!list.length) {
    box.innerHTML = `<p class="muted">Нет вложений</p>`;
    return;
  }
  for (const a of list) {
    const item = document.createElement("div");
    item.className = "attach-item";
    const isImage = (a.mime || "").startsWith("image/");
    const thumb = isImage
      ? `<img class="attach-thumb" src="/api/attachments/${a.id}/data" alt="">`
      : `<div class="attach-icon">📄</div>`;
    item.innerHTML = `
      ${thumb}
      <div class="attach-info">
        <div class="attach-name" title="${esc(a.filename)}">${esc(a.filename)}</div>
        <div class="attach-size">${formatSize(a.size)}</div>
      </div>
      <div class="attach-actions">
        <a class="btn" href="/api/attachments/${a.id}/data" target="_blank" title="Открыть">👁</a>
        <a class="btn" href="/api/attachments/${a.id}/data?download=1" title="Скачать">⬇</a>
        <button class="btn danger" data-attach-id="${a.id}" title="Удалить">🗑</button>
      </div>`;
    box.appendChild(item);
  }
  box.querySelectorAll(".attach-actions .btn.danger").forEach((btn) => {
    btn.addEventListener("click", () => deleteAttachment(Number(btn.dataset.attachId)));
  });
}

async function uploadFiles(files) {
  if (!files || !files.length) return;
  if (!state.editing || state.editing === "new") { toast("Сначала сохраните задачу", "soon"); return; }
  for (const f of files) {
    try {
      const buf = await f.arrayBuffer();
      const res = await fetch(`/api/tasks/${state.editing}/attachments?filename=${encodeURIComponent(f.name)}`, {
        method: "POST",
        body: buf,
      });
      if (!res.ok) {
        let msg = "Ошибка " + res.status;
        try { msg = (await res.json()).error || msg; } catch (e) {}
        toast(`Не загружен «${f.name}»: ${msg}`, "overdue");
      }
    } catch (e) {
      toast(`Не загружен «${f.name}»: ${e.message}`, "overdue");
    }
  }
  await loadAttachments();
}

async function deleteAttachment(id) {
  try {
    await api(`/api/attachments/${id}`, { method: "DELETE" });
    await loadAttachments();
  } catch (e) {
    toast("Ошибка удаления: " + e.message, "overdue");
  }
}

function bindBoardEvents() {
  $("btn-export").addEventListener("click", exportExcel);
  $("btn-clear-filters").addEventListener("click", () => {
    state.filters = { q: "", priority: "", status: "", tag: "", column: "" };
    $("f-q").value = "";
    $("f-priority").value = "";
    $("f-status").value = "";
    $("f-tag").value = "";
    $("f-column").value = "";
    render();
  });

  $("f-q").addEventListener("input", (e) => { state.filters.q = e.target.value; render(); });
  $("f-priority").addEventListener("change", (e) => { state.filters.priority = e.target.value; render(); });
  $("f-status").addEventListener("change", (e) => { state.filters.status = e.target.value; render(); });
  $("f-tag").addEventListener("change", (e) => { state.filters.tag = e.target.value; render(); });
  $("f-column").addEventListener("change", (e) => { state.filters.column = e.target.value; render(); });

  $("modal-close").addEventListener("click", closeModal);
  $("modal-cancel").addEventListener("click", closeModal);
  $("task-save").addEventListener("click", saveTask);
  $("task-delete").addEventListener("click", deleteTask);
  $("modal").addEventListener("click", (e) => { if (e.target === $("modal")) closeModal(); });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeModal();
  });

  $("attach-input").addEventListener("change", (e) => {
    uploadFiles(e.target.files);
    e.target.value = "";
  });
  const drop = $("attach-drop");
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("drag-over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("drag-over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("drag-over");
    uploadFiles(e.dataTransfer.files);
  });
}

async function refreshFilters() {
  const tagSel = $("f-tag");
  const colSel = $("f-column");
  const keepTag = state.filters.tag;
  const keepCol = state.filters.column;

  const tags = new Set();
  for (const t of state.board.tasks) t.tags.forEach((x) => tags.add(x));
  tagSel.innerHTML = '<option value="">Тег: все</option>';
  for (const tg of [...tags].sort()) {
    const o = document.createElement("option");
    o.value = tg; o.textContent = "#" + tg;
    tagSel.appendChild(o);
  }
  tagSel.value = keepTag || "";

  colSel.innerHTML = '<option value="">Колонка: все</option>';
  for (const c of state.board.columns) {
    const o = document.createElement("option");
    o.value = c.id; o.textContent = c.title;
    colSel.appendChild(o);
  }
  colSel.value = keepCol || "";

  $("db-label").textContent = state.currentDb || "";
}

function exportExcel() {
  const f = state.filters;
  const qs = new URLSearchParams();
  if (f.q) qs.set("q", f.q);
  if (f.tag) qs.set("tag", f.tag);
  if (f.priority) qs.set("priority", f.priority);
  if (f.column) qs.set("column", f.column);
  if (f.status) qs.set("status", f.status);
  window.location.href = "/api/export?" + qs.toString();
}

/* ================= Напоминания ================= */

function toast(msg, kind = "") {
  const box = $("toasts");
  const el = document.createElement("div");
  el.className = "toast " + kind;
  el.innerHTML = `<div class="t-title">Задачник</div><div class="t-body">${esc(msg)}</div>`;
  box.appendChild(el);
  setTimeout(() => el.remove(), 6000);
}

async function pollReminders() {
  if (!state.currentDb) return;
  try {
    const r = await api("/api/reminders");
    for (const item of r.overdue) {
      const t = item.task;
      if (state.notified[t.id] === "overdue") continue;
      state.notified[t.id] = "overdue";
      notify("🔴 Просрочено: " + t.title, "Срок был " + formatDue(t.due));
    }
    for (const item of r.soon) {
      const t = item.task;
      if (state.notified[t.id] === "soon") continue;
      state.notified[t.id] = "soon";
      const mins = Math.max(0, item.minutes);
      notify("🟡 Скоро дедлайн: " + t.title, (mins === 0 ? "Прямо сейчас" : `Через ${mins} мин`) + " — " + formatDue(t.due));
    }
  } catch (e) {
    // сервер не готов или БД не открыта — игнорируем
  }
}

function notify(title, body) {
  toast(title + (body ? "\n" + body : ""), title.startsWith("🔴") ? "overdue" : "soon");
  if ("Notification" in window && Notification.permission === "granted") {
    try { new Notification(title, { body }); } catch (e) {}
  }
}

function requestNotificationPermission() {
  if ("Notification" in window && Notification.permission === "default") {
    Notification.requestPermission().catch(() => {});
  }
}

/* ================= Старт ================= */

init();
document.addEventListener("click", requestNotificationPermission, { once: true });
setInterval(pollReminders, 30000);
setInterval(render, 30000);
