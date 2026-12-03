"use strict";

const state = {
  user: null,
  csrf: "",
  meta: null,
  page: "reserve",
  day: "",
  slotId: 1,
  roomId: null,
  rooms: [],
  seats: [],
  selected: null,
  moving: null,
  powerOnly: false,
  windowOnly: false,
  recordsPage: 1,
  records: [],
  status: "",
  search: "",
  searchDay: "",
  boardVersion: 0,
  recordsVersion: 0,
  busy: false,
};

const $ = (selector) => document.querySelector(selector);
const statusNames = {
  BOOKED: "待签到",
  CHECKED_IN: "使用中",
  COMPLETED: "已完成",
  CANCELLED: "已取消",
  NO_SHOW: "未签到",
};
const pageNames = {
  reserve: "座位预约",
  records: "我的预约",
  rules: "预约须知",
  dashboard: "使用统计",
  resources: "自习室管理",
  management: "预约管理",
  audit: "操作记录",
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
}

function toast(message, error = false) {
  const element = $("#toast");
  element.textContent = message;
  element.classList.toggle("error", error);
  element.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { element.hidden = true; }, 4500);
}

async function api(path, options = {}) {
  const response = await fetch(`/api${path}`, {
    credentials: "same-origin",
    ...options,
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": state.csrf,
      ...options.headers,
    },
  });
  const data = await response.json();
  if (!response.ok) {
    if (response.status === 401 && state.user) {
      showAuth();
    }
    throw new Error(data.error || "请求失败，请重试");
  }
  return data;
}

function post(path, data = {}) {
  return api(path, { method: "POST", body: JSON.stringify(data) });
}

function serverNow() {
  return new Date(Date.now() + state.clockOffset);
}

function slotOpen(slot) {
  const start = new Date(`${state.day}T${slot.start_time}:00+08:00`).getTime();
  return serverNow().getTime() <= start + state.meta.grace_minutes * 60000;
}

function updateMetadata(meta) {
  state.meta = meta;
  state.clockOffset = new Date(`${meta.server_time.replace(" ", "T")}+08:00`).getTime() - Date.now();
  if (state.day && state.day < meta.today && !state.moving) {
    state.day = meta.today;
    state.selected = null;
    state.slotId = state.meta.slots.find(slotOpen)?.id || 3;
  }
}

function showAuth(register = false) {
  if ($("#confirm-dialog").open) $("#confirm-dialog").close();
  $("#toast").hidden = true;
  state.user = null;
  state.csrf = "";
  state.moving = null;
  $("#app-shell").hidden = true;
  $("#auth-screen").hidden = false;
  $("#boot").hidden = true;
  $("#login-tab").classList.toggle("active", !register);
  $("#register-tab").classList.toggle("active", register);
  $("#login-tab").setAttribute("aria-selected", String(!register));
  $("#register-tab").setAttribute("aria-selected", String(register));
  $("#auth-title").textContent = register ? "创建学生账号" : "欢迎来到栖阅";
  $("#auth-form")?.remove();
  const form = document.createElement("form");
  form.id = "auth-form";
  form.dataset.register = String(register);
  form.innerHTML = `
    ${register ? '<label>姓名<input name="display_name" autocomplete="name" maxlength="30" required placeholder="请输入姓名"></label>' : ""}
    <label>${register ? "学号" : "账号 / 学号"}<input name="student_no" autocomplete="username" minlength="4" maxlength="24" required placeholder="请输入${register ? "学号" : "账号或学号"}"></label>
    <label>密码<input name="password" type="password" autocomplete="${register ? "new-password" : "current-password"}" minlength="8" maxlength="128" required placeholder="${register ? "设置至少 8 位密码" : "请输入密码"}"></label>
    <p id="auth-error" class="form-error" role="alert"></p>
    <button class="button primary full" type="submit">${register ? "注册账号" : "登 录"}</button>
    ${register ? "" : '<div class="demo-box"><strong>演示账号</strong><p>学生 student01 · 管理员 admin<br>统一密码 Study2026!</p><div class="demo-actions"><button type="button" data-action="demo" data-account="student01">填入学生账号</button><button type="button" data-action="demo" data-account="admin">填入管理员账号</button></div><small>首次启动包含模拟预约数据，可注册新账号体验。</small></div>'}
  `;
  $("#auth-title").after(form);
}

