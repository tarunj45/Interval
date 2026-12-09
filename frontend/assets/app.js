"use strict";

const root = document.querySelector("#root");
const dialog = document.querySelector("#dialog");
const dialogContent = document.querySelector("#dialog-content");
let csrf = "";
const state = {
  user: null, terms: [], detail: null, term: null, today: "", minute: 0,
  page: "board", portal: "operations", view: "", offset: 0, filter: "", day: null, laneCampus: "", selected: "",
  catalogTab: "room", roomCampus: "", version: null, versions: [], audit: [],
  compare: [], alerts: [], notes: [], locked: new Set(), run: null, problem: "",
};
const iconPaths = {
  board: "M3 4h18v16H3z M3 9h18 M9 9v11 M15 9v11",
  setup: "M4 20h16 M6 20V7l6-4 6 4v13 M9 9h1m4 0h1m-6 4h1m4 0h1m-3 7v-4",
  rooms: "M3 20h18 M5 20V5h14v15 M9 5v15 M13 9h3m-3 4h3",
  review: "M4 7h11m-11 5h16M4 17h11 M17 5l2 2 3-3 M17 15l2 2 3-3",
  lab: "M10 3h4m-3 0v7l-5 8a2 2 0 0 0 2 3h8a2 2 0 0 0 2-3l-5-8V3 M8 15h8",
  bell: "M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9 M10 21h4",
  materials: "M4 4h13a3 3 0 0 1 3 3v13H7a3 3 0 0 1-3-3z M4 16h16 M8 8h7m-7 4h5",
  requests: "M4 4h16v13H9l-5 4z M8 9h8m-8 4h5",
  account: "M20 21a8 8 0 0 0-16 0 M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
  bolt: "M13 2 4 14h7l-1 8 10-12h-7z",
  left: "m15 6-6 6 6 6", right: "m9 6 6 6-6 6", plus: "M12 5v14M5 12h14",
  close: "m6 6 12 12M6 18 18 6", clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M12 7v5l3 2",
  filter: "M4 7h16M7 12h10m-7 5h4", download: "M12 3v12m-5-5 5 5 5-5M4 17v4h16v-4",
  logout: "M11 4H5v16h6 M9 12h12m-4-4 4 4-4 4",
};
const pages = {
  board: ["Timetable", "board"], setup: ["Campus setup", "setup"], rooms: ["Room finder", "rooms"],
  review: ["Drafts & history", "review"], lab: ["Scheduling lab", "lab"],
  requests: ["Requests", "requests"], materials: ["Materials", "materials"],
  alerts: ["Notifications", "bell"], account: ["Account", "account"],
  insights: ["Insights", "filter"], electives: ["Elective planner", "lab"],
};

function icon(name) {
  return '<svg class="icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="' + iconPaths[name] + '"/></svg>';
}
function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, character => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[character]));
}
const h = escapeHTML;
const clock = value => String(Math.floor(value / 60)).padStart(2, "0") + ":" + String(value % 60).padStart(2, "0");
const dateObject = code => new Date(code + "T12:00:00Z");
const dateCode = value => value.toISOString().slice(0, 10);
const offsetDate = (code, days) => dateCode(new Date(dateObject(code).getTime() + days * 86400000));
const formatDate = (code, format = { month: "short", day: "numeric" }) =>
  new Intl.DateTimeFormat("en", { ...format, timeZone: "UTC" }).format(dateObject(code));
const formatStamp = value => new Date(value).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
const dayNames = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const admin = () => state.user?.role === "admin";
const operator = () => ["admin", "scheduler"].includes(state.user?.role);
const teacher = () => state.user?.role === "teacher";
const student = () => state.user?.role === "student";
const rooms = () => state.detail?.catalog.room ?? [];
const sections = () => state.detail?.catalog.section ?? [];
const people = () => state.detail?.people ?? [];
const displayed = () => state.version ?? state.detail?.current;
const initials = name => name.split(/\s+/).slice(0, 2).map(piece => piece[0]).join("").toUpperCase();
const roleLabel = role => ({ admin: "Campus admin", scheduler: "Dept. scheduler", student: "Student", teacher: "Teacher" }[role]);
const termApi = () => "/api/term/" + state.term;
const rowName = id => people().find(person => person.id === id)?.name ?? "Instructor";
const termName = () => state.detail?.term.name ?? "Academic term";

