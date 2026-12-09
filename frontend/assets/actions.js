"use strict";

const fields = {
  room: [["code", "Room code", "text"], ["name", "Room name", "text"], ["campus", "Campus", "text"],
    ["building", "Building", "text"], ["floor", "Floor", "optional"], ["capacity", "Seat count", "number"],
    ["features", "Equipment and features", "optional", "Separate with commas. Include step-free where applicable."],
    ["days", "Weekdays", "text", "0 Monday through 5 Saturday.", "0,1,2,3,4"],
    ["opens", "Opens", "time", "", "08:00"], ["closes", "Closes", "time", "", "18:00"]],
  section: [["code", "Section code", "text"], ["name", "Course name", "text"], ["department", "Department", "text"],
    ["teacher", "Primary instructor", "teachers"], ["lab_staff", "Lab instructor account IDs", "optional", "Optional. Use comma-separated teacher IDs."],
    ["group", "Cohort", "optional"], ["size", "Expected students", "number"], ["lectures", "Lectures per week", "number", "", 2],
    ["lecture_length", "Lecture minutes", "number", "", 60], ["labs", "Labs per batch per week", "number", "", 1],
    ["lab_length", "Lab minutes", "number", "", 120], ["batch", "Max lab batch size", "number", "", 30],
    ["features", "Lecture features", "optional", "Separate with commas."], ["lab_features", "Lab features", "optional", "", "computers"],
    ["pattern", "Week pattern", [["weekly", "Every week"], ["odd", "Odd weeks"], ["even", "Even weeks"]]]],
  staff: [["code", "Instructor", "teachers"], ["days", "Weekdays", "text", "0 Monday through 5 Saturday.", "0,1,2,3,4"],
    ["opens", "Available from", "time", "", "08:00"], ["closes", "Available until", "time", "", "18:00"]],
  closure: [["code", "Closure record code", "text"], ["room", "Room", "rooms"], ["from", "Start date", "date"],
    ["through", "End date", "date"], ["reason", "Reason", "optional"]],
};