function mountShell() {
  $("#toast").hidden = true;
  $("#auth-screen").hidden = true;
  $("#app-shell").hidden = false;
  $("#boot").hidden = true;
  $(".profile strong").textContent = state.user.display_name;
  $(".profile small").textContent = state.user.role === "admin" ? "图书馆管理员" : state.user.student_no;
  $(".avatar").textContent = state.user.display_name.slice(0, 1);
  $("#header-date").textContent = state.meta.today.replaceAll("-", ".");
  $("#logout-button")?.remove();
  const logout = document.createElement("button");
  logout.id = "logout-button";
  logout.className = "text-button";
  logout.dataset.action = "logout";
  logout.textContent = "退出";
  $(".topbar > div").append(logout);
  const items = state.user.role === "admin"
    ? [["dashboard", "▥"], ["management", "▤"], ["resources", "▦"], ["audit", "≡"], ["rules", "ⓘ"]]
    : [["reserve", "▦"], ["records", "▤"], ["rules", "ⓘ"]];
  $(".sidebar nav")?.remove();
  const nav = document.createElement("nav");
  nav.setAttribute("aria-label", "主导航");
  nav.innerHTML = items.map(([page, icon]) => `<button class="nav-item" data-action="navigate" data-page="${page}"><span class="nav-icon" aria-hidden="true">${icon}</span>${pageNames[page]}</button>`).join("");
  $(".nav-caption").after(nav);
}

function heading(title, description, action = "") {
  return `<div class="page-heading"><div><h1>${title}</h1><p>${description}</p></div>${action || `<span class="heading-date">${state.meta.today.replaceAll("-", " / ")}</span>`}</div>`;
}

function stat(name, value, unit, icon) {
  return `<div class="stat-card"><span class="stat-symbol" aria-hidden="true">${icon}</span><div><div class="stat-name">${name}</div><div class="stat-number">${value}<small>${unit}</small></div></div></div>`;
}

async function navigate(page, moving = null) {
  state.page = page;
  state.moving = moving;
  state.selected = null;
  state.recordsPage = 1;
  state.status = "";
  state.search = "";
  state.searchDay = "";
  $("#breadcrumb").textContent = pageNames[page];
  document.querySelectorAll(".nav-item").forEach((item) => {
    item.classList.toggle("active", item.dataset.page === page);
    if (item.dataset.page === page) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  });
  $("#main-content").innerHTML = '<div class="loading" role="status">正在读取数据…</div>';
  try {
    await renderCurrentPage();
  } catch (error) {
    $("#main-content").innerHTML = '<div class="empty"><strong>暂时无法加载</strong>请检查服务是否运行。<br><button class="button secondary small" data-action="retry">重新加载</button></div>';
    toast(error.message, true);
  }
}

async function renderCurrentPage() {
  switch (state.page) {
    case "reserve": return loadBoard();
    case "records":
    case "management": return loadRecords();
    case "dashboard": return loadDashboard();
    case "resources": return loadResources();
    case "audit": return loadAudit();
    case "rules": return renderRules();
  }
}

async function loadBoard() {
  const version = ++state.boardVersion;
  const params = new URLSearchParams({ date: state.day, slot_id: state.slotId });
  const [roomData, summary] = await Promise.all([api(`/rooms?${params}`), api("/summary")]);
  if (version !== state.boardVersion || state.page !== "reserve") return;
  state.rooms = roomData.rooms;
  if (!state.rooms.some((room) => room.id === state.roomId)) {
    state.roomId = state.rooms.find((room) => room.is_active)?.id ?? state.rooms[0]?.id;
  }
  if (state.roomId) {
    const seats = await api(`/seats?${params}&room_id=${state.roomId}`);
    if (version !== state.boardVersion || state.page !== "reserve") return;
    state.seats = seats.seats;
  } else {
    state.seats = [];
  }
  const activeRoom = state.rooms.some((room) => room.id === state.roomId && room.is_active);
  if (!activeRoom || !state.seats.some((seat) => seat.id === state.selected && seat.is_active && !seat.booking_status)) {
    state.selected = null;
  }
  renderBoard(summary);
}

