"use strict";

const API_URL = window.APP_CONFIG.API_BASE_URL;
const token = sessionStorage.getItem("access_token");
const pageName = document.body.dataset.page;
const listElement = document.querySelector("#work-list");
const countElement = document.querySelector("#work-count");
const titleElement = document.querySelector("#work-title");
const subtitleElement = document.querySelector("#work-subtitle");
const panelElement = document.querySelector(".work-panel");

// Pages that list one kind of work and let the student add to it.
const EDITABLE_PAGES = {
    assignments: { kinds: ["assignment"], noun: "assignment" },
    examinations: { kinds: ["exam", "quiz"], noun: "examination" },
};

let deadlines = [];
let subjects = [];
let statusFilter = "upcoming";
const now = new Date();
let calendarMonth = new Date(now.getFullYear(), now.getMonth(), 1);

function goToLogin() {
    sessionStorage.removeItem("access_token");
    window.location.replace("login.html");
}

async function apiRequest(path, options = {}) {
    const headers = { Authorization: `Bearer ${token}`, ...options.headers };
    if (options.body) headers["Content-Type"] = "application/json";
    const response = await fetch(`${API_URL}${path}`, { ...options, headers });
    if (response.status === 401) {
        goToLogin();
        throw new Error("Your login expired. Please log in again.");
    }
    return response;
}

async function responseError(response, fallback) {
    const result = await response.json().catch(() => ({}));
    if (Array.isArray(result.detail)) return result.detail[0]?.msg || fallback;
    return result.detail || fallback;
}

function parseDate(value) {
    const [year, month, day] = value.split("-").map(Number);
    return new Date(year, month - 1, day);
}

function toDateKey(date) {
    return [
        date.getFullYear(),
        String(date.getMonth() + 1).padStart(2, "0"),
        String(date.getDate()).padStart(2, "0"),
    ].join("-");
}

function formatDate(value) {
    return new Intl.DateTimeFormat(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
    }).format(parseDate(value));
}

function daysFromToday(value) {
    const today = new Date();
    const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    return Math.round((parseDate(value) - start) / 86400000);
}

function capitalize(value) {
    return `${value[0].toUpperCase()}${value.slice(1)}`;
}

function statusLabel(item) {
    if (item.completed) return { text: "Complete", className: "success" };
    const days = daysFromToday(item.due_date);
    if (days < 0) return { text: `Overdue by ${-days} day${days === -1 ? "" : "s"}`, className: "danger" };
    if (days === 0) return { text: "Due today", className: "warning" };
    if (days === 1) return { text: "Due tomorrow", className: "warning" };
    return { text: `${days} days left`, className: "" };
}

function setMessage(text, isError = false) {
    let message = document.querySelector("#work-message");
    if (!message) {
        message = document.createElement("p");
        message.id = "work-message";
        message.className = "work-message";
        message.setAttribute("role", "status");
        message.setAttribute("aria-live", "polite");
        panelElement.before(message);
    }
    message.textContent = text;
    message.classList.toggle("error", isError);
}

async function setCompleted(item, completed) {
    try {
        const response = await apiRequest(`/api/deadlines/${item.id}`, {
            method: "PATCH",
            body: JSON.stringify({ completed }),
        });
        if (!response.ok) throw new Error(await responseError(response, "Could not update this item."));
        const updated = await response.json();
        deadlines = deadlines.map((entry) => entry.id === updated.id ? updated : entry);
        setMessage(completed ? `“${item.title}” marked complete.` : `“${item.title}” reopened.`);
        render();
    } catch (error) {
        setMessage(error.message, true);
    }
}

async function deleteItem(item) {
    const confirmed = await confirmDelete({
        title: `Delete “${item.title}”?`,
        description: `This ${item.kind} will be permanently deleted. This cannot be undone.`,
        confirmLabel: `Delete ${item.kind}`,
    });
    if (!confirmed) {
        setMessage(`Delete cancelled. “${item.title}” was kept.`);
        return;
    }
    try {
        const response = await apiRequest(`/api/deadlines/${item.id}`, { method: "DELETE" });
        if (!response.ok) throw new Error(await responseError(response, "Could not delete this item."));
        deadlines = deadlines.filter((entry) => entry.id !== item.id);
        setMessage(`“${item.title}” deleted.`);
        render();
    } catch (error) {
        setMessage(error.message, true);
    }
}

function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
}