function field(key, label, type = "text", value = "", help = "") {
  const inputName = ' name="' + h(key) + '"';
  const choice = Array.isArray(type) ? type : type === "teachers" ? people().filter(item => item.role === "teacher")
    .map(item => [item.id, item.name + " · " + item.id]) :
    type === "rooms" ? rooms().map(item => [item.code, item.code + " · " + item.name]) : null;
  let control;
  if (choice) control = "<select" + inputName + " required>" + opts(choice, value) + "</select>";
  else if (type === "textarea") control = '<textarea' + inputName + ' rows="4" required>' + h(value) + "</textarea>";
  else control = '<input' + inputName + ' type="' + (type === "optional" ? "text" : h(type)) +
    '" value="' + (type === "file" ? "" : h(value)) + '"' +
    (type !== "optional" ? " required" : "") + (type === "time" ? ' step="1800"' : "") +
    (type === "password" ? ' minlength="12" maxlength="128" autocomplete="new-password"' : "") +
    ">";
  return '<label class="field' + (type === "textarea" ? " wide" : "") + '">' + h(label) + control +
    (help ? "<small>" + h(help) + "</small>" : "") + "</label>";
}
function formDialog(title, name, inputs, submit, attributes = "", before = "") {
  modal(title, before + '<form data-form="' + name + '" ' + attributes + '><div class="fields">' + inputs +
    '</div><div class="error" role="alert"></div><div class="actions"><button class="button primary" type="submit">' +
    h(submit) + "</button>" + button("close", "Cancel") + "</div></form>");
}
function catalogDialog(code) {
  const kind = state.catalogTab;
  const row = (state.detail.catalog[kind] || []).find(item => item.code === code);
  const inputs = fields[kind].map(([key, label, type, help, fallback]) => {
    let value = row?.[key] ?? fallback ?? "";
    if (key === "department" && !admin() && kind === "section") value = state.user.department;
    if (value !== "" && type === "time" && typeof value === "number") value = clock(value);
    if (key === "code" && row) return '<input type="hidden" value="' + h(row.code) + '" name="code"><div><span class="eyebrow">Code</span><p>' + h(row.code) + "</p></div>";
    return field(key, label, type, value, help);
  }).join("");
  formDialog(row ? "Edit " + kind : "Add " + (kind === "staff" ? "instructor availability" : kind),
    "catalog", inputs, "Save", 'data-kind="' + kind + '"');
}
function termDialog() {
  formDialog("New academic term", "term",
    field("name", "Term name", "text", "", "For example, Spring 2027.") +
    field("copy", "Reuse earlier catalog", [["", "Start with an empty catalog"], ...state.terms.map(term => [term.id, term.name])]) .replace(" required", "") +
    field("starts", "First day", "date", state.today) + field("ends", "Last day", "date", offsetDate(state.today, 90)) +
    field("holidays", "Holiday dates", "optional", "", "Comma-separated YYYY-MM-DD dates.") +
    field("travel", "Inter-campus travel minutes", "number", 30), "Create term");
}
function runDialog(mode) {
  const names = { generate: "Generate timetable", repair: "Preview room closure", benchmark: "Compare algorithms", stress: "Stress-test published timetable" };
  if (["repair", "stress"].includes(mode) && !state.detail.current) {
    notify("Publish a timetable first.");
    return;
  }
  if (mode === "repair" && !rooms().length) { notify("Add a room first."); return; }
  const date = state.today < state.detail.term.starts ? state.detail.term.starts :
    state.today > state.detail.term.ends ? state.detail.term.ends : state.today;
  const details = mode === "repair" ?
    field("room", "Unavailable room", "rooms") + field("reason", "Reason", "optional") +
    field("from", "From", "date", date) + field("through", "Through", "date", date) :
    field("prefer", "Optimization preference", [["balanced", "Balanced"], ["compact", "Earlier time slots"], ["capacity", "Seat utilization"]]);
  formDialog(names[mode], "run", details + field("title", "Run name", "optional", names[mode]) +
    (mode === "stress" ? "" : field("limit", "Solver time limit in seconds", "number", 15, "2 to 120 seconds.")),
    "Start run", 'data-mode="' + mode + '"', state.locked.size && mode === "generate" ?
      '<p class="small muted">' + state.locked.size + " locked classes will retain their current placements.</p>" : "");
}
function showRun() {
  const run = state.run;
  if (!run) return;
  const labels = { queued: "Queued for the scheduling worker.", running: "Searching for placements.",
    done: "Run complete.", failed: "The run could not finish.", cancelled: "Run cancelled." };
  modal("Scheduling run #" + run.id, '<div class="stack"><p>' + h(labels[run.state]) + "</p>" +
    (run.result?.error ? '<div class="error">' + h(run.result.error) + "</div>" : "") +
    (run.result?.solver ? '<p class="muted">' + h(run.result.solver) + " · " + run.result.assigned +
      " assigned · " + run.result.missing.length + " unassigned · " + h(run.result.seconds) + " s</p>" : "") +
    '<div class="actions">' + (["queued", "running"].includes(run.state) ? button("cancel-run", "Cancel run", "", "danger") : "") +
    (run.result?.version_id ? button("open-result", "Open draft", "board", "primary") : "") +
    (run.result?.scenarios || run.result?.baseline ? button("view-report", "View report", "lab") : "") + "</div></div>");
}
let pollTimer;
async function pollRun() {
  clearTimeout(pollTimer);
  if (!state.run || !["queued", "running"].includes(state.run.state)) return;
  const id = state.run.id;
  const term = state.run.term;
  try {
    const response = await api("/api/term/" + term + "/jobs/" + id);
    if (state.run?.id !== id) return;
    state.run = { ...response, term };
    if (["queued", "running"].includes(state.run.state)) {
      pollTimer = setTimeout(pollRun, 1800);
    } else {
      notify("Scheduling run " + state.run.state + ".");
      if (dialog.open && document.querySelector("#dialog-title")?.textContent === "Scheduling run #" + id) showRun();
      await refreshAlerts();
      if (state.page === "review") await loadExtras();
      renderer();
    }
  } catch (error) {
    notify(error.message);
    pollTimer = setTimeout(pollRun, 5000);
  }
}