function renderBoard(summary) {
  const room = state.rooms.find((item) => item.id === state.roomId);
  const slot = state.meta.slots.find((item) => item.id === state.slotId);
  const open = slotOpen(slot);
  const next = summary.next_reservation;
  const available = state.rooms.filter((item) => item.is_active).reduce((sum, item) => sum + item.available_seats, 0);
  const selected = state.seats.find((seat) => seat.id === state.selected);
  const moving = state.moving;
  const lockSchedule = moving ? "disabled" : "";
  $("#main-content").innerHTML = `
    ${moving ? heading("更换座位", "选择同一日期和时段的空座。换座成功后释放原座位。",
      '<button class="button outline small" data-action="navigate" data-page="records">返回我的预约</button>')
      : heading("找一个座位，开始学习", "按日期与时段查看空座，选择适合你的学习空间。")}
    ${moving ? `<div class="notice">当前预约 · ${escapeHtml(moving.roomName)} ${escapeHtml(moving.seatLabel)} · ${escapeHtml(moving.day)}</div>` : ""}
    <div class="stats-row">${stat("当前所选时段可预约", open ? available : "—", "个座位", "▦")}${stat("开放自习室", state.rooms.filter((item) => item.is_active).length, "间", "⌂")}${stat("我的有效预约", summary.counts.active, "条", "▤")}</div>
    ${next && !moving ? `<div class="next-booking"><div><strong>你的${next.status === "CHECKED_IN" ? "当前使用" : "下一次预约"} · ${escapeHtml(next.room_name)} ${escapeHtml(next.seat_label)}</strong><p>${next.booking_date} ${next.start_time}–${next.end_time} · ${statusNames[next.status]}</p></div><button data-action="navigate" data-page="records">查看预约 →</button></div>` : ""}
    ${!open ? '<div class="notice">所选时段已停止预约，请选择后续时段或其他日期。</div>' : ""}
    <section class="panel" aria-label="座位查询与预约">
      <div class="panel-head"><div><h3>选择座位</h3><p>座位状态每 30 秒自动刷新</p></div><button class="text-button" data-action="refresh-board">↻ 刷新</button></div>
      <div class="filter-bar"><label>预约日期<input id="booking-date" type="date" min="${state.meta.today}" max="${state.meta.max_date}" value="${state.day}" ${lockSchedule}></label><label>预约时段<select id="booking-slot" ${lockSchedule}>${state.meta.slots.map((item) => `<option value="${item.id}" ${item.id === state.slotId ? "selected" : ""}>${item.name} ${item.start_time}–${item.end_time}</option>`).join("")}</select></label></div>
      <div class="board-layout"><aside class="room-list" aria-label="自习室"><div class="section-caption">自习室</div>${state.rooms.map((item) => `<button class="room-card ${item.id === state.roomId ? "active" : ""}" data-action="choose-room" data-id="${item.id}" aria-pressed="${item.id === state.roomId}"><strong>${escapeHtml(item.name)}<span class="floor-tag">${item.floor}F</span></strong><span>${item.total_seats} 个座位 · ${item.grid_rows} 排</span><span class="room-available">${item.is_active ? (open ? `${item.available_seats} 个空座` : "时段已截止") : "暂停预约"}</span></button>`).join("") || '<div class="empty">管理员添加自习室后即可预约</div>'}</aside>
      <div class="seat-area"><div class="map-heading"><div><h3>${escapeHtml(room?.name || "暂无自习室")}</h3><p>${escapeHtml(room?.description || "")}</p></div><div class="map-features"><label><input id="power-filter" type="checkbox" ${state.powerOnly ? "checked" : ""}>带电源</label><label><input id="window-filter" type="checkbox" ${state.windowOnly ? "checked" : ""}>靠窗</label></div></div><div class="window-edge">采 光 窗</div><div class="seat-grid cols-${room?.grid_cols || 6}" aria-label="座位图">${state.seats.map((seat) => {
        const filtered = (state.powerOnly && !seat.has_power) || (state.windowOnly && !seat.near_window);
        const paused = !seat.is_active || !room.is_active;
        const className = paused ? "paused" : seat.is_mine ? "mine" : seat.booking_status ? "occupied" : seat.id === state.selected ? "selected" : "";
        const label = `${seat.label}，${paused ? "暂停预约" : seat.is_mine ? "我的预约" : seat.booking_status ? "已预约" : "空闲"}${seat.has_power ? "，有电源" : ""}${seat.near_window ? "，靠窗" : ""}`;
        return `<button class="seat ${className} ${filtered ? "filtered" : ""}" data-action="choose-seat" data-id="${seat.id}" aria-label="${escapeHtml(label)}" aria-pressed="${seat.id === state.selected}" title="${escapeHtml(label)}" ${paused || seat.booking_status || filtered || !open ? "disabled" : ""}>${seat.label}${seat.has_power ? '<span class="seat-power" aria-hidden="true">ϟ</span>' : ""}</button>`;
      }).join("")}</div><div class="map-entrance">↓ 入 口 ↓</div><div class="legend">${[["", "可预约"], ["occupied", "已预约"], ["mine", "我的预约"], ["selected", "已选择"], ["paused", "暂停"]].map(([cls, name]) => `<span class="legend-item"><i class="legend-box ${cls}"></i>${name}</span>`).join("")}</div></div></div>
      <div class="booking-strip"><div><strong>${selected ? `已选择 ${escapeHtml(room.name)} · ${selected.label}` : "请选择一个空闲座位"}</strong><p>${state.day} · ${slot.name} ${slot.start_time}–${slot.end_time}</p></div><button class="button primary" data-action="confirm-booking" ${!selected || !open ? "disabled" : ""}>${moving ? "换到此座位" : "预约此座位 →"}</button></div>
    </section><div class="rule-note"><span class="note-icon">ⓘ</span><span>可预约未来 7 天内的座位，每个时段限一个座位。请在开始前 15 分钟至开始后 30 分钟内签到，逾时将自动释放。</span></div>`;
}

