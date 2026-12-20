"use strict";

// Dashboard: a read-mostly overview. Detailed editing lives on the
// Assignments, Examinations, My Courses, and My Library pages.
const API_URL = window.APP_CONFIG.API_BASE_URL;
const token = sessionStorage.getItem("access_token");

const pageMessage = document.querySelector("#page-message");
const addDialog = document.querySelector("#add-dialog");
const addForm = document.querySelector("#add-form");
const addError = document.querySelector("#add-error");

const state = {
    user: null,
    deadlines: [],
    performance: null,
    library: [],
    conversations: [],
};

function goToLogin() {
    sessionStorage.removeItem("access_token");
    window.location.replace("login.html");
}

async function apiRequest(path, options = {}) {
    const response = await fetch(`${API_URL}${path}`, {
        ...options,
        headers: {
            ...(options.body ? { "Content-Type": "application/json" } : {}),
            Authorization: `Bearer ${token}`,
            ...options.headers,
        },
    });
    if (response.status === 401) {
        goToLogin();
        throw new Error("Your login expired. Please log in again.");
    }
    return response;
}

async function getJson(path) {
    const response = await apiRequest(path);
    if (!response.ok) throw new Error(`Request failed: ${path}`);
    return response.json();
}

async function getErrorMessage(response, fallback) {
    const result = await response.json().catch(() => ({}));
    if (Array.isArray(result.detail)) return result.detail[0]?.msg || fallback;
    return result.detail || fallback;
}

/* ---------- Dates ---------- */

function parseDate(value) {
    const [year, month, day] = value.split("-").map(Number);
    return new Date(year, month - 1, day);
}

function startOfToday() {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate());
}

function toDateKey(date) {
    return [
        date.getFullYear(),
        String(date.getMonth() + 1).padStart(2, "0"),
        String(date.getDate()).padStart(2, "0"),
    ].join("-");
}

function daysFromToday(value) {
    return Math.round((parseDate(value) - startOfToday()) / 86400000);
}

function formatShortDate(value) {
    return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" }).format(parseDate(value));
}

function relativeDue(days) {
    if (days < 0) return `Overdue ${-days}d`;
    if (days === 0) return "Today";
    if (days === 1) return "Tomorrow";
    return `${days} days`;
}

function weekDates() {
    const today = startOfToday();
    const monday = new Date(today);
    monday.setDate(today.getDate() - ((today.getDay() + 6) % 7));
    return Array.from({ length: 7 }, (_, index) => {
        const date = new Date(monday);
        date.setDate(monday.getDate() + index);
        return date;
    });
}

/* ---------- Helpers ---------- */

function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
}

function link(href, text, className) {
    const anchor = element("a", className, text);
    anchor.href = href;
    return anchor;
}

function assistantUrl({ subjectId = null, prompt = "", action = "" } = {}) {
    const params = new URLSearchParams({ new: "1" });
    if (subjectId) params.set("subject_id", String(subjectId));
    if (prompt) params.set("prompt", prompt);
    if (action) params.set("action", action);
    return `assistant.html?${params}`;
}

function findSubjectByCourse(course) {
    if (!course) return null;
    const name = course.trim().toLowerCase();
    return state.library.find((subject) =>
        subject.name.toLowerCase() === name
        || (subject.code && subject.code.toLowerCase() === name)) || null;
}

function openItems() {
    return state.deadlines.filter((item) => !item.completed);
}

function nextExam() {
    const upcoming = openItems()
        .filter((item) => daysFromToday(item.due_date) >= 0)
        .sort((a, b) => a.due_date.localeCompare(b.due_date));
    return upcoming.find((item) => item.kind === "exam")
        || upcoming.find((item) => item.kind === "quiz")
        || null;
}

/* ---------- Header ---------- */