function classDialog(key, proposed = null) {
  const item = displayed()?.entries.find(row => row.key === key);
  const missing = displayed()?.missing.find(row => row.key === key);
  if (!item && !missing) return;
  const editable = admin() && state.version && !state.version.published;
  const info = item ? '<div class="row">' + tag(item.section) + tag(item.kind, item.kind === "Lab" ? "green" : "") +
    '</div><p>' + h(dayNames[item.day] + " · " + clock(item.start) + "–" + clock(item.end)) + '</p><p>' +
    h(item.room + " · " + item.building + " · " + rowName(item.teacher)) + '</p><p class="small muted">' +
    (item.once ? h(item.once) : item.dates.length + " scheduled occurrences") + "</p>" :
    '<p class="muted">' + h(missing.reason) + "</p>";
  if (!editable) {
    modal(item?.title ?? missing.name, '<div class="stack">' + info +
      (!operator() && item ? '<a class="button" href="#materials">Open course materials</a>' : "") + "</div>");
    return;
  }
  const selected = proposed ?? item;
  formDialog(item?.title ?? missing.name, "move",
    field("room", "Room", "rooms", selected?.room) +
    field("day", "Day", dayNames.map((day, index) => [index, day]), selected?.day ?? 0) +
    field("start", "Start", "time", clock(selected?.start ?? 540)),
    "Move class", 'data-key="' + h(key) + '"',
    '<div class="stack">' + info + '<div class="actions">' +
    button("alternatives", "Find valid placements", "filter", "", 'data-key="' + h(key) + '"') +
    (item ? button("lock", state.locked.has(key) ? "Unlock class" : "Lock for next run", "", "", 'data-key="' + h(key) + '"') :
      button("swap-chain", "Find a swap chain", "lab", "", 'data-key="' + h(key) + '"')) +
    '</div><div id="placements"></div></div>');
}
function noteDialog(id) {
  const item = state.notes.find(note => note.id === id);
  if (!state.detail.sections.length) { notify("You need an assigned section before creating a note."); return; }
  formDialog(item ? "Edit materials" : "Create materials", "note",
    (item ? '<input type="hidden" name="section" value="' + h(item.section) + '"><div><span class="eyebrow">Section</span><p>' + h(item.section) + "</p></div>" :
      field("section", "Section", state.detail.sections.map(code => [code, code]))) +
    field("title", "Title", "text", item?.title) +
    '<label class="field wide">Notes<textarea name="body" rows="5">' + h(item?.body) + "</textarea></label>" +
    '<label class="field wide">Attachment<input type="file" name="file" accept=".pdf,.docx,.pptx"><small>' +
    h(item?.file ? "Current file: " + item.file : "PDF, DOCX, or PPTX up to " + state.attachment_limit_mb + " MB.") + "</small></label>" +
    '<label class="check"><input type="checkbox" name="publish" value="1"' + (item?.published ? " checked" : "") +
    '> Publish to this section</label>', "Save materials", 'data-id="' + (id || "") + '"');
}
function requestDialog(id) {
  if (id) {
    const item = state.detail.requests.find(request => request.id === id);
    formDialog("Review " + item.kind, "resolve", field("state", "Decision", [["approved", "Approve"], ["declined", "Decline"]]) +
      field("response", "Reply", "textarea"), "Send decision", 'data-id="' + id + '"', '<p class="note-body">' + h(item.body) + "</p>");
  } else {
    formDialog("New request", "request", field("section", "Section", state.detail.sections.map(code => [code, code])) +
      field("kind", "Request type", (teacher() ? ["Swap request", "Makeup class", "Equipment request", "Availability"] :
        ["Timetable conflict", "Room issue"]).map(name => [name, name])) + field("body", "Details", "textarea"), "Send request");
  }
}
function publishDialog() {
  const run = state.version;
  modal("Publish " + run.title, '<div class="stack"><p>' + run.count +
    " placements will be checked against the latest campus data. Affected students and teachers will receive an in-app update.</p>" +
    (run.options.closures?.length ? '<p class="small muted">The room closure will be saved with this timetable.</p>' : "") +
    (run.missing.length ? '<div class="error">Resolve ' + run.missing.length + " unassigned sessions before publishing.</div>" : "") +
    '<form data-form="publish"><div class="error" role="alert"></div><div class="actions"><button class="button primary" type="submit"' +
    (run.missing.length ? " disabled" : "") + ">Publish timetable</button>" + button("close", "Cancel") + "</div></form></div>");
}
async function compareDialog() {
  const [left, right] = await Promise.all(state.compare.map(id => api(termApi() + "/version/" + id)));
  const byOccurrence = version => new Map(version.entries.flatMap(row =>
    row.dates.map(date => [(row.origin ?? row.key) + "|" + date, { ...row, date }])));
  const before = byOccurrence(left), after = byOccurrence(right);
  const changed = [...new Set([...before.keys(), ...after.keys()])].map(key => [before.get(key), after.get(key)])
    .filter(([one, two]) => !one || !two || one.room !== two.room || one.start !== two.start || one.end !== two.end);
  modal("Compare versions", '<div class="stack"><p>' + h(left.title) + " → " + h(right.title) + '</p><p class="muted">' +
    changed.length + " changed occurrences.</p>" + (changed.length ? table(["Class", "Date", "Before", "After"], changed.slice(0, 120)
      .map(([one, two]) => [h((one || two).title), h((one || two).date),
        h(one ? one.room + " · " + clock(one.start) : "Unscheduled"), h(two ? two.room + " · " + clock(two.start) : "Removed")])) : "") +
    (changed.length > 120 ? "<p>Showing the first 120 changes.</p>" : "") + "</div>");
}
async function refreshAlerts() {
  if (!state.user) return;
  state.alerts = (await api("/api/notices")).notices;
}
async function loadExtras() {
  if (!state.detail) return;
  if (state.page === "review") {
    const { versions, audit } = await api(termApi() + "/versions");
    state.versions = versions;
    state.audit = audit;
  }
  if (state.page === "materials") state.notes = (await api(termApi() + "/notes")).notes;
  if (state.page === "insights") state.insights = await api(termApi() + "/insights");
  if (state.page === "electives") state.electives = await api(termApi() + "/electives");
}
let loadToken = 0;
async function refresh(useURL = false) {
  const token = ++loadToken;
  const initial = await api("/api/session");
  if (token !== loadToken) return;
  csrf = initial.csrf;
  if (!initial.user) {
    state.user = null;
    state.detail = null;
    renderer();
    return;
  }
  Object.assign(state, initial);
  if (useURL) {
    const value = Number(new URLSearchParams(location.search).get("term"));
    if (state.terms.some(term => term.id === value) && state.term !== value) {
      state.term = value;
      state.version = null;
      state.offset = 0;
      state.day = null;
      state.selected = "";
      state.laneCampus = "";
      state.locked.clear();
    }
  }
  if (!state.terms.some(term => term.id === state.term)) state.term = state.terms[0]?.id ?? null;
  const page = location.hash.slice(1);
  state.page = [...visiblePages(), "account"].includes(page) ? page : "board";
  const [detail, alerts] = await Promise.all([state.term ? api(termApi()) : null, api("/api/notices")]);
  if (token !== loadToken) return;
  state.detail = detail;
  state.alerts = alerts.notices;
  state.problem = "";
  await loadExtras();
  if (token === loadToken) renderer();
}
function openPage(name) {
  if (location.hash === "#" + name) { state.page = name; renderer(); }
  else location.hash = name;
}
async function openVersion(id) {
  state.version = await api(termApi() + "/version/" + id);
  state.locked.clear();
  if (dialog.open) dialog.close();
  openPage("board");
}