function actionButton(label, icon, item, handler, className = "") {
    const button = element("button", `icon-button ${className}`.trim());
    button.type = "button";
    button.title = label;
    button.setAttribute("aria-label", `${label}: ${item.title}`);
    button.append(uiIcon(icon));
    button.addEventListener("click", handler);
    return button;
}

function createItem(item) {
    const row = element("tr", `work-item${item.completed ? " completed" : ""}`);

    const title = element("th", "work-title-cell");
    title.scope = "row";
    const kind = element("span", "work-kind");
    kind.append(element("i", `dot ${item.kind}`), capitalize(item.kind));
    title.append(element("strong", "", item.title), kind);

    const course = element("td", "work-course", item.course || "Personal");
    const due = element("td", "work-due", formatDate(item.due_date));

    const label = statusLabel(item);
    const status = element("td", "work-status-cell");
    status.append(element("span", `badge ${label.className}`.trim(), label.text));

    const priority = element("td", `work-priority ${item.priority}`, capitalize(item.priority));

    const actions = element("td", "work-item-actions");
    actions.append(
        actionButton(item.completed ? "Reopen" : "Mark complete", item.completed ? "undo" : "check",
            item, () => setCompleted(item, !item.completed)),
        actionButton("Delete", "trash", item, () => deleteItem(item), "danger"),
    );

    row.append(title, course, due, status, priority, actions);
    return row;
}

function createTable(items) {
    const table = element("table", "work-table");
    table.setAttribute("aria-label", titleElement.textContent);
    const head = element("thead");
    const headRow = element("tr");
    ["Title", "Course", "Due", "Status", "Priority", "Actions"].forEach((text) => {
        const cell = element("th", text === "Actions" ? "work-actions-head" : "", text);
        cell.scope = "col";
        headRow.append(cell);
    });
    head.append(headRow);
    const body = element("tbody");
    items.forEach((item) => body.append(createItem(item)));
    table.append(head, body);
    return table;
}

function showEmpty(message, { title = "Nothing here yet", action = null, icon = "assignment" } = {}) {
    let button = null;
    if (action) {
        button = element("button", "btn", action.label);
        button.type = "button";
        button.addEventListener("click", action.run);
    }
    listElement.replaceChildren(uiEmptyState({ title, text: message, icon, action: button }));
}

function renderList(items, emptyMessage, emptyOptions) {
    countElement.textContent = `${items.length} ${items.length === 1 ? "item" : "items"}`;
    listElement.className = "work-list";
    if (items.length === 0) {
        showEmpty(emptyMessage, emptyOptions);
        return;
    }
    listElement.replaceChildren(createTable(items));
}

function byDueDate(a, b) {
    return a.due_date.localeCompare(b.due_date);
}

function renderEditablePage(config) {
    const ofKind = deadlines.filter((item) => config.kinds.includes(item.kind));
    let items;
    if (statusFilter === "upcoming") {
        items = ofKind.filter((item) => !item.completed).sort(byDueDate);
    } else if (statusFilter === "completed") {
        items = ofKind.filter((item) => item.completed).sort((a, b) => byDueDate(b, a));
    } else {
        items = [...ofKind].sort(byDueDate);
    }
    const emptyMessages = {
        upcoming: `No upcoming ${config.noun}s. Add one above.`,
        completed: `No completed ${config.noun}s yet.`,
        all: `No ${config.noun}s yet. Add one above.`,
    };
    renderList(items, emptyMessages[statusFilter], {
        icon: config.noun === "assignment" ? "assignment" : "exam",
        action: statusFilter === "completed" ? null : {
            label: `Add ${config.noun}`,
            run: () => document.querySelector("#add-title").focus(),
        },
    });
}

// Course quizzes, midterms and finals that have a date, shaped like
// deadlines so the calendar can draw both the same way.
function courseAssessmentEvents() {
    return subjects.flatMap((subject) => subject.assessments
        .filter((assessment) => assessment.scheduled_date)
        .map((assessment) => ({
            title: `${subject.code || subject.name} ${assessment.title}`,
            course: subject.name,
            due_date: assessment.scheduled_date,
            kind: assessment.assessment_type === "quiz" ? "quiz" : "exam",
            completed: assessment.obtained_marks !== null,
        })));
}