function button(action, label, graphic = "", classes = "", attributes = "") {
  return '<button type="button" class="button ' + classes + '" data-action="' + action + '" ' +
    attributes + '>' + (graphic ? icon(graphic) : "") + h(label) + "</button>";
}
function link(href, label, graphic = "") {
  return '<a class="button" href="' + h(href) + '">' + (graphic ? icon(graphic) : "") + h(label) + "</a>";
}
function tag(label, color = "") {
  return '<span class="tag ' + color + '">' + h(label) + "</span>";
}
function empty(title, copy, action = "") {
  return '<div class="empty"><h3>' + h(title) + "</h3><p>" + h(copy) + "</p>" + action + "</div>";
}
function hero(label, title, copy, actions = "") {
  return '<header class="hero"><div><div class="eyebrow">' + h(label) + "</div><h1>" + h(title) +
    "</h1><p>" + h(copy) + '</p></div><div class="actions">' + actions + "</div></header>";
}
function panel(title, copy, content, actions = "") {
  return '<section class="panel"><div class="panel-head"><div><h2>' + h(title) + "</h2>" +
    (copy ? '<p class="muted small">' + h(copy) + "</p>" : "") + '</div><div class="actions">' +
    actions + "</div></div>" + content + "</section>";
}
function table(labels, rows) {
  return '<div class="table-wrap"><table><thead><tr>' + labels.map(value => "<th>" + h(value) + "</th>").join("") +
    "</tr></thead><tbody>" + rows.map(row => "<tr>" + row.map(cell => "<td>" + cell + "</td>").join("") +
    "</tr>").join("") + "</tbody></table></div>";
}
function opts(rows, selected) {
  return rows.map(([value, name]) => '<option value="' + h(value) + '"' +
    (String(value) === String(selected) ? " selected" : "") + ">" + h(name) + "</option>").join("");
}
function notify(message) {
  const toast = document.querySelector("#toast");
  toast.textContent = message;
  clearTimeout(notify.timer);
  notify.timer = setTimeout(() => { toast.textContent = ""; }, 5200);
}
class RequestError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}
async function api(url, method = "GET", data = null) {
  const headers = { "X-CSRF-Token": csrf, Accept: "application/json" };
  if (data && !(data instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    data = JSON.stringify(data);
  }
  const response = await fetch(url, { method, headers, body: data });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new RequestError((result.error || "The request could not be completed.") +
      (result.details?.length ? "\n" + result.details.join("\n") : ""), response.status);
  }
  return result;
}
function modal(title, content) {
  dialogContent.innerHTML = '<div class="dialog-head"><h2 id="dialog-title">' + h(title) + '</h2>' +
    button("close", "Close", "close", "icon-button") + '</div><div class="dialog-body">' + content + "</div>";
  if (!dialog.open) dialog.showModal();
}
function loginPage() {
  const choices = [
    ["operations", "Scheduler", "Plan, allocate, and publish"],
    ["teacher", "Teacher", "Classes, requests, and materials"],
    ["student", "Student", "Timetable, rooms, and course notes"],
  ];
  root.innerHTML = '<main id="main" class="login-page"><div class="login-mast"><div class="brand">' +
    '<span class="logo-mark" aria-hidden="true">' + icon("board") + '</span><span>Interval<span class="brand-period">.</span></span></div>' +
    '<span class="technical">Campus timetabling</span></div><section class="login-art" aria-hidden="true">' +
    '<h1>A campus<br> in motion<span>.</span></h1><div class="login-sheet"><div class="sheet-top"><span>Room allocation</span><span>Monday</span></div>' +
    '<div class="sheet-axis"><span>08:00</span><span>09:00</span><span>10:00</span><span>11:00</span></div>' +
    '<div class="sheet-row"><span>A101</span><b>Data Structures</b></div><div class="sheet-row"><span>L201</span><b>Systems Lab</b></div>' +
    '<div class="sheet-row"><span>A202</span><b>Database Systems</b></div></div></section>' +
    '<section class="login-box"><h2>Sign in</h2><div class="portal-list" aria-label="Choose a portal">' +
    choices.map(([value, label, info]) => '<button type="button" data-action="portal" data-value="' + value +
      '" aria-pressed="' + (value === state.portal) + '"><span><strong>' + label + '</strong><small>' + info +
      '</small></span><span class="portal-radio" aria-hidden="true"></span></button>').join("") +
    '</div><form data-form="login"><label class="field">Campus email<input name="email" type="email" autocomplete="username" required></label>' +
    '<label class="field">Password<input name="password" type="password" autocomplete="current-password" maxlength="128" required></label>' +
    '<div class="error" role="alert"></div><button type="submit" class="button primary">Sign in</button></form></section></main>';
}
function visiblePages() {
  if (admin()) return ["board", "setup", "rooms", "review", "lab", "insights", "requests", "alerts"];
  if (operator()) return ["board", "setup", "rooms", "requests", "alerts"];
  return ["board", "materials", "rooms", ...(student() ? ["electives"] : []), "requests", "alerts"];
}
function shell(content) {
  const unread = state.alerts.filter(item => !item.read).length;
  const termSelect = state.terms.length ? '<select id="term-choice" aria-label="Academic term">' +
    opts(state.terms.map(term => [term.id, term.name]), state.term) + "</select>" : '<span class="small">No term yet</span>';
  root.innerHTML = '<div class="shell"><header class="masthead"><a class="brand" href="#board"><span class="logo-mark" aria-hidden="true">' +
    icon("board") + '</span><span>Interval<span class="brand-period">.</span></span></a>' +
    '<div class="term-control"><label for="term-choice" class="eyebrow">Academic term</label>' + termSelect + '</div>' +
    '<div class="mast-actions">' + (state.run ? button("run-status", "Run #" + state.run.id, "bolt") : "") +
    '<a class="bell-button" aria-label="Notifications' + (unread ? ", " + unread + " unread" : "") + '" href="#alerts">' + icon("bell") +
    (unread ? '<span class="badge">' + unread + "</span>" : "") + '</a><a class="identity" href="#account" aria-label="Account"><span class="avatar">' +
    h(initials(state.user.name)) + '</span><span class="identity-name">' + h(state.user.name) + '<small>' + h(roleLabel(state.user.role)) +
    '</small></span></a></div></header><nav class="nav" aria-label="Main navigation">' +
    visiblePages().filter(name => name !== "alerts").map(name => '<a href="#' + name + '"' +
      (state.page === name ? ' aria-current="page"' : "") + '>' + h(pages[name][0]) + "</a>").join("") +
    '</nav><main id="main" class="main"><div class="content">' + content + "</div></main></div>";
  for (const grid of root.querySelectorAll("[data-grid-hours]")) {
    grid.style.setProperty("--hours", grid.dataset.gridHours);
    grid.style.setProperty("--days", grid.dataset.gridDays);
  }
  for (const card of root.querySelectorAll("[data-card-offset]")) {
    card.style.setProperty("--offset", card.dataset.cardOffset + "px");
    card.style.setProperty("--height", card.dataset.cardHeight + "px");
    card.style.setProperty("--lane", card.dataset.cardLane);
    card.style.setProperty("--columns", card.dataset.cardColumns);
  }
  for (const tick of root.querySelectorAll("[data-time-offset]")) tick.style.top = tick.dataset.timeOffset + "px";
  for (const track of root.querySelectorAll("[data-plot-span]")) {
    track.style.setProperty("--plot-step", (6000 / Number(track.dataset.plotSpan)) + "%");
  }
  for (const point of root.querySelectorAll("[data-plot-x]")) {
    point.style.setProperty("--plot-x", point.dataset.plotX + "%");
    if (point.dataset.plotW) point.style.setProperty("--plot-w", point.dataset.plotW + "%");
  }
}
function renderer() {
  if (!state.user) { loginPage(); return; }
  if (state.problem) { shell(empty("Could not load the workspace", state.problem, button("refresh", "Try again"))); return; }
  if (state.page === "alerts") { shell(alertsPage()); return; }
  if (state.page === "account") { shell(accountPage()); return; }
  if (!state.detail) {
    shell(hero("Campus workspace", "Set up an academic term", "A term holds rooms, course sections, and published timetables.",
      admin() ? button("add-term", "Create term", "plus", "accent") : "") +
      empty("No terms available", admin() ? "Create your first term to add rooms, teachers, and class requirements." : "Your campus scheduler will publish your term here."));
    return;
  }
  const render = { board: boardPage, setup: setupPage, rooms: roomPage, review: reviewPage,
    lab: labPage, requests: requestsPage, materials: materialsPage, insights: insightsPage, electives: electivesPage };
  shell((render[state.page] || boardPage)());
}
function weekDates() {
  let base = state.today < state.detail.term.starts ? state.detail.term.starts : state.today;
  if (state.today > state.detail.term.ends) base = state.detail.term.ends;
  const sundayFirst = dateObject(base).getUTCDay();
  const start = offsetDate(base, -((sundayFirst + 6) % 7) + state.offset * 7);
  return dayNames.map((_, index) => offsetDate(start, index));
}
function groupRows(rows, options) {
  if (!state.filter) return rows;
  if (options === "room") return rows.filter(row => row.room === state.filter);
  if (options === "teacher") return rows.filter(row => String(row.teacher) === state.filter);
  return rows.filter(row => row.section === state.filter);
}
function boardPage() {
  const version = displayed();
  const rows = version?.entries ?? [];
  const dates = weekDates();
  const inWeek = rows.filter(item => item.dates.some(date => dates.includes(date)));
  const view = state.view || (operator() ? "lanes" : "list");
  const campusRooms = rooms().filter(room => !state.laneCampus || room.campus === state.laneCampus);
  const viewRows = groupRows(inWeek, view);
  const laneRows = state.laneCampus ? inWeek.filter(row => row.campus === state.laneCampus) : inWeek;
  const todayIndex = dates.indexOf(state.today);
  const populated = dates.findIndex(date => laneRows.some(item => item.dates.includes(date)));
  const dayIndex = state.day ?? (todayIndex >= 0 ? todayIndex : Math.max(0, populated));
  const day = dates[dayIndex];
  const dayItems = laneRows.filter(item => item.dates.includes(day))
    .sort((left, right) => left.start - right.start || left.room.localeCompare(right.room));
  const upcoming = rows.flatMap(row => row.dates.filter(date => date >= state.today &&
    (date !== state.today || row.end > state.minute)).slice(0, 1).map(date => ({ ...row, date })))
    .sort((left, right) => left.date.localeCompare(right.date) || left.start - right.start)[0];
  const chosen = (view === "lanes" ? dayItems : viewRows).find(row => row.key === state.selected)
    ?? (operator() ? dayItems[0] : upcoming);
  const draftShown = Boolean(state.version && !state.version.published);
  const title = operator() ? "Allocation board" : (teacher() ? "Teaching timetable" : "My timetable");
  const label = draftShown ? "Working draft #" + version.id : (version ? "Published #" + version.id : "Awaiting publication");
  const action = operator() ?
    (admin() ? button("generate", "Generate timetable", "bolt", "primary") : "") +
    (draftShown ? button("publish", "Publish draft", "review", "accent") : "") :
    (version ? link(termApi() + "/calendar.ics", "Export calendar", "download") : "");
  const lead = '<header class="board-heading"><div><p class="eyebrow">' + h(termName()) + '</p><h1>' + title +
    '</h1></div><div class="actions"><span class="record-status' + (draftShown ? ' draft' : '') + '">' + h(label) +
    '</span>' + action + '</div></header>';
  const scopedFilters = {
    room: rooms().map(item => [item.code, item.code + " · " + item.name]),
    teacher: people().filter(item => item.role === "teacher").map(item => [item.id, item.name]),
    section: sections().map(item => [item.code, item.name]),
  };
  const choices = operator() ? [["lanes", "Room lanes"], ["week", "Week grid"], ["list", "Agenda"],
    ["room", "By room"], ["teacher", "By instructor"], ["section", "By section"]] : [["list", "Agenda"], ["week", "Week grid"]];
  const campuses = [...new Set(rooms().map(item => item.campus))];
  const filter = view === "lanes" && campuses.length > 1 ?
    '<select id="lane-campus" class="compact" aria-label="Filter campus">' +
    opts([["", "All campuses"], ...campuses.map(name => [name, name])], state.laneCampus) + "</select>" :
    (scopedFilters[view] ? '<select id="board-filter" class="compact" aria-label="Filter timetable">' +
      opts([["", "All"], ...scopedFilters[view]], state.filter) + "</select>" : "");
  const controls = '<div class="board-controls"><div class="actions"><label class="view-label"><span class="eyebrow">View</span>' +
    '<select id="board-view" aria-label="Timetable view">' + opts(choices, view) + '</select></label>' +
    filter + '</div><div class="week-controls">' + button("prev-week", "Previous", "left", "week-button") +
    '<span class="technical">' + h(formatDate(dates[0]) + " – " + formatDate(dates.at(-1))) + "</span>" +
    button("next-week", "Next", "right", "week-button") + (state.offset ? button("today", "This week") : "") + "</div></div>";
  const dateStrip = '<div class="date-strip" aria-label="Days in selected week">' + dates.map((value, index) => {
    const count = laneRows.filter(item => item.dates.includes(value)).length;
    return '<button type="button" data-action="lane-day" data-day="' + index + '" aria-pressed="' + (index === dayIndex) +
      '"><span>' + h(dayNames[index].slice(0, 3)) + '</span><strong>' + formatDate(value, {day: "numeric"}) + '</strong><small>' +
      count + (count === 1 ? ' class' : ' classes') + '</small></button>';
  }).join("") + "</div>";
  const tools = '<div class="board-tools"><div class="legend"><span>Lecture</span><span>Lab</span><span>Moved occurrence</span></div><div class="actions">' +
    (draftShown && state.detail.current ? button("published-view", "View published") : "") +
    (admin() && version?.published ? button("edit-published", "Create edit draft", "review") : "") + "</div></div>";
  let body;
  if (!version) body = '<div class="panel-body">' + empty("No timetable yet", admin() ?
    "Create your room and class catalog, then generate the term." : "Your timetable appears here after publication.",
    admin() ? '<a class="button" href="#setup">Open campus setup</a>' : "") + '</div>';
  else if (view === "lanes") body = dateStrip + roomChart(dayItems, campusRooms, day, dayIndex, draftShown, chosen?.key);
  else if (view === "list") body = agenda(viewRows, dates);
  else body = weekGrid(viewRows, dates, draftShown);
  const board = '<section class="panel allocation-sheet" aria-label="Timetable board">' + controls + body + tools + "</section>";
  const missing = draftShown && version.missing.length ? panel("Unassigned sessions", "",
    '<div class="panel-body">' + version.missing.map(item => '<div class="list-item"><strong>' + h(item.name) +
      '</strong><p class="small muted">' + h(item.reason) + '</p>' + button("class", "Find a placement", "filter", "",
        'data-key="' + h(item.key) + '"') + "</div>").join("") + "</div>") : "";
  const rail = '<aside class="dispatch" aria-label="Timetable details">' +
    scheduleDetail(chosen, view === "lanes" ? day : chosen?.date ?? chosen?.dates.find(date => dates.includes(date)),
      state.selected === chosen?.key, draftShown) +
    (operator() ? '<div class="dispatch-summary"><span class="eyebrow">Selected week</span><p><strong>' + inWeek.length +
      '</strong> classes <span aria-hidden="true">/</span> <strong>' + new Set(inWeek.map(row => row.room)).size + '</strong> rooms</p></div>' : "") +
    (admin() ? '<div class="dispatch-actions"><h3>Schedule tools</h3>' +
      button("repair", "Preview a room closure", "rooms") + button("stress", "Run a stress test", "lab") +
      (state.detail.current ? link(termApi() + "/export.csv", "Export timetable CSV", "download") : "") + '</div>' : "") +
    '</aside>';
  return lead + '<div class="workbench"><div class="stack">' + board + missing + '</div>' + rail + "</div>";
}