function renderHeader() {
    const hour = new Date().getHours();
    const greeting = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
    const firstName = state.user ? state.user.full_name.trim().split(/\s+/)[0] : "";
    document.querySelector("#dash-greeting").textContent =
        firstName ? `${greeting}, ${firstName}` : greeting;
    document.querySelector("#dash-date").textContent = new Intl.DateTimeFormat(undefined, {
        weekday: "long",
        month: "long",
        day: "numeric",
    }).format(new Date()).toUpperCase();
}

/* ---------- Stat tiles ---------- */

function setStat(id, value, note) {
    document.querySelector(`#stat-${id}`).textContent = value;
    document.querySelector(`#stat-${id}-note`).textContent = note;
}

function renderStats() {
    const open = openItems();
    const weekKeys = new Set(weekDates().map(toDateKey));
    const dueThisWeek = open.filter((item) => weekKeys.has(item.due_date) && daysFromToday(item.due_date) >= 0);
    const overdue = open.filter((item) => daysFromToday(item.due_date) < 0);
    const exam = nextExam();

    setStat("week", String(dueThisWeek.length), dueThisWeek.length ? "still to finish" : "nothing left this week");
    setStat("overdue", String(overdue.length), overdue.length ? "need attention" : "all caught up");
    document.querySelector("#stat-overdue").closest(".stat-tile").classList.toggle("alert", overdue.length > 0);

    if (exam) {
        const days = daysFromToday(exam.due_date);
        setStat("exam", days === 0 ? "Today" : `${days} day${days === 1 ? "" : "s"}`, exam.title);
    } else {
        setStat("exam", "—", "none scheduled");
    }

    const average = state.performance?.overall_average_percentage;
    setStat(
        "average",
        average === null || average === undefined ? "—" : `${Math.round(average)}%`,
        average === null || average === undefined
            ? "no marks yet"
            : `${state.performance.graded_assessment_count} graded assessments`,
    );
}

/* ---------- Today's focus ---------- */

async function completeItem(item, checkbox) {
    checkbox.disabled = true;
    try {
        const response = await apiRequest(`/api/deadlines/${item.id}`, {
            method: "PATCH",
            body: JSON.stringify({ completed: true }),
        });
        if (!response.ok) throw new Error(await getErrorMessage(response, "Could not update this item."));
        const updated = await response.json();
        state.deadlines = state.deadlines.map((entry) => entry.id === updated.id ? updated : entry);
        pageMessage.textContent = `Nice work, “${item.title}” is done.`;
        renderAll();
    } catch (error) {
        checkbox.checked = false;
        checkbox.disabled = false;
        pageMessage.textContent = error.message;
    }
}

function renderFocus() {
    const container = document.querySelector("#focus-list");
    container.replaceChildren();
    const priority = { high: 0, normal: 1, low: 2 };
    const items = openItems()
        .sort((a, b) => {
            const overdueA = daysFromToday(a.due_date) < 0 ? 0 : 1;
            const overdueB = daysFromToday(b.due_date) < 0 ? 0 : 1;
            return overdueA - overdueB
                || a.due_date.localeCompare(b.due_date)
                || priority[a.priority] - priority[b.priority];
        })
        .slice(0, 5);

    if (items.length === 0) {
        const empty = element("div", "dash-empty");
        empty.append(
            element("strong", "", "You’re all caught up"),
            element("span", "", "Nothing is waiting on you. Add a deadline to plan ahead."),
        );
        container.append(empty);
        return;
    }

    items.forEach((item) => {
        const days = daysFromToday(item.due_date);
        const row = element("label", "focus-item");
        const checkbox = element("input");
        checkbox.type = "checkbox";
        checkbox.setAttribute("aria-label", `Mark ${item.title} complete`);
        checkbox.addEventListener("change", () => completeItem(item, checkbox));

        const copy = element("span", "focus-copy");
        copy.append(
            element("strong", "", item.title),
            element("span", "", `${item.course || "Personal"} · ${item.kind}${item.priority === "high" ? " · high priority" : ""}`),
        );
        const due = element(
            "span",
            `due-pill${days < 0 ? " overdue" : days <= 1 ? " soon" : ""}`,
            relativeDue(days),
        );
        row.append(checkbox, copy, due);
        container.append(row);
    });
}