const actions = {
  portal(element) { state.portal = element.dataset.value; loginPage(); },
  close() { dialog.close(); },
  refresh() { return refresh(true); },
  profile() { openPage("account"); },
  async logout() { await api("/api/logout", "POST", {}); location.assign("/"); },
  "add-term": termDialog,
  "add-user"() {
    formDialog("Add campus account", "user", field("name", "Full name") + field("email", "Campus email", "email") +
      field("role", "Portal", [["student", "Student"], ["teacher", "Teacher"], ["scheduler", "Department scheduler"], ["admin", "Campus admin"]]) +
      field("department", "Department", "optional") + field("password", "Initial password", "password"), "Create account");
  },
  "add-enrollment"() {
    formDialog("Enroll student", "enrollment", field("user_id", "Student", people().filter(item => item.role === "student")
      .map(item => [item.id, item.name])) + field("section", "Section", sections().map(item => [item.code, item.code + " · " + item.name])), "Enroll");
  },
  "remove-enrollment"(element) {
    formDialog("Remove enrollment", "remove-enrollment", "", "Remove",
      'data-user="' + h(element.dataset.user) + '" data-code="' + h(element.dataset.code) + '"',
      "<p>This removes future access to the section’s materials and updates the roster for the next scheduling run.</p>");
  },
  "catalog-tab"(element) { state.catalogTab = element.dataset.value; renderer(); },
  "catalog-edit"(element) { catalogDialog(element.dataset.code); },
  "catalog-delete"(element) {
    formDialog("Remove " + element.dataset.code, "catalog-delete", "", "Remove", 'data-code="' + h(element.dataset.code) + '"',
      "<p>This changes the catalog used for future runs.</p>");
  },
  "catalog-import"() {
    const key = state.catalogTab;
    const headers = key === "enrollments" ? "code,user_id" : fields[key].map(([key]) => key).join(",");
    modal("Import " + key + " CSV", '<form data-form="import" data-type="' + key + '"><p class="small muted">Expected headers</p>' +
      '<p class="technical small note-body">' + h(headers) + '</p><label class="field">CSV file<input type="file" name="file" accept=".csv,text/csv" required></label>' +
      '<div class="error" role="alert"></div><p class="small muted" id="import-status"></p><div class="actions">' +
      '<button type="submit" class="button" name="preview" value="1">Validate CSV</button><button type="submit" class="button primary" name="preview" value="0">Import</button></div></form>');
  },
  generate() { runDialog("generate"); }, repair() { runDialog("repair"); },
  stress() { runDialog("stress"); }, benchmark() { runDialog("benchmark"); },
  "run-status": showRun,
  async "cancel-run"() {
    await api("/api/term/" + state.run.term + "/jobs/" + state.run.id + "/cancel", "POST", {});
    await pollRun(); showRun();
  },
  "view-report"() { dialog.close(); openPage("lab"); },
  "open-result"() {
    if (state.run.term !== state.term) return notify("Switch to the term for this run to open its draft.");
    return openVersion(state.run.result.version_id);
  },
  "lane-day"(element) {
    state.day = Number(element.dataset.day);
    state.selected = "";
    renderer();
    root.querySelector('.date-strip [aria-pressed="true"]')?.focus({ preventScroll: true });
  },
  inspect(element) {
    const item = displayed()?.entries.find(row => row.key === element.dataset.key);
    const rail = root.querySelector(".dispatch-details");
    if (!item || !rail) return;
    state.selected = item.key;
    for (const booking of root.querySelectorAll(".plot-booking")) {
      booking.setAttribute("aria-pressed", String(booking.dataset.key === item.key));
    }
    const day = weekDates()[Number(element.closest(".plot-lane").dataset.day)];
    rail.outerHTML = scheduleDetail(item, day, true, Boolean(state.version && !state.version.published));
    if (matchMedia("(max-width: 1080px)").matches) {
      const detail = root.querySelector(".dispatch-details");
      detail.tabIndex = -1;
      detail.focus();
    }
  },
  "prev-week"() { state.offset -= 1; state.selected = ""; renderer(); },
  "next-week"() { state.offset += 1; state.selected = ""; renderer(); },
  today() { state.offset = 0; state.day = null; state.selected = ""; renderer(); },
  "published-view"() { state.version = null; state.locked.clear(); renderer(); },
  async "edit-published"() {
    state.version = await api(termApi() + "/version/" + displayed().id + "/fork", "POST", {});
    renderer(); notify("Draft created. You can now move classes and review changes.");
  },
  "load-version"(element) { return openVersion(Number(element.dataset.id)); },
  "compare-pick"(element) {
    const id = Number(element.dataset.id);
    state.compare = state.compare.includes(id) ? state.compare.filter(value => value !== id) : [...state.compare.slice(-1), id];
    renderer();
  },
  "compare-open": compareDialog,
  capacity() {
    if (!sections().length) return notify("Add a section before forecasting enrollment.");
    formDialog("Enrollment forecast", "capacity", field("section", "Section", sections().map(item => [item.code, item.name])) +
      field("size", "Projected students", "number", sections()[0].size), "Run forecast");
  },
  class(element) { classDialog(element.dataset.key); },
  lock(element) {
    const key = element.dataset.key;
    if (state.locked.has(key)) state.locked.delete(key); else state.locked.add(key);
    classDialog(key);
  },
  async alternatives(element) {
    const key = element.dataset.key;
    const value = await api(termApi() + "/version/" + state.version.id + "/move", "POST", { key, alternatives: true });
    const target = document.querySelector("#placements");
    if (!target) return;
    target.innerHTML = value.options.length ? '<div class="actions">' + value.options.slice(0, 8).map(item =>
      button("pick-slot", item.room + " · " + dayNames[item.day].slice(0, 3) + " " + clock(item.start), "", "",
        'data-key="' + h(key) + '" data-room="' + h(item.room) + '" data-day="' + item.day + '" data-start="' + item.start + '"')).join("") +
      "</div>" : '<p class="small muted">No unoccupied placement meets all constraints.</p>';
  },
  "pick-slot"(element) {
    classDialog(element.dataset.key, { room: element.dataset.room, day: Number(element.dataset.day), start: Number(element.dataset.start) });
  },
  async "swap-chain"(element) {
    const result = await api(termApi() + "/version/" + state.version.id + "/swap", "POST", { key: element.dataset.key });
    if (!result.moves.length) return notify("No one- or two-move swap chain was found.");
    modal("Review proposed swap chain", '<div class="stack">' + table(["Class", "Room", "Day", "Time"], result.moves.map(item =>
      [h(item.title), h(item.room), h(dayNames[item.day]), h(clock(item.start))])) +
      '<p>This proposal will be saved as a new draft for review.</p><form data-form="swap" data-key="' + h(element.dataset.key) +
      '"><div class="error" role="alert"></div><button class="button primary" type="submit">Save swap draft</button></form></div>');
  },
  publish: publishDialog,
  "note-edit"(element) { noteDialog(Number(element.dataset.id)); },
  "request-add"() { requestDialog(); },
  "request-review"(element) { requestDialog(Number(element.dataset.id)); },
  async "notice-read"(element) { await api("/api/notices/read", "POST", { id: Number(element.dataset.id) }); await refreshAlerts(); renderer(); },
  async "notice-all"() { await api("/api/notices/read", "POST", {}); await refreshAlerts(); renderer(); },
  async "notice-open"(element) {
    const item = state.alerts.find(notice => notice.id === Number(element.dataset.id));
    if (!item) return;
    await api("/api/notices/read", "POST", { id: item.id });
    if (item.url.startsWith("/") && !item.url.startsWith("//")) {
      history.pushState({}, "", item.url);
      await refresh(true);
    }
  },
};
const submitters = {
  async login(form, data) {
    const result = await api("/api/login", "POST", { ...data, portal: state.portal });
    csrf = result.csrf;
    await refresh(true);
    window.scrollTo(0, 0);
  },
  async term(form, data) {
    const { term } = await api("/api/terms", "POST", data);
    state.term = term.id; state.version = null; state.locked.clear(); state.offset = 0;
    return "Term created.";
  },
  async user(form, data) { await api("/api/users", "POST", data); return "Account created."; },
  async enrollment(form, data) { await api(termApi() + "/enrollments", "POST", data); return "Student enrolled."; },
  async "remove-enrollment"(form) {
    await api(termApi() + "/enrollments", "POST", { section: form.dataset.code, user_id: Number(form.dataset.user), remove: true });
    return "Enrollment removed.";
  },
  async catalog(form, data) {
    await api(termApi() + "/catalog/" + form.dataset.kind, "POST", data);
    state.version = null;
    return "Catalog saved.";
  },
  async "catalog-delete"(form) {
    await api(termApi() + "/catalog/" + state.catalogTab + "/" + encodeURIComponent(form.dataset.code), "DELETE");
    state.version = null;
    return "Catalog updated.";
  },
  async import(form, data, submitter) {
    const file = new FormData(form);
    const preview = submitter?.value === "1";
    file.set("preview", preview ? "1" : "0");
    const url = termApi() + (form.dataset.type === "enrollments" ? "/enrollments" : "/catalog/" + form.dataset.type);
    const result = await api(url, "POST", file);
    if (preview) { document.querySelector("#import-status").textContent = result.count + " rows passed validation."; return; }
    state.version = null;
    return "Imported " + result.count + " rows.";
  },
  async run(form, data) {
    const mode = form.dataset.mode;
    const payload = { ...data, mode, source_id: state.version?.id, locked: [...state.locked] };
    if (mode === "repair") payload.closure = { room: data.room, from: data.from, through: data.through, reason: data.reason };
    const job = await api(termApi() + "/jobs", "POST", payload);
    state.run = { ...job, term: state.term };
    sessionStorage.setItem("interval-run", JSON.stringify({ id: job.id, term: state.term }));
    showRun(); renderer(); pollRun();
  },
  async move(form, data) {
    state.version = await api(termApi() + "/version/" + state.version.id + "/move", "POST", { ...data, key: form.dataset.key });
    return "Class moved in a new draft.";
  },
  async swap(form) {
    const result = await api(termApi() + "/version/" + state.version.id + "/swap", "POST", { key: form.dataset.key, save: true });
    state.version = result.version;
    return "Swap saved as a new draft.";
  },
  async publish() {
    await api(termApi() + "/version/" + state.version.id + "/publish", "POST", {});
    state.version = null; state.locked.clear();
    return "Timetable published. Affected accounts have been notified.";
  },
  async note(form) {
    const record = new FormData(form);
    if (form.dataset.id) record.set("id", form.dataset.id);
    await api(termApi() + "/notes", "POST", record);
    return "Materials saved.";
  },
  async request(form, data) { await api(termApi() + "/requests", "POST", data); return "Request sent."; },
  async resolve(form, data) {
    await api(termApi() + "/requests/" + form.dataset.id, "POST", data);
    return "Decision sent.";
  },
  async account(form, data) {
    await api("/api/account", "POST", { ...data, email_alerts: Boolean(form.elements.email_alerts.checked) });
    return "Settings saved.";
  },
  async electives(form) {
    const selected = new FormData(form).getAll("section");
    state.electives = await api(termApi() + "/electives", "POST", { sections: selected });
    renderer(); notify("Elective choices checked.");
  },
  async capacity(form, data) {
    const result = await api(termApi() + "/capacity", "POST", data);
    modal("Forecast for " + result.section, '<div class="stack"><p>' + result.expected + ' projected students.</p><div class="tile">' +
      '<p><strong>Lab batches</strong> · ' + result.old_batches + ' current → ' + result.new_batches + ' projected</p>' +
      '<p><strong>Change in weekly lab sessions</strong> · ' + result.lab_meetings + '</p></div>' +
      (result.has_lectures ? '<p><strong>Eligible lecture rooms</strong> · ' + h(result.lecture_rooms.join(", ") || "None") + '</p>' : '') +
      (result.new_batches ? '<p><strong>Eligible lab rooms</strong> · ' + h(result.lab_rooms.join(", ") || "None") + '</p>' : '') + '</div>');
  },
};