function showBookingDialog() {
  const seat = state.seats.find((item) => item.id === state.selected);
  const room = state.rooms.find((item) => item.id === state.roomId);
  const slot = state.meta.slots.find((item) => item.id === state.slotId);
  if (!seat || !room) return;
  const moving = state.moving;
  $("#dialog-content").innerHTML = `<div class="dialog-icon" aria-hidden="true">▦</div>
    <h2 id="dialog-title" class="dialog-title">${moving ? "确认换座" : "确认座位预约"}</h2>
    <div class="dialog-details">
      <div><span>自习室</span><strong>${escapeHtml(room.name)} · ${room.floor}F</strong></div>
      <div><span>座位</span><strong>${seat.label}${seat.has_power ? " · 带电源" : ""}${seat.near_window ? " · 靠窗" : ""}</strong></div>
      <div><span>日期</span><strong>${state.day}</strong></div>
      <div><span>时段</span><strong>${slot.start_time}–${slot.end_time}</strong></div>
    </div>
    <p class="dialog-note">${moving ? "换座成功后，系统会释放原座位。" : "签到窗口为时段开始前 15 分钟至开始后 30 分钟。"}</p>
    <div class="dialog-actions"><button class="button outline" data-action="close-dialog">返回</button>
      <button class="button primary" data-action="submit-booking">${moving ? "确认换座" : "确认预约"}</button></div>`;
  $("#confirm-dialog").showModal();
}

async function submitBooking() {
  const moving = state.moving;
  const data = moving
    ? await post(`/reservations/${moving.id}/seat`, { seat_id: state.selected, old_seat_id: moving.seatId })
    : await post("/reservations", { seat_id: state.selected, slot_id: state.slotId, booking_date: state.day });
  $("#confirm-dialog").close();
  state.selected = null;
  toast(data.message);
  if (moving) return navigate("records");
  await loadBoard();
}

function pagination(data) {
  const pages = Math.max(1, Math.ceil(data.total / data.page_size));
  return `<div class="pagination"><span>共 ${data.total} 条记录</span><div><button data-action="record-page" data-page="${data.page - 1}" ${data.page <= 1 ? "disabled" : ""}>上一页</button><span>${data.page} / ${pages}</span><button data-action="record-page" data-page="${data.page + 1}" ${data.page >= pages ? "disabled" : ""}>下一页</button></div></div>`;
}

function recordActions(item, admin) {
  if (item.status === "BOOKED") {
    const checkin = item.can_checkin ? "" : 'disabled title="请在签到窗口内操作"';
    const cancel = `<button class="text-button danger" data-action="confirm-cancel" data-id="${item.id}">取消</button>`;
    if (admin) return cancel;
    return `<button class="button secondary small" data-action="reservation-action" data-id="${item.id}" data-operation="checkin" ${checkin}>签到</button>
      <button class="text-button" data-action="change-seat" data-id="${item.id}">换座</button>${cancel}`;
  }
  if (item.status === "CHECKED_IN" && !admin) {
    return `<button class="button secondary small" data-action="reservation-action" data-id="${item.id}" data-operation="finish">结束使用</button>`;
  }
  return '<span class="muted">—</span>';
}

function confirmCancellation(item) {
  $("#dialog-content").innerHTML = `<h2 id="dialog-title" class="dialog-title">取消预约？</h2>
    <div class="dialog-details">
      <div><span>座位</span><strong>${escapeHtml(item.room_name)} · ${escapeHtml(item.seat_label)}</strong></div>
      <div><span>时间</span><strong>${item.booking_date} ${item.start_time}–${item.end_time}</strong></div>
    </div>
    <p class="dialog-note">取消后，其他学生可以预约此座位。</p>
    <div class="dialog-actions"><button class="button outline" data-action="close-dialog">保留预约</button>
      <button class="button primary" data-action="reservation-action" data-id="${item.id}" data-operation="cancel">确认取消</button></div>`;
  $("#confirm-dialog").showModal();
}