/* ---------- This week ---------- */

function renderWeek() {
    const container = document.querySelector("#week-strip");
    container.replaceChildren();
    const todayKey = toDateKey(startOfToday());
    weekDates().forEach((date) => {
        const key = toDateKey(date);
        const items = state.deadlines.filter((item) => item.due_date === key);
        const day = link("calendar.html", "", `week-day${key === todayKey ? " today" : ""}${key < todayKey ? " past" : ""}`);
        const label = new Intl.DateTimeFormat(undefined, { weekday: "short" }).format(date);
        day.append(element("span", "week-day-name", label), element("strong", "week-day-number", String(date.getDate())));
        const dots = element("span", "week-dots");
        items.slice(0, 4).forEach((item) => {
            dots.append(element("i", `dot ${item.kind}${item.completed ? " done" : ""}`));
        });
        day.append(dots);
        day.title = items.length
            ? items.map((item) => `${item.title} (${item.kind})`).join("\n")
            : "Nothing due";
        day.setAttribute("aria-label", `${label} ${date.getDate()}: ${items.length} item${items.length === 1 ? "" : "s"} due`);
        container.append(day);
    });
}

/* ---------- Course progress ---------- */

function renderCourseProgress() {
    const container = document.querySelector("#course-progress");
    container.replaceChildren();
    const subjects = state.performance?.subjects || [];
    if (subjects.length === 0) {
        const empty = element("div", "dash-empty");
        empty.append(
            element("strong", "", "No courses yet"),
            link("courses.html", "Add your first course"),
        );
        container.append(empty);
        return;
    }
    subjects.forEach((subject) => {
        const row = link(`subject-library.html?subject_id=${encodeURIComponent(subject.subject_id)}`, "", "progress-row");
        const name = element("span", "progress-name", subject.subject_name);
        const bar = element("span", "progress-bar");
        const fill = element("span", "progress-fill");
        const average = subject.average_percentage;
        const width = average === null ? 0 : Math.max(0, Math.min(100, average));
        fill.style.width = `${width}%`;
        if (average !== null && average < 50) fill.classList.add("low");
        bar.append(fill);
        const value = element("span", "progress-value", average === null ? "—" : `${Math.round(average)}%`);
        const meta = element(
            "span",
            "progress-meta",
            `${subject.graded_assessments}/${subject.total_assessments} graded`,
        );
        row.append(name, bar, value, meta);
        row.setAttribute(
            "aria-label",
            `${subject.subject_name}: ${average === null ? "no marks yet" : `${Math.round(average)}% average`}, ${subject.graded_assessments} of ${subject.total_assessments} graded`,
        );
        container.append(row);
    });
}

/* ---------- Next exam ---------- */

function renderExam() {
    const exam = nextExam();
    const heading = document.querySelector("#exam-heading");
    const detail = document.querySelector("#exam-detail");
    const countdown = document.querySelector("#exam-countdown");
    const actions = document.querySelector("#exam-actions");
    actions.replaceChildren();

    if (!exam) {
        heading.textContent = "No exams scheduled";
        detail.textContent = "Add an exam to start a countdown.";
        countdown.hidden = true;
        actions.append(link("examinations.html", "Add an exam", "dash-button"));
        return;
    }

    const days = daysFromToday(exam.due_date);
    heading.textContent = exam.title;
    detail.textContent = `${exam.course || "Personal"} · ${new Intl.DateTimeFormat(undefined, {
        weekday: "long",
        month: "short",
        day: "numeric",
    }).format(parseDate(exam.due_date))}`;
    countdown.hidden = false;
    countdown.replaceChildren(
        element("strong", "", days === 0 ? "Today" : String(days)),
        element("span", "", days === 0 ? "good luck!" : `day${days === 1 ? "" : "s"} to go`),
    );

    const subject = findSubjectByCourse(exam.course);
    actions.append(
        link(
            subject ? `subject-library.html?subject_id=${encodeURIComponent(subject.id)}` : "library.html",
            "Materials",
            "dash-button",
        ),
        link(
            assistantUrl({
                subjectId: subject?.id,
                action: "exam_plan",
                prompt: `Build me a revision plan for "${exam.title}" on ${formatShortDate(exam.due_date)} (${days} days away).`,
            }),
            "Plan with AI",
            "dash-button primary",
        ),
    );
}