document.addEventListener("click", event => {
  const element = event.target.closest("[data-action]");
  if (element) {
    const action = actions[element.dataset.action];
    if (!action) return;
    Promise.resolve().then(() => action(element)).catch(error => notify(error.message));
  } else if (dialog.open && event.target.closest('a[href^="#"]')) dialog.close();
});
document.addEventListener("submit", async event => {
  const form = event.target;
  const submit = submitters[form.dataset.form];
  if (!submit) return;
  event.preventDefault();
  const errorBox = form.querySelector(".error");
  if (errorBox) errorBox.textContent = "";
  if (event.submitter) event.submitter.disabled = true;
  try {
    const message = await submit(form, Object.fromEntries(new FormData(form)), event.submitter);
    if (message) {
      if (dialog.open) dialog.close();
      await refresh(false);
      notify(message);
    }
  } catch (error) {
    if (errorBox) errorBox.textContent = error.message;
    else notify(error.message);
  } finally {
    if (event.submitter) event.submitter.disabled = false;
  }
});
document.addEventListener("change", event => {
  const element = event.target;
  if (element.id === "term-choice") {
    state.term = Number(element.value); state.offset = 0; state.version = null; state.locked.clear();
    state.compare = []; state.roomCampus = ""; state.day = null; state.laneCampus = ""; state.selected = "";
    const local = new URL(location.href);
    local.searchParams.set("term", state.term);
    history.replaceState({}, "", local);
    refresh().catch(error => notify(error.message));
  }
  if (element.id === "board-filter") { state.filter = element.value; renderer(); }
  if (element.id === "board-view") { state.view = element.value; state.filter = ""; renderer(); }
  if (element.id === "lane-campus") { state.laneCampus = element.value; state.selected = ""; renderer(); }
  if (element.id === "room-campus") { state.roomCampus = element.value; renderer(); }
});
let dragKey = "";
document.addEventListener("dragstart", event => {
  const card = event.target.closest('.class-card[draggable="true"], .plot-booking[draggable="true"]');
  if (!card) return;
  dragKey = card.dataset.key;
  event.dataTransfer.effectAllowed = "move";
  event.dataTransfer.setData("text/plain", dragKey);
});
document.addEventListener("dragover", event => {
  const column = event.target.closest(".day-grid, .plot-lane");
  if (!column || !dragKey) return;
  event.preventDefault();
  column.classList.add("drag-over");
});
document.addEventListener("dragleave", event => {
  const column = event.target.closest(".day-grid, .plot-lane");
  if (column && !column.contains(event.relatedTarget)) column.classList.remove("drag-over");
});
document.addEventListener("dragend", () => {
  dragKey = "";
  document.querySelectorAll(".drag-over").forEach(column => column.classList.remove("drag-over"));
});
document.addEventListener("drop", event => {
  const column = event.target.closest(".day-grid, .plot-lane");
  if (!column || !dragKey) return;
  event.preventDefault();
  column.classList.remove("drag-over");
  const bounds = column.getBoundingClientRect();
  const minute = column.dataset.room ?
    (event.clientX - bounds.left) / bounds.width * Number(column.dataset.plotSpan) :
    (event.clientY - bounds.top) / 29 * 30;
  const start = Number(column.dataset.first) + Math.max(0, Math.floor(minute / 30)) * 30;
  const item = state.version.entries.find(row => row.key === dragKey);
  classDialog(dragKey, { room: column.dataset.room || item.room, day: Number(column.dataset.day), start });
});
window.addEventListener("hashchange", () => {
  if (location.hash !== "#main") refresh(true).catch(error => notify(error.message));
});
window.addEventListener("popstate", () => refresh(true).catch(error => notify(error.message)));

(async () => {
  try {
    await refresh(true);
    if (admin()) {
      const remembered = JSON.parse(sessionStorage.getItem("interval-run") || "null");
      if (remembered) {
        const result = await api("/api/term/" + remembered.term + "/jobs/" + remembered.id);
        state.run = { ...result, term: remembered.term };
        renderer(); pollRun();
      }
    }
  } catch (error) {
    if (state.user) { state.problem = error.message; renderer(); }
    else { loginPage(); notify(error.message); }
  }
})();
setInterval(async () => {
  if (!state.user || document.hidden || document.activeElement?.matches("input, textarea, select") || dialog.open) return;
  try {
    const unread = state.alerts.filter(item => !item.read).length;
    await refreshAlerts();
    if (state.alerts.filter(item => !item.read).length !== unread && state.page !== "account") await refresh(false);
  } catch (error) {
    if (error.status === 401) { state.user = null; renderer(); }
  }
}, 25000);