function scheduleDetail(item, day, selected, draftShown) {
  const title = operator() ? (selected ? "Selected class" : "Class details") : "Next class";
  if (!item) return '<div class="dispatch-details"><span class="eyebrow">' + title + '</span><p class="muted">No class to inspect.</p></div>';
  return '<div class="dispatch-details"><div class="eyebrow">' + title + '</div><h2>' + h(item.title) + '</h2>' +
    '<div class="row">' + tag(item.section) + tag(item.kind + (item.batch ? ' ' + item.batch : ''), item.kind === "Lab" ? "green" : "") +
    '</div><dl><div><dt>When</dt><dd>' + (day ? h(formatDate(day, {weekday:"short", month:"short", day:"numeric"})) + '<br>' : '') +
    clock(item.start) + '–' + clock(item.end) + '</dd></div><div><dt>Where</dt><dd>' + h(item.room + ' · ' + item.building) +
    '</dd></div><div><dt>Teacher</dt><dd>' + h(rowName(item.teacher)) + '</dd></div></dl>' +
    (draftShown ? button("class", "Move or lock class", "filter", "", 'data-key="' + h(item.key) + '"') :
      (!operator() ? '<a class="button" href="#materials">Open course materials</a>' : '')) + '</div>';
}

function roomChart(rows, catalog, date, day, moving, selection) {
  const first = Math.min(480, ...rows.map(item => Math.floor(item.start / 60) * 60));
  const last = Math.max(1080, ...rows.map(item => Math.ceil(item.end / 60) * 60));
  const span = last - first;
  const position = minute => Math.round((minute - first) * 10000 / span) / 100;
  const uses = new Map();
  for (const item of rows) {
    if (!uses.has(item.room)) uses.set(item.room, []);
    uses.get(item.room).push(item);
  }
  const roomList = [...catalog];
  for (const [code, usage] of uses) {
    if (!catalog.some(room => room.code === code)) roomList.push({ code, name: usage[0].room_name, campus: usage[0].campus });
  }
  if (!roomList.length) return '<div class="panel-body">' + empty("No rooms in this view", "Select another campus or add room records.") + '</div>';
  const ticks = Array.from({length: span / 60}, (_, hour) => '<span data-plot-x="' + position(first + hour * 60) + '">' +
    clock(first + hour * 60) + '</span>').join('');
  const now = date === state.today && state.minute >= first && state.minute < last ?
    '<i class="plot-now" aria-hidden="true" data-plot-x="' + position(state.minute) + '"></i>' : '';
  const header = '<div class="plot-line plot-axis"><div class="plot-room">Teaching space</div><div class="plot-track" data-plot-span="' +
    span + '">' + ticks + now + '</div></div>';
  const lines = roomList.map(room => {
    const closed = (state.detail.catalog.closure ?? []).some(item => item.room === room.code && item.from <= date && item.through >= date)
      || (displayed().options.closures ?? []).some(item => item.room === room.code && item.from <= date && item.through >= date);
    const cards = (uses.get(room.code) ?? []).map(item => {
      const tone = item.once ? ' moved' : (item.kind === "Lab" ? ' practical' : ' lecture');
      return '<button type="button" class="plot-booking' + tone + '" aria-pressed="' + (item.key === selection) + '" data-action="inspect" data-key="' +
        h(item.key) + '" data-plot-x="' + position(item.start) + '" data-plot-w="' + (position(item.end) - position(item.start)) +
        '" draggable="' + moving + '" title="' + h(item.title + ' · ' + clock(item.start) + '–' + clock(item.end)) +
        '"><span>' + h(item.section + (item.batch ? ' · B' + item.batch : '')) + '</span><strong>' + h(item.title) + '</strong></button>';
    }).join('');
    return '<div class="plot-line"><div class="plot-room"><strong>' + h(room.code) + '</strong><small>' + h(room.name) + '</small></div>' +
      '<div class="plot-track plot-lane' + (closed ? ' is-closed' : '') + '" data-plot-span="' + span + '" data-first="' + first +
      '" data-day="' + day + '" data-room="' + h(room.code) + '">' + now + (closed ? '<span class="closed-label">Closed</span>' : '') + cards + '</div></div>';
  }).join('');
  return '<div class="plot-scroll" tabindex="0" aria-label="' + h("Room allocation for " + formatDate(date)) +
    '"><div class="room-plot">' + header + lines + '</div></div>';
}
function weekGrid(rows, dates, moving) {
  const first = Math.min(480, ...rows.map(item => Math.floor(item.start / 60) * 60));
  const last = Math.max(1080, ...rows.map(item => Math.ceil(item.end / 60) * 60));
  const hours = (last - first) / 60;
  const offset = value => Math.round((value - first) * 58 / 60);
  const headers = dates.map((date, index) => '<div class="grid-head' + (date === state.today ? " today" : "") +
    '"><b>' + h(dayNames[index].slice(0, 3)) + '</b><span>' + h(formatDate(date)) + "</span></div>").join("");
  const times = Array.from({ length: hours }, (_, hour) => '<span data-time-offset="' + (hour * 58 + 4) +
    '">' + clock(first + 60 * hour) + "</span>").join("");
  const columns = dates.map((date, day) => {
    const slots = rows.filter(item => item.dates.includes(date)).sort((left, right) => left.start - right.start || left.end - right.end);
    const lanes = [];
    const placed = slots.map(item => {
      let lane = lanes.findIndex(end => end <= item.start);
      if (lane < 0) lane = lanes.length;
      lanes[lane] = item.end;
      return [item, lane];
    });
    return '<div class="day-grid" data-day="' + day + '" data-first="' + first + '">' +
      placed.map(([item, lane]) => '<button type="button" data-action="class" data-key="' + h(item.key) +
        '" draggable="' + moving + '" class="class-card' + (item.once ? " changed" : item.kind === "Lab" ? " lab" : "") +
        '" data-card-offset="' + (offset(item.start) + 2) + '" data-card-height="' + Math.max(24, offset(item.end) - offset(item.start) - 4) +
        '" data-card-lane="' + lane + '" data-card-columns="' + lanes.length + '" title="' + h(item.title + " · " + item.room + " · " + clock(item.start)) + '">' +
        '<strong>' + h(item.title) + '</strong><span>' + h(item.room + " · " + item.kind + (item.batch ? " " + item.batch : "")) +
        '</span><span class="time">' + clock(item.start) + "–" + clock(item.end) + "</span></button>").join("") + "</div>";
  }).join("");
  return '<div class="timeline-scroll" tabindex="0" aria-label="Weekly timetable grid"><div class="week-grid" data-grid-hours="' + hours +
    '" data-grid-days="' + dates.length + '"><div class="grid-head"><small>Time</small></div>' + headers +
    '<div class="time-axis">' + times + "</div>" + columns + "</div></div>";
}
function agenda(rows, dates) {
  const items = dates.flatMap(date => rows.filter(row => row.dates.includes(date))
    .sort((left, right) => left.start - right.start).map(row => [h(formatDate(date)), h(clock(row.start)),
      h(row.title), h(row.room + " · " + row.building), h(row.kind)]));
  return items.length ? table(["Date", "Time", "Class", "Room", "Type"], items) :
    '<div class="panel-body">' + empty("No classes this week", "Use the week controls to see a different week.") + "</div>";
}
function setupPage() {
  const kinds = admin() ? [["room", "Rooms"], ["section", "Sections"], ["staff", "Availability"],
    ["closure", "Closures"], ["people", "Accounts"], ["enrollments", "Enrollments"]] : [["section", "Sections"]];
  if (!kinds.some(([value]) => value === state.catalogTab)) state.catalogTab = kinds[0][0];
  const tab = state.catalogTab;
  const tabControl = '<div class="segmented" aria-label="Data categories">' + kinds.map(([value, label]) =>
    '<button type="button" data-action="catalog-tab" data-value="' + value + '" aria-pressed="' + (value === tab) +
    '">' + h(label) + "</button>").join("") + "</div>";
  const catalog = state.detail.catalog[tab] || [];
  const descriptors = {
    room: ["Add room", ["Room", "Location", "Capacity", "Equipment", "Actions"], room => [
      '<strong>' + h(room.name) + '</strong><span class="small muted">' + h(room.code) + "</span>",
      h(room.campus + " · " + room.building), h(room.capacity), h(room.features.join(", ") || "—")]],
    section: ["Add section", ["Section", "Instructor", "Weekly meetings", "Expected seats", "Actions"], row => [
      '<strong>' + h(row.name) + '</strong><span class="small muted">' + h(row.code + " · " + row.department) + "</span>",
      h(rowName(row.teacher)), h(row.lectures + " lecture · " + row.labs + " lab/batch"), h(row.size)]],
    staff: ["Set availability", ["Instructor", "Days", "Available hours", "Actions"], row => [
      h(rowName(Number(row.code))), h(row.days.map(day => dayNames[day].slice(0, 3)).join(", ")),
      h(clock(row.opens) + "–" + clock(row.closes))]],
    closure: ["Add closure", ["Room", "From", "Through", "Reason", "Actions"], row => [
      h(row.room), h(row.from), h(row.through), h(row.reason || "—")]],
  };
  let content, actions;
  if (tab === "people") {
    actions = button("add-user", "Add account", "plus", "primary");
    content = table(["ID", "Name", "Email", "Portal", "Department"], people().map(person => [
      h(person.id), h(person.name), h(person.email), tag(roleLabel(person.role)), h(person.department || "—")]));
  } else if (tab === "enrollments") {
    actions = button("catalog-import", "Import CSV", "download") + button("add-enrollment", "Enroll student", "plus", "primary");
    content = table(["Student", "Section", "Actions"], state.detail.enrollments.map(item => [
      h(people().find(person => person.id === item.user_id)?.name ?? item.user_id), h(item.section),
      button("remove-enrollment", "Remove", "", "danger", 'data-user="' + item.user_id + '" data-code="' + h(item.section) + '"')]));
  } else {
    const [add, columns, rowFields] = descriptors[tab];
    actions = (["room", "section"].includes(tab) ? button("catalog-import", "Import CSV", "download") : "") +
      button("catalog-edit", add, "plus", "primary");
    content = catalog.length ? table(columns, catalog.map(row => [...rowFields(row),
      '<div class="actions">' + button("catalog-edit", "Edit", "", "", 'data-code="' + h(row.code) + '"') +
      button("catalog-delete", "Remove", "", "danger", 'data-code="' + h(row.code) + '"') + "</div>"])) :
      '<div class="panel-body">' + empty("No records yet", "Add an entry to build this term’s inputs.") + "</div>";
  }
  return hero(termName(), "Campus setup", "Enter rooms, class requirements, and bookings once. Reuse the catalog when a new term starts.",
    admin() ? button("add-term", "New term", "plus", "accent") : "") +
    panel("Academic catalog", h(state.detail.term.starts) + " to " + h(state.detail.term.ends),
      '<div class="toolbar">' + tabControl + "</div>" + content, actions);
}
function roomPage() {
  const campuses = [...new Set(rooms().map(room => room.campus))];
  const list = rooms().filter(room => !state.roomCampus || room.campus === state.roomCampus);
  return hero(termName(), "Room finder", "Browse teaching spaces by campus, equipment, and current availability.",
    admin() ? button("repair", "Preview a closure", "rooms", "accent") : "") +
    panel("Teaching spaces", list.length + " rooms", '<div class="panel-body card-grid">' +
      (list.length ? list.map(room => {
        const closed = (state.detail.catalog.closure ?? []).some(item =>
          item.room === room.code && item.from <= state.today && item.through >= state.today);
        const status = state.detail.room_states?.[room.code] ?? "Unpublished";
        return '<article class="tile room-card"><div class="row"><span class="technical small">' + h(room.code) + "</span>" +
          tag(closed ? "Closed today" : status, closed ? "pink" : status === "Available now" ? "green" : "") +
          "</div><h3>" + h(room.name) + '</h3><p class="small muted">' + h(room.campus + " · " + room.building +
            (room.floor ? " · Floor " + room.floor : "")) + "</p><strong>" + h(room.capacity) + " seats</strong><div class=\"row\">" +
          room.features.map(value => tag(value)).join("") + "</div></article>";
      }).join("") : empty("No rooms found", "Choose another campus or add rooms to the catalog.")) + "</div>",
    '<select id="room-campus" class="compact" aria-label="Filter rooms by campus">' +
    opts([["", "All campuses"], ...campuses.map(name => [name, name])], state.roomCampus) + "</select>");
}
function reviewPage() {
  const rows = state.versions.map(ver => [h(ver.title), tag(ver.published ?
    (ver.id === state.detail.term.current_id ? "Current" : "Published") : "Draft", ver.published ? "green" : ""),
    h(ver.count), h(ver.missing.length), h(formatStamp(ver.created)), '<div class="actions">' +
    button("load-version", "Open", "", "", 'data-id="' + ver.id + '"') +
    button("compare-pick", state.compare.includes(ver.id) ? "Selected" : "Compare", "", "", 'data-id="' + ver.id + '"') + "</div>"]);
  return hero(termName(), "Drafts & history", "Review saved drafts, compare changes, and trace publication activity.",
    button("generate", "Generate timetable", "bolt", "accent")) +
    panel("Schedule versions", "Opening a draft does not change the published timetable.",
      rows.length ? table(["Version", "Status", "Assigned", "Unassigned", "Created", "Actions"], rows) :
        '<div class="panel-body">' + empty("No saved versions", "Run the scheduler to create a draft.") + "</div>",
      state.compare.length === 2 ? button("compare-open", "Compare two versions", "review", "primary") : "") +
    panel("Recent activity", "", state.audit.length ? table(["Action", "By", "When"], state.audit.map(item =>
      [h(item.action), h(item.actor), h(formatStamp(item.at))])) :
      '<div class="panel-body">' + empty("No activity yet", "Term edits and publication will appear here.") + "</div>");
}
function labPage() {
  const result = state.run?.result;
  let report = "";
  if (result?.baseline) {
    report = panel("Algorithm comparison", "Same timetable inputs for both runs.",
      table(["Algorithm", "Assigned", "Unassigned", "Placement cost", "Runtime"], [
        ["CP-SAT · " + h(result.solver), h(result.assigned), h(result.missing.length), h(result.cost), h(result.seconds + " s")],
        ["Greedy hardest-first", h(result.baseline.assigned), h(result.baseline.unassigned), h(result.baseline.cost), h(result.baseline.seconds + " s")],
      ]), button("open-result", "Open generated draft"));
  } else if (result?.scenarios) {
    report = panel("Closure stress test", "Greedy repair estimates for single-day closures in up to eight heavily used rooms.",
      table(["Room", "Test date", "Affected meetings", "Without a greedy placement"], result.scenarios.map(item =>
        [h(item.room), h(item.date), h(item.affected), h(item.unassigned)])));
  } else if (result?.version_id) {
    report = panel("Latest solver run", "", '<div class="panel-body"><p>' + h(result.assigned) + " placements · " +
      h(result.missing.length) + ' unassigned · ' + h(result.seconds) + " s</p></div>", button("open-result", "Open draft"));
  }
  return hero(termName(), "Scheduling lab", "Try a closure, test room resilience, and compare scheduling algorithms.") +
    '<div class="card-grid">' +
    [["Repair a timetable", "Close a teaching space for a date range and inspect the minimum set of affected meetings.", "repair", "Preview closure", "rooms"],
     ["Stress-test rooms", "Test single-day outages in busy rooms and see where the timetable has limited alternatives.", "stress", "Run stress test", "lab"],
     ["Compare algorithms", "Measure CP-SAT against hardest-first greedy on the same campus data.", "benchmark", "Run comparison", "bolt"]]
      .map(([title, text, action, label, graphic]) => '<article class="panel room-card"><h3>' + title + '</h3><p class="muted">' +
        text + "</p><div>" + button(action, label, graphic, "primary") + "</div></article>").join("") +
    "</div>" + report;
}
function materialsPage() {
  return hero(termName(), teacher() ? "Teaching materials" : "Course materials",
    teacher() ? "Publish a worksheet, slide deck, or class note to your section." : "Find notes and attachments your instructors shared.",
    teacher() ? button("note-edit", "Create note", "plus", "accent") : "") +
    panel("Materials library", "", '<div class="panel-body stack">' + (state.notes.length ? state.notes.map(item =>
      '<article class="tile"><div class="row">' + tag(item.section) + tag(item.published ? "Published" : "Draft", item.published ? "green" : "") +
      '</div><h3>' + h(item.title) + '</h3><p class="note-body">' + h(item.body) + '</p><div class="actions">' +
      (item.file ? link("/api/files/" + item.id, item.file, "download") : "") +
      (item.own ? button("note-edit", "Edit", "", "", 'data-id="' + item.id + '"') : "") + "</div></article>").join("") :
      empty("No materials yet", teacher() ? "Create a note and choose the section that should receive it." : "Published notes will appear here.")) +
    "</div>");
}
function requestsPage() {
  return hero(termName(), "Schedule requests",
    operator() ? "Review reported clashes, equipment issues, and class changes." : "Ask for a class change or flag a room or timetable issue.",
    operator() ? "" : button("request-add", "New request", "plus", "accent")) +
    panel("Request inbox", "", '<div class="panel-body stack">' + (state.detail.requests.length ? state.detail.requests.map(item =>
      '<article class="tile"><div class="row">' + tag(item.section) + tag(item.state, item.state === "approved" ? "green" : "") +
      '</div><h3>' + h(item.kind) + '</h3><p class="note-body">' + h(item.body) + "</p>" +
      (item.response ? '<p class="muted small">Response · ' + h(item.response) + "</p>" : "") +
      (operator() && item.state === "open" ? button("request-review", "Review request", "", "", 'data-id="' + item.id + '"') : "") +
      "</article>").join("") : empty("No requests", "Requests for this term will appear here.")) + "</div>");
}
function alertsPage() {
  return hero("Inbox", "Notifications", "Schedule changes, course materials, and request decisions.") +
    panel("Recent alerts", "", '<div class="panel-body">' + (state.alerts.length ? state.alerts.map(item =>
      '<article class="list-item"><div class="row"><h3>' + h(item.title) + '</h3>' +
      (item.read ? "" : tag("Unread", "green")) + '<small class="muted">' + h(formatStamp(item.created)) +
      '</small></div><p class="note-body">' + h(item.body) + '</p><div class="actions">' +
      button("notice-open", "Open", "", "", 'data-id="' + item.id + '"') +
      (item.read ? "" : button("notice-read", "Mark read", "", "", 'data-id="' + item.id + '"')) + "</div></article>").join("") :
      empty("You’re all caught up", "New alerts will appear when your timetable or class materials change.")) + "</div>",
    state.alerts.some(item => !item.read) ? button("notice-all", "Mark all read") : "");
}
function accountPage() {
  return hero(roleLabel(state.user.role), state.user.name, state.user.email, button("logout", "Sign out", "logout", "quiet")) +
    panel("Notification preferences", "In-app schedule alerts are always available in your inbox.",
      '<div class="panel-body"><form data-form="account"><label class="check"><input type="checkbox" name="email_alerts"' +
      (state.user.email_alerts ? " checked" : "") + '> Email schedule changes when campus email is enabled</label>' +
      '<label class="field">Class reminders<select name="reminder_minutes">' +
      opts([[0, "Off"], [15, "15 minutes before"], [30, "30 minutes before"], [60, "1 hour before"], [120, "2 hours before"]],
        state.user.reminder_minutes) + '</select></label><div class="fields"><label class="field">Current password<input name="password" type="password" autocomplete="current-password"></label>' +
      '<label class="field">New password<input name="new_password" type="password" minlength="12" maxlength="128" autocomplete="new-password"></label></div>' +
      '<div class="error" role="alert"></div><div><button type="submit" class="button primary">Save settings</button></div></form></div>');
}