function renderCalendar() {
    const year = calendarMonth.getFullYear();
    const month = calendarMonth.getMonth();
    const first = new Date(year, month, 1);
    const last = new Date(year, month + 1, 0);
    titleElement.textContent = new Intl.DateTimeFormat(undefined, {
        month: "long",
        year: "numeric",
    }).format(calendarMonth);
    const monthItems = [...deadlines, ...courseAssessmentEvents()].filter((item) => {
        const date = parseDate(item.due_date);
        return date.getFullYear() === year && date.getMonth() === month;
    });
    countElement.textContent = `${monthItems.length} ${monthItems.length === 1 ? "item" : "items"}`;
    listElement.className = "calendar-grid";
    listElement.replaceChildren();

    ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].forEach((day) => {
        const heading = document.createElement("div");
        heading.className = "calendar-weekday";
        heading.textContent = day;
        listElement.append(heading);
    });

    const mondayIndex = (first.getDay() + 6) % 7;
    for (let index = 0; index < mondayIndex; index += 1) {
        const blank = document.createElement("div");
        blank.className = "calendar-day outside";
        listElement.append(blank);
    }

    const todayKey = toDateKey(new Date());
    for (let day = 1; day <= last.getDate(); day += 1) {
        const dateKey = toDateKey(new Date(year, month, day));
        const cell = document.createElement("div");
        cell.className = `calendar-day${dateKey === todayKey ? " today" : ""}`;
        const number = document.createElement("span");
        number.className = "calendar-day-number";
        number.textContent = String(day);
        cell.append(number);
        monthItems.filter((item) => item.due_date === dateKey).forEach((item) => {
            const marker = document.createElement("span");
            marker.className = `calendar-marker ${item.kind}${item.completed ? " completed" : ""}`;
            marker.textContent = item.title;
            marker.title = `${item.title} · ${capitalize(item.kind)}${item.course ? ` · ${item.course}` : ""}`;
            cell.append(marker);
        });
        listElement.append(cell);
    }
}

function render() {
    if (EDITABLE_PAGES[pageName]) {
        renderEditablePage(EDITABLE_PAGES[pageName]);
    } else if (pageName === "calendar") {
        renderCalendar();
    } else if (pageName === "notifications") {
        const notifications = deadlines
            .filter((item) => !item.completed)
            .filter((item) => daysFromToday(item.due_date) <= 7)
            .sort(byDueDate);
        renderList(notifications, "Nothing is overdue or due this week.",
            { title: "You’re all caught up", icon: "bell" });
    } else {
        const priority = { high: 0, normal: 1, low: 2 };
        const plan = deadlines
            .filter((item) => !item.completed)
            .filter((item) => {
                const days = daysFromToday(item.due_date);
                return days >= 0 && days <= 30;
            })
            .sort((a, b) => priority[a.priority] - priority[b.priority] || byDueDate(a, b));
        renderList(plan, "No active work in the next 30 days.", { title: "A clear month", icon: "plan" });
    }
}

function createField(labelText, control) {
    const field = document.createElement("div");
    field.className = "field";
    const label = document.createElement("label");
    label.htmlFor = control.id;
    label.textContent = labelText;
    field.append(label, control);
    return field;
}

function createSelect(id, options) {
    const select = document.createElement("select");
    select.id = id;
    options.forEach(([value, text]) => {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = text;
        select.append(option);
    });
    return select;
}