async function loadRecords() {
  const version = ++state.recordsVersion;
  const admin = state.page === "management";
  const page = state.page;
  const params = new URLSearchParams({ page: state.recordsPage, status: state.status, q: state.search, date: state.searchDay });
  const data = await api(`${admin ? "/admin" : ""}/reservations?${params}`);
  if (page !== state.page || version !== state.recordsVersion) return;
  state.records = data.items;
  const recordRows = data.items.map((item) => `<tr>
    ${admin ? `<td><strong>${escapeHtml(item.display_name)}</strong><small>${escapeHtml(item.student_no)}</small></td>` : ""}
    <td><strong>${escapeHtml(item.room_name)}</strong><small>座位 ${escapeHtml(item.seat_label)} · #${item.id}</small></td>
    <td>${item.booking_date}<small>${item.start_time}–${item.end_time}</small></td>
    <td><span class="status ${item.status}">${statusNames[item.status]}</span></td>
    <td><div class="row-actions">${recordActions(item, admin)}</div></td>
  </tr>`).join("");
  $("#main-content").innerHTML = `${heading(admin ? "预约管理" : "我的预约", admin ? "查询学生预约，查看使用状态并处理预约取消。" : "查看你的学习安排，在签到窗口内完成签到。", '<button class="button outline small" data-action="refresh-records">↻ 刷新</button>')}
    <section class="panel"><div class="status-tabs" aria-label="按状态筛选">${[["", "全部预约"], ...Object.entries(statusNames)].map(([value, label]) => `<button class="${value === state.status ? "active" : ""}" data-action="filter-status" data-status="${value}">${label}</button>`).join("")}</div>
    ${admin ? `<form id="record-search" class="table-filters"><input name="q" value="${escapeHtml(state.search)}" maxlength="80" placeholder="搜索姓名 / 学号 / 自习室" aria-label="搜索预约"><input name="date" type="date" value="${state.searchDay}" aria-label="预约日期"><button class="button secondary small" type="submit">查询</button><button class="text-button" type="button" data-action="clear-search">重置</button></form>` : ""}
    ${data.items.length ? `<div class="table-wrap"><table><thead><tr>${admin ? "<th>学生</th>" : ""}<th>座位</th><th>预约日期 / 时段</th><th>状态</th><th>操作</th></tr></thead><tbody>${recordRows}</tbody></table></div>` : '<div class="empty"><strong>暂无符合条件的预约</strong>更改筛选条件后可再次查询。</div>'}${pagination(data)}</section><div class="rule-note"><span class="note-icon">ⓘ</span><span>签到窗口为开始前 15 分钟至开始后 30 分钟。上一时段仍有冲突时，可在使用结束后签到。</span></div>`;
}

async function loadDashboard() {
  const data = await api("/admin/stats");
  if (state.page !== "dashboard") return;
  const maxDaily = Math.max(1, ...data.daily.map((item) => item.total));
  $("#main-content").innerHTML = `${heading("图书馆使用概览", `${data.start_date} 至 ${data.end_date} · 最近 7 天预约与签到情况`, '<button class="button outline small" data-action="retry">↻ 刷新</button>')}
    <div class="stats-row four">${stat("有效预约量", data.total_bookings, "次", "▤")}${stat("开放座位", data.resources.enabled_seats, `/ ${data.resources.total_seats}`, "▦")}${stat("已结束预约签到率", data.attendance_rate === null ? "—" : `${data.attendance_rate}%`, "", "✓")}${stat("注册学生", data.students, "人", "♙")}</div>
    <div class="chart-layout"><section class="panel"><div class="panel-head"><div><h3>每日预约量</h3><p>按预约日期统计，排除已取消记录</p></div></div><div class="chart-pad"><div class="chart-bars" role="img" aria-label="最近七天预约量柱状图">${data.daily.map((item) => `<div class="chart-column"><div class="bar-track"><div class="chart-bar" data-bar-height="${item.total / maxDaily * 85}"><span class="bar-value">${item.total}</span></div></div><span class="bar-label">${item.date.slice(5).replace("-", "/")}</span></div>`).join("")}</div></div></section><section class="panel"><div class="panel-head"><div><h3>热门时段</h3><p>最近 7 天有效预约量</p></div></div><div class="horizontal-chart">${data.by_slot.map((item) => `<div><strong>${escapeHtml(item.name)}</strong><div class="bar-line"><progress value="${item.bookings}" max="${Math.max(1, ...data.by_slot.map((slot) => slot.bookings))}" aria-label="${escapeHtml(item.name)}预约量 ${item.bookings}"></progress><span>${item.bookings}</span></div></div>`).join("")}</div></section></div>
    <section class="panel"><div class="panel-head"><div><h3>自习室预约分布</h3><p>包含已完成、使用中、待签到和未签到预约</p></div></div><div class="horizontal-chart">${data.by_room.map((item) => `<div><strong>${escapeHtml(item.name)}</strong><div class="bar-line"><progress value="${item.bookings}" max="${Math.max(1, ...data.by_room.map((room) => room.bookings))}" aria-label="${escapeHtml(item.name)}预约量 ${item.bookings}"></progress><span>${item.bookings}</span></div></div>`).join("")}</div><p class="chart-foot">已结束预约签到率 = 已完成 /（已完成 + 未签到），当前分母为 ${data.attendance_denominator} 条。分母为 0 时显示「—」。首次启动的历史记录为模拟数据。</p></section>`;
  document.querySelectorAll("[data-bar-height]").forEach((bar) => { bar.style.height = `${bar.dataset.barHeight}%`; });
}