function insightsPage() {
  const report = state.insights;
  const dashboard = report?.available ?
    panel("Cohort timetable health", "Term totals for early starts, late finishes, long gaps, and trips between campuses.",
      table(["Cohort", "Teaching days", "Before 09:00", "After 17:00", "Gaps ≥ 90 min", "Campus changes"],
        report.groups.map(item => [h(item.group), item.days, item.early, item.late, item.gap, item.travel]))) +
    panel("Room usage", "Seat fit is the average share of capacity required, weighted by class time.",
      table(["Room", "Meetings", "Booked hours", "Seat fit"], report.rooms.map(item =>
        [h(item.room), item.occurrences, item.hours, item.seat_fit === null ? "—" : item.seat_fit + "%"]))) +
    panel("Blocked elective combinations", "Aggregated interest from elective selections.",
      report.electives.length ? table(["First section", "Second section", "Students interested"],
        report.electives.map(item => [h(item.first), h(item.second), item.demand])) :
        '<div class="panel-body">' + empty("No blocked combinations reported", "Student elective selections will appear here as aggregate counts.") + "</div>") :
    empty("Publish to see timetable metrics", "The enrollment forecast is available before publication.");
  return hero(termName(), "Campus insights", "See who gets the longest gaps, where room capacity is tight, and which electives clash.",
    button("capacity", "Forecast enrollment", "lab", "accent")) + dashboard;
}
function electivesPage() {
  const result = state.electives;
  if (!result) return hero(termName(), "Elective planner", "Choose courses you may want to take.");
  const choices = result.sections.map(item => '<label class="tile check"><input type="checkbox" name="section" value="' + h(item.code) +
    '"' + (result.chosen.includes(item.code) ? " checked" : "") + '><span><strong>' + h(item.name) +
    '</strong><br><small class="muted">' + h(item.code + " · " + item.department) + "</small></span></label>").join("");
  const report = result.has_timetable ? (result.conflicts.length ?
    table(["First class", "Clashes with", "Example date"], result.conflicts.map(item =>
      [h(item.first_name), h(item.second_name), h(formatDate(item.date))])) :
      '<div class="panel-body">' + empty("No overlap found for your saved selections", "Check again after any timetable changes.") + "</div>") :
    '<div class="panel-body">' + empty("No published timetable yet", "Save your choices now and check again after publication.") + "</div>";
  return hero(termName(), "Elective planner", "Check possible electives against your enrolled classes and each other.") +
    panel("Candidate electives", "Select up to 12 sections to check. This saves your interest and does not enroll you.",
      '<div class="panel-body"><form data-form="electives"><div class="card-grid">' + choices +
      '</div><div class="error" role="alert"></div><div><button type="submit" class="button primary">Save and check electives</button></div></form></div>') +
    panel("Combination results", "", report);
}