function buildAddForm(config) {
    const form = document.createElement("form");
    form.className = "work-add-form";
    form.setAttribute("aria-label", `Add ${config.noun}`);

    const title = document.createElement("input");
    title.id = "add-title";
    title.type = "text";
    title.maxLength = 150;
    title.required = true;
    title.placeholder = config.noun === "assignment" ? "e.g. Lab report" : "e.g. Midterm exam";

    const course = document.createElement("input");
    course.id = "add-course";
    course.type = "text";
    course.maxLength = 100;
    course.placeholder = "Optional";
    course.setAttribute("list", "add-course-options");
    const courseOptions = document.createElement("datalist");
    courseOptions.id = "add-course-options";
    subjects.forEach((subject) => {
        const option = document.createElement("option");
        option.value = subject.name;
        courseOptions.append(option);
    });

    const due = document.createElement("input");
    due.id = "add-date";
    due.type = "date";
    due.required = true;
    due.value = toDateKey(new Date(now.getFullYear(), now.getMonth(), now.getDate() + 7));

    const priority = createSelect("add-priority", [
        ["normal", "Normal"],
        ["high", "High"],
        ["low", "Low"],
    ]);

    const fields = [
        createField("Title", title),
        createField("Course", course),
        createField("Due date", due),
    ];
    let kind = null;
    if (config.kinds.length > 1) {
        kind = createSelect("add-kind", config.kinds.map((value) => [value, capitalize(value)]));
        fields.push(createField("Type", kind));
    }
    fields.push(createField("Priority", priority));

    const submit = document.createElement("button");
    submit.type = "submit";
    submit.className = "add-deadline-button";
    submit.textContent = `Add ${config.noun}`;

    form.append(...fields, courseOptions, submit);
    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        submit.disabled = true;
        try {
            const response = await apiRequest("/api/deadlines", {
                method: "POST",
                body: JSON.stringify({
                    title: title.value.trim(),
                    course: course.value.trim() || null,
                    due_date: due.value,
                    kind: kind ? kind.value : config.kinds[0],
                    priority: priority.value,
                }),
            });
            if (!response.ok) throw new Error(await responseError(response, `Could not add this ${config.noun}.`));
            const created = await response.json();
            deadlines.push(created);
            title.value = "";
            // A new item is never complete, so make sure it is visible.
            if (statusFilter === "completed") statusFilter = "upcoming";
            syncFilterButtons();
            setMessage(`“${created.title}” added.`);
            render();
            title.focus();
        } catch (error) {
            setMessage(error.message, true);
        } finally {
            submit.disabled = false;
        }
    });
    return form;
}

function syncFilterButtons() {
    document.querySelectorAll(".work-filter button").forEach((button) => {
        const active = button.dataset.filter === statusFilter;
        button.classList.toggle("active", active);
        button.setAttribute("aria-pressed", String(active));
    });
}

function buildFilter() {
    const filter = document.createElement("div");
    filter.className = "work-filter";
    filter.setAttribute("role", "group");
    filter.setAttribute("aria-label", "Show items");
    [["upcoming", "Upcoming"], ["completed", "Completed"], ["all", "All"]].forEach(([value, text]) => {
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.filter = value;
        button.textContent = text;
        button.addEventListener("click", () => {
            statusFilter = value;
            syncFilterButtons();
            render();
        });
        filter.append(button);
    });
    return filter;
}

function buildCalendarControls() {
    const controls = document.createElement("div");
    controls.className = "calendar-controls";
    const make = (text, label, handler) => {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = text;
        button.setAttribute("aria-label", label);
        button.addEventListener("click", () => {
            handler();
            renderCalendar();
        });
        return button;
    };
    controls.append(
        make("", "Previous month", () => {
            calendarMonth = new Date(calendarMonth.getFullYear(), calendarMonth.getMonth() - 1, 1);
        }),
        make("Today", "Current month", () => {
            calendarMonth = new Date(now.getFullYear(), now.getMonth(), 1);
        }),
        make("", "Next month", () => {
            calendarMonth = new Date(calendarMonth.getFullYear(), calendarMonth.getMonth() + 1, 1);
        }),
    );
    controls.firstElementChild.append(uiIcon("left"));
    controls.lastElementChild.append(uiIcon("right"));
    return controls;
}

function buildPageControls() {
    const config = EDITABLE_PAGES[pageName];
    if (config) {
        panelElement.before(buildAddForm(config));
        panelElement.before(buildFilter());
        syncFilterButtons();
    } else if (pageName === "calendar") {
        subtitleElement.textContent = "Assignments, plus quiz and exam dates from your courses.";
        countElement.before(buildCalendarControls());
    }
}

async function loadPage() {
    if (!token) {
        goToLogin();
        return;
    }
    try {
        const [profileResponse, deadlinesResponse, subjectsResponse] = await Promise.all([
            apiRequest("/api/auth/me"),
            apiRequest("/api/deadlines"),
            EDITABLE_PAGES[pageName] || pageName === "calendar"
                ? apiRequest("/api/subjects")
                : Promise.resolve(null),
        ]);
        if (!profileResponse.ok) throw new Error("Could not load your profile.");
        if (!deadlinesResponse.ok) throw new Error("Could not load your work.");
        const user = await profileResponse.json();
        deadlines = await deadlinesResponse.json();
        if (subjectsResponse && subjectsResponse.ok) subjects = await subjectsResponse.json();
        document.querySelector("#user-initial").textContent =
            user.full_name.trim().charAt(0).toUpperCase();
        document.querySelector("#menu-user-name").textContent = user.full_name;
        buildPageControls();
        render();
    } catch (error) {
        showEmpty(error.message, { title: "Could not load this page" });
    }
}

loadPage();