async function loadResources() {
  const data = await api(`/rooms?date=${state.meta.today}&slot_id=1`);
  if (state.page !== "resources") return;
  state.rooms = data.rooms;
  $("#main-content").innerHTML = `${heading("自习室管理", "管理学习空间与座位的开放状态，已有预约可继续使用。", '<button class="button primary small" data-action="new-room">＋ 新建自习室</button>')}
    <div class="resource-grid">${data.rooms.map((room) => `<section class="panel resource-card"><span class="room-icon" aria-hidden="true">⌂</span><h3>${escapeHtml(room.name)}<span class="floor-tag">${room.floor}F</span></h3><p>${escapeHtml(room.description)}</p><div class="resource-meta"><span>${room.total_seats} 个座位 · ${room.grid_rows} × ${room.grid_cols}</span><span class="status ${room.is_active ? "CHECKED_IN" : "CANCELLED"}">${room.is_active ? "开放中" : "已暂停"}</span></div><div class="resource-buttons"><button class="button outline small" data-action="manage-seats" data-id="${room.id}">管理座位</button><button class="text-button ${room.is_active ? "danger" : ""}" data-action="toggle-resource" data-kind="rooms" data-id="${room.id}" data-active="${!room.is_active}">${room.is_active ? "暂停新预约" : "恢复预约"}</button></div></section>`).join("")}</div>
    <section class="panel" id="resource-seat-panel"><div class="empty">选择自习室的「管理座位」，可逐个暂停或恢复座位。</div></section>`;
}

async function manageSeats(roomId) {
  const room = state.rooms.find((item) => item.id === roomId);
  const data = await api(`/seats?room_id=${roomId}&date=${state.meta.today}&slot_id=1`);
  if (state.page !== "resources") return;
  state.managedRoom = roomId;
  $("#resource-seat-panel").innerHTML = `<div class="panel-head"><div><h3>${escapeHtml(room.name)} · 座位管理</h3><p>点击座位切换开放状态。暂停后保留已有预约。</p></div></div><div class="resource-seats">${data.seats.map((seat) => `<button class="resource-seat ${seat.is_active ? "" : "paused"}" data-action="toggle-resource" data-kind="seats" data-id="${seat.id}" data-active="${!seat.is_active}" aria-label="${seat.label} ${seat.is_active ? "开放中，点击暂停" : "暂停中，点击恢复"}">${seat.label}<br>${seat.is_active ? "开放" : "暂停"}</button>`).join("")}</div>`;
}

function newRoomDialog() {
  $("#dialog-content").innerHTML = `<h2 id="dialog-title" class="dialog-title">新建自习室</h2><p class="muted">按行列生成座位，座位编号自动分配。</p><form id="new-room-form" class="dialog-form"><label>自习室名称<input name="name" maxlength="30" required placeholder="例如：博学阅览室"></label><label>空间说明<textarea name="description" maxlength="120" rows="2" placeholder="环境、用途等"></textarea></label><div class="form-row"><label>楼层<input name="floor" type="number" min="1" max="20" value="2" required></label><label>座位行数<input name="grid_rows" type="number" min="1" max="8" value="4" required></label><label>座位列数<input name="grid_cols" type="number" min="1" max="8" value="6" required></label></div><p id="room-error" class="form-error" role="alert"></p><button class="button primary full" type="submit">创建自习室与座位</button></form>`;
  $("#confirm-dialog").showModal();
}