/* ---------- Suggested next step (simple rules, no AI call) ---------- */

function suggestion() {
    const open = openItems();
    const overdue = open
        .filter((item) => daysFromToday(item.due_date) < 0)
        .sort((a, b) => a.due_date.localeCompare(b.due_date));
    if (overdue.length) {
        return {
            text: overdue.length === 1
                ? `“${overdue[0].title}” is overdue. Finish it first, then the rest of your week gets easier.`
                : `You have ${overdue.length} overdue items. Start with “${overdue[0].title}”.`,
            label: "Review overdue work",
            href: "notifications.html",
        };
    }

    const exam = nextExam();
    if (exam && daysFromToday(exam.due_date) <= 7) {
        const subject = findSubjectByCourse(exam.course);
        const days = daysFromToday(exam.due_date);
        return {
            text: `${exam.title} is ${days === 0 ? "today" : `in ${days} day${days === 1 ? "" : "s"}`}. Turn your notes into practice questions.`,
            label: "Quiz me with AI",
            href: assistantUrl({
                subjectId: subject?.id,
                action: "mcqs",
                prompt: `Create practice questions to help me prepare for "${exam.title}".`,
            }),
        };
    }

    if (state.library.length === 0) {
        return {
            text: "Add your courses to unlock progress tracking, a materials library, and a subject-aware AI assistant.",
            label: "Add a course",
            href: "courses.html",
        };
    }

    const emptyCourse = state.library.find((subject) => subject.document_count === 0);
    if (emptyCourse) {
        return {
            text: `${emptyCourse.name} has no notes yet. Upload some so the AI can help you study it.`,
            label: "Upload notes",
            href: `subject-library.html?subject_id=${encodeURIComponent(emptyCourse.id)}`,
        };
    }

    const weakest = (state.performance?.subjects || [])
        .filter((subject) => subject.average_percentage !== null)
        .sort((a, b) => a.average_percentage - b.average_percentage)[0];
    if (weakest && weakest.average_percentage < 60) {
        return {
            text: `${weakest.subject_name} is at ${Math.round(weakest.average_percentage)}%. A short flashcard session could lift it.`,
            label: "Make flashcards",
            href: assistantUrl({
                subjectId: weakest.subject_id,
                action: "flashcards",
                prompt: `Make flashcards covering the key ideas in ${weakest.subject_name}.`,
            }),
        };
    }

    return {
        text: "You’re on track. Nothing urgent right now, so it’s a good time to get ahead on next week.",
        label: "Open study plan",
        href: "study-plans.html",
    };
}

function renderTip() {
    const tip = suggestion();
    document.querySelector("#tip-text").textContent = tip.text;
    const action = document.querySelector("#tip-action");
    action.textContent = tip.label;
    action.href = tip.href;
    action.hidden = false;
}

/* ---------- Continue ---------- */

function continueItem(href, icon, title, detail) {
    const item = link(href, "", "continue-item");
    item.append(
        (() => {
            const holder = element("span", "continue-icon");
            holder.append(uiIcon(icon));
            return holder;
        })(),
        (() => {
            const copy = element("span", "continue-copy");
            copy.append(element("strong", "", title), element("span", "", detail));
            return copy;
        })(),
        (() => {
            const arrow = element("span", "continue-arrow");
            arrow.append(uiIcon("right"));
            return arrow;
        })(),
    );
    return item;
}