async function loadAudit() {
  const data = await api("/admin/audit");
  if (state.page !== "audit") return;
  const names = { BOOKED: "创建预约", SEAT_CHANGED: "更换座位", CHECKED_IN: "签到", COMPLETED: "结束使用", CANCELLED: "取消预约", NO_SHOW: "逾时释放", ROOM_CREATED: "创建自习室", AVAILABILITY_CHANGED: "调整开放状态", SEED: "初始化模拟数据" };
  $("#main-content").innerHTML = `${heading("操作记录", "最近 30 条预约与资源变更记录。", '<button class="button outline small" data-action="retry">↻ 刷新</button>')}<section class="panel"><div class="table-wrap"><table><thead><tr><th>时间</th><th>操作人</th><th>操作</th><th>关联预约</th><th>详情</th></tr></thead><tbody>${data.items.map((item) => `<tr><td>${item.created_at}</td><td>${escapeHtml(item.actor_name)}</td><td>${names[item.action] || escapeHtml(item.action)}</td><td>${item.reservation_id ? `#${item.reservation_id}` : "—"}</td><td>${escapeHtml(item.detail)}</td></tr>`).join("")}</tbody></table></div>${data.items.length ? "" : '<div class="empty">暂无操作记录</div>'}</section>`;
}

function renderRules() {
  $("#main-content").innerHTML = `${heading("预约须知", "提前安排，按时签到，让每一个座位得到充分使用。")}
    <div class="rules-grid"><section class="panel rule-card"><h3>开放时段</h3>${state.meta.slots.map((slot) => `<div class="slot-display"><span>${slot.name}</span><strong>${slot.start_time}–${slot.end_time}</strong></div>`).join("")}<p>所有日期与时间均以北京时间 UTC+8 为准。</p></section><section class="panel rule-card"><h3>预约规则</h3><ul><li>可预约今天至未来 7 天，每个日期、每个时段限一个有效预约。</li><li>同一座位、同一日期与时段仅接受一个有效预约。</li><li>预约截止时间为时段开始后 30 分钟。取消预约后可重新选择。</li></ul></section><section class="panel rule-card"><h3>签到与结束使用</h3><ul><li>可在时段开始前 15 分钟至开始后 30 分钟内，在「我的预约」中签到。</li><li>未在窗口内签到，系统会将预约标记为「未签到」并释放座位。</li><li>使用中可主动结束，系统也会在时段结束时自动完成预约。</li></ul></section><section class="panel rule-card"><h3>开放状态与数据</h3><ul><li>管理员暂停座位或自习室后，已有预约仍可签到和结束使用。</li><li>预约记录持久保存在本机 SQLite 数据库中，刷新页面可继续查看。</li><li>本项目为课程演示系统。首次启动的模拟记录已在操作记录中标明。</li></ul></section></div>`;
}

document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-action]");
  if (!button || button.disabled || state.busy) return;
  const action = button.dataset.action;
  let writing = false;
  try {
    if (action === "navigate") return await navigate(button.dataset.page);
    if (action === "demo") {
      $("#auth-form [name=student_no]").value = button.dataset.account;
      $("#auth-form [name=password]").value = "Study2026!";
      return;
    }
    if (action === "close-dialog") return $("#confirm-dialog").close();
    if (action === "confirm-booking") return showBookingDialog();
    if (action === "new-room") return newRoomDialog();
    if (action === "change-seat" || action === "confirm-cancel") {
      const item = state.records.find((record) => record.id === Number(button.dataset.id));
      if (!item) return;
      if (action === "confirm-cancel") return confirmCancellation(item);
      state.day = item.booking_date;
      state.slotId = item.slot_id;
      state.roomId = item.room_id;
      return await navigate("reserve", { id: item.id, day: item.booking_date, seatId: item.seat_id,
        seatLabel: item.seat_label, roomName: item.room_name });
    }
    if (action === "retry") return await renderCurrentPage();
    if (action === "choose-room") {
      state.roomId = Number(button.dataset.id);
      state.selected = null;
      return await loadBoard();
    }
    if (action === "choose-seat") {
      state.selected = state.selected === Number(button.dataset.id) ? null : Number(button.dataset.id);
      return await loadBoard();
    }
    if (action === "refresh-board") return await loadBoard();
    if (action === "refresh-records") return await loadRecords();
    if (action === "filter-status") {
      state.status = button.dataset.status;
      state.recordsPage = 1;
      return await loadRecords();
    }
    if (action === "record-page") {
      state.recordsPage = Number(button.dataset.page);
      return await loadRecords();
    }
    if (action === "clear-search") {
      state.search = "";
      state.searchDay = "";
      state.recordsPage = 1;
      return await loadRecords();
    }
    if (action === "manage-seats") return await manageSeats(Number(button.dataset.id));
    state.busy = true;
    writing = true;
    button.disabled = true;
    if (action === "submit-booking") await submitBooking();
    if (action === "reservation-action") {
      const data = await post(`/reservations/${button.dataset.id}/${button.dataset.operation}`);
      if ($("#confirm-dialog").open) $("#confirm-dialog").close();
      toast(data.message);
      await loadRecords();
    }
    if (action === "logout") {
      await post("/logout");
      showAuth();
    }
    if (action === "toggle-resource") {
      const data = await post(`/admin/${button.dataset.kind}/${button.dataset.id}/availability`, { is_active: button.dataset.active === "true" });
      toast(data.message);
      const managed = state.managedRoom;
      await loadResources();
      if (managed) await manageSeats(managed);
    }
  } catch (error) {
    toast(error.message, true);
    if (action === "submit-booking") {
      $("#confirm-dialog").close();
      state.selected = null;
      await loadBoard().catch(() => {});
    }
  } finally {
    if (writing) {
      state.busy = false;
      if (button.isConnected) button.disabled = false;
    }
  }
});

document.addEventListener("change", async (event) => {
  try {
    if (event.target.id === "booking-date") {
      if (!event.target.value || !event.target.checkValidity()) return;
      state.day = event.target.value;
      state.selected = null;
      await loadBoard();
    }
    if (event.target.id === "booking-slot") {
      state.slotId = Number(event.target.value);
      state.selected = null;
      await loadBoard();
    }
    if (["power-filter", "window-filter"].includes(event.target.id)) {
      state.powerOnly = $("#power-filter").checked;
      state.windowOnly = $("#window-filter").checked;
      state.selected = null;
      await loadBoard();
    }
  } catch (error) { toast(error.message, true); }
});

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (!["auth-form", "new-room-form", "record-search"].includes(form.id)) return;
  event.preventDefault();
  const data = Object.fromEntries(new FormData(form));
  const button = form.querySelector("button[type=submit]");
  if (button.disabled) return;
  button.disabled = true;
  try {
    if (form.id === "auth-form") {
      $("#auth-error").textContent = "";
      const register = form.dataset.register === "true";
      await post(register ? "/register" : "/login", data);
      if (register) {
        showAuth(false);
        $("#auth-form [name=student_no]").value = data.student_no;
        toast("注册成功，请使用新账号登录");
      } else {
        const me = await api("/me");
        state.user = me.user;
        state.csrf = me.csrf_token;
        updateMetadata(await api("/meta"));
        mountShell();
        await navigate(state.user.role === "admin" ? "dashboard" : "reserve");
      }
    }
    if (form.id === "new-room-form") {
      ["floor", "grid_rows", "grid_cols"].forEach((key) => { data[key] = Number(data[key]); });
      const result = await post("/admin/rooms", data);
      $("#confirm-dialog").close();
      toast(result.message);
      await loadResources();
    }
    if (form.id === "record-search") {
      state.search = data.q;
      state.searchDay = data.date;
      state.recordsPage = 1;
      await loadRecords();
    }
  } catch (error) {
    const errorElement = form.querySelector("[role=alert]");
    if (errorElement) errorElement.textContent = error.message;
    else toast(error.message, true);
  } finally {
    if (button.isConnected) button.disabled = false;
  }
});

$("#login-tab").addEventListener("click", () => showAuth(false));
$("#register-tab").addEventListener("click", () => showAuth(true));
$(".logout").dataset.action = "logout";

async function boot() {
  try {
    updateMetadata(await api("/meta"));
    state.day = state.meta.today;
    const nextSlot = state.meta.slots.find(slotOpen);
    state.slotId = nextSlot?.id || 1;
    if (!nextSlot) {
      const tomorrow = new Date(`${state.meta.today}T00:00:00Z`);
      tomorrow.setUTCDate(tomorrow.getUTCDate() + 1);
      state.day = tomorrow.toISOString().slice(0, 10);
    }
    const response = await fetch("/api/me");
    if (!response.ok) return showAuth();
    const me = await response.json();
    state.user = me.user;
    state.csrf = me.csrf_token;
    mountShell();
    await navigate(state.user.role === "admin" ? "dashboard" : "reserve");
  } catch (error) {
    $("#boot").textContent = "无法连接服务，请确认启动窗口仍在运行后刷新页面。";
    toast(error.message, true);
  }
}

setInterval(async () => {
  if (!state.user || document.hidden || state.busy || $("#confirm-dialog").open) return;
  if (["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
  try {
    updateMetadata(await api("/meta"));
    if (state.page === "reserve") await loadBoard();
    if (["records", "management"].includes(state.page)) await loadRecords();
  } catch (error) { toast(error.message, true); }
}, 30000);

boot();