function renderContinue() {
    const container = document.querySelector("#continue-list");
    container.replaceChildren();
    const chat = state.conversations[0];
    if (chat) {
        container.append(continueItem(
            `assistant.html?conversation_id=${encodeURIComponent(chat.id)}`,
            "sparkles",
            chat.title,
            `AI chat${chat.subject_name ? ` · ${chat.subject_name}` : ""}`,
        ));
    }
    const recentSubject = state.library
        .filter((subject) => subject.recent_material)
        .sort((a, b) => String(b.last_activity).localeCompare(String(a.last_activity)))[0];
    if (recentSubject) {
        container.append(continueItem(
            `subject-library.html?subject_id=${encodeURIComponent(recentSubject.id)}`,
            "file",
            recentSubject.recent_material,
            `Latest upload · ${recentSubject.name}`,
        ));
    }
    if (!container.children.length) {
        const empty = element("div", "dash-empty");
        empty.append(
            element("strong", "", "Nothing to pick up yet"),
            link("assistant.html?new=1", "Start a chat with the AI"),
        );
        container.append(empty);
    }
}

/* ---------- Add deadline dialog ---------- */

function openAddDialog() {
    addForm.reset();
    addError.textContent = "";
    const nextWeek = startOfToday();
    nextWeek.setDate(nextWeek.getDate() + 7);
    addForm.elements.due_date.value = toDateKey(nextWeek);
    const options = document.querySelector("#add-course-options");
    options.replaceChildren(...state.library.map((subject) => {
        const option = document.createElement("option");
        option.value = subject.name;
        return option;
    }));
    addDialog.showModal();
    addForm.elements.title.focus();
}

document.querySelector("#open-add-dialog").addEventListener("click", openAddDialog);
document.querySelector("#cancel-add").addEventListener("click", () => addDialog.close());
addDialog.addEventListener("click", (event) => {
    if (event.target === addDialog) addDialog.close();
});

addForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = addForm.querySelector('button[type="submit"]');
    const data = new FormData(addForm);
    button.disabled = true;
    button.textContent = "Adding…";
    addError.textContent = "";
    try {
        const response = await apiRequest("/api/deadlines", {
            method: "POST",
            body: JSON.stringify({
                title: data.get("title").trim(),
                course: data.get("course").trim() || null,
                due_date: data.get("due_date"),
                kind: data.get("kind"),
                priority: data.get("priority"),
            }),
        });
        if (!response.ok) throw new Error(await getErrorMessage(response, "Could not add the deadline."));
        const created = await response.json();
        state.deadlines.push(created);
        addDialog.close();
        pageMessage.textContent = `“${created.title}” added to your plan.`;
        renderAll();
    } catch (error) {
        addError.textContent = error.message;
    } finally {
        button.disabled = false;
        button.textContent = "Add deadline";
    }
});

/* ---------- Load ---------- */

function renderAll() {
    renderHeader();
    renderStats();
    renderFocus();
    renderWeek();
    renderCourseProgress();
    renderExam();
    renderTip();
    renderContinue();
}

async function loadDashboard() {
    if (!token) {
        goToLogin();
        return;
    }

    // Each section loads independently so one failing request doesn't blank the page.
    const [user, deadlines, performance, library, conversations] = await Promise.allSettled([
        getJson("/api/auth/me"),
        getJson("/api/deadlines"),
        getJson("/api/performance/summary"),
        getJson("/api/library"),
        getJson("/api/ai/conversations?limit=1"),
    ]);

    if (user.status === "fulfilled") {
        state.user = user.value;
        document.querySelector("#user-initial").textContent =
            state.user.full_name.trim().charAt(0).toUpperCase();
        document.querySelector("#menu-user-name").textContent = state.user.full_name;
    }
    if (deadlines.status === "fulfilled") state.deadlines = deadlines.value;
    if (performance.status === "fulfilled") state.performance = performance.value;
    if (library.status === "fulfilled") state.library = library.value;
    if (conversations.status === "fulfilled") state.conversations = conversations.value;

    renderAll();

    const failed = [user, deadlines, performance, library, conversations]
        .filter((result) => result.status === "rejected");
    pageMessage.textContent = failed.length
        ? "Some sections could not be loaded. Check that the API is running, then refresh."
        : "";
}

loadDashboard();
