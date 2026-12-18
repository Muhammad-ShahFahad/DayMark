"use strict";

const STORAGE_KEY = "daymark-deadlines-v1";

const form = document.querySelector("#deadline-form");
const titleInput = document.querySelector("#title");
const courseInput = document.querySelector("#course");
const dateInput = document.querySelector("#due-date");
const priorityInput = document.querySelector("#priority");
const listElement = document.querySelector("#deadline-list");
const searchInput = document.querySelector("#search-input");
const toastElement = document.querySelector("#toast");

let deadlines = loadDeadlines();
let currentFilter = "all";
let searchTerm = "";
let toastTimer;

function loadDeadlines() {
    try {
        const saved = localStorage.getItem(STORAGE_KEY);
        const parsed = saved ? JSON.parse(saved) : [];

        return Array.isArray(parsed) ? parsed : [];
    } catch (error) {
        console.error("Could not load saved deadlines:", error);
        return [];
    }
}

function saveDeadlines() {
    try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(deadlines));
    } catch (error) {
        console.error("Could not save deadlines:", error);
        showToast("Could not save changes in this browser.");
    }
}

function localDateString(date = new Date()) {
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const day = String(date.getDate()).padStart(2, "0");

    return `${year}-${month}-${day}`;
}

function formatDate(dateString, options = { month: "short", day: "numeric" }) {
    const [year, month, day] = dateString.split("-").map(Number);
    const date = new Date(year, month - 1, day);

    return new Intl.DateTimeFormat(undefined, options).format(date);
}

function daysUntil(dateString) {
    const [year, month, day] = dateString.split("-").map(Number);
    const dueDate = new Date(year, month - 1, day);
    const today = new Date();
    today.setHours(0, 0, 0, 0);

    return Math.round((dueDate - today) / 86_400_000);
}

function getDueLabel(deadline) {
    if (deadline.completed) {
        return { text: "Completed", className: "done" };
    }

    const days = daysUntil(deadline.dueDate);

    if (days < 0) {
        return { text: `${Math.abs(days)}d overdue`, className: "overdue" };
    }

    if (days === 0) {
        return { text: "Due today", className: "soon" };
    }

    if (days === 1) {
        return { text: "Due tomorrow", className: "soon" };
    }

    if (days <= 3) {
        return { text: `In ${days} days`, className: "soon" };
    }

    return { text: formatDate(deadline.dueDate), className: "" };
}

function updateSummary() {
    const total = deadlines.length;
    const completed = deadlines.filter((item) => item.completed).length;
    const active = total - completed;

    document.querySelector("#total-count").textContent = total;
    document.querySelector("#upcoming-count").textContent = active;
    document.querySelector("#completed-count").textContent = completed;
    document.querySelector("#sidebar-count").textContent = active;
    document.querySelector("#list-total").textContent =
        `${total} ${total === 1 ? "item" : "items"}`;
}

function createDeadlineRow(deadline) {
    const row = document.createElement("article");
    row.className = `deadline-row${deadline.completed ? " is-complete" : ""}`;

    const toggleButton = document.createElement("button");
    toggleButton.className = "complete-toggle";
    toggleButton.type = "button";
    toggleButton.setAttribute("aria-pressed", String(deadline.completed));
    toggleButton.setAttribute(
        "aria-label",
        deadline.completed ? "Mark as to do" : "Mark as complete",
    );
    toggleButton.textContent = "✓";
    toggleButton.addEventListener("click", () => toggleDeadline(deadline.id));

    const priorityDot = document.createElement("span");
    priorityDot.className = `priority-dot ${deadline.priority || "normal"}`;
    priorityDot.setAttribute(
        "aria-label",
        `${deadline.priority || "normal"} priority`,
    );
    priorityDot.title = `${deadline.priority || "normal"} priority`;

    const copy = document.createElement("div");
    copy.className = "deadline-copy";

    const title = document.createElement("strong");
    title.className = "deadline-title";
    title.textContent = deadline.title;

    const meta = document.createElement("span");
    meta.className = "deadline-meta";
    meta.textContent = [
        deadline.course || "Personal",
        formatDate(deadline.dueDate, {
            weekday: "short",
            month: "short",
            day: "numeric",
        }),
    ].join(" · ");

    copy.append(title, meta);

    const due = document.createElement("span");
    const dueLabel = getDueLabel(deadline);
    due.className = `due-badge ${dueLabel.className}`.trim();
    due.textContent = dueLabel.text;

    const deleteButton = document.createElement("button");
    deleteButton.className = "delete-button";
    deleteButton.type = "button";
    deleteButton.setAttribute("aria-label", `Delete ${deadline.title}`);
    deleteButton.textContent = "×";
    deleteButton.addEventListener("click", () => deleteDeadline(deadline.id));

    row.append(toggleButton, priorityDot, copy, due, deleteButton);
    return row;
}

function getVisibleDeadlines() {
    return deadlines
        .filter((deadline) => {
            if (currentFilter === "active" && deadline.completed) return false;
            if (currentFilter === "completed" && !deadline.completed) return false;

            const searchableText = `${deadline.title} ${deadline.course || ""}`.toLowerCase();
            return searchableText.includes(searchTerm);
        })
        .sort((a, b) => {
            if (a.completed !== b.completed) {
                return Number(a.completed) - Number(b.completed);
            }
            return a.dueDate.localeCompare(b.dueDate);
        });
}

function renderDeadlines() {
    listElement.replaceChildren();

    const visibleDeadlines = getVisibleDeadlines();

    if (visibleDeadlines.length === 0) {
        const emptyState = document.createElement("div");
        emptyState.className = "empty-state";

        const icon = document.createElement("span");
        icon.className = "empty-icon";
        icon.setAttribute("aria-hidden", "true");
        icon.textContent = searchTerm ? "⌕" : "";

        const heading = document.createElement("strong");
        heading.textContent = searchTerm
            ? "No matching deadlines"
            : currentFilter === "completed"
                ? "Nothing completed yet"
                : currentFilter === "active"
                    ? "You’re all caught up"
                    : "A clear start";

        const message = document.createElement("p");
        message.textContent = searchTerm
            ? "Try a different search."
            : currentFilter === "completed"
                ? "Finished work will appear here."
                : "Add an assignment or exam using the form.";

        emptyState.append(icon, heading, message);
        listElement.append(emptyState);
        return;
    }

    for (const deadline of visibleDeadlines) {
        listElement.append(createDeadlineRow(deadline));
    }
}

function refresh() {
    updateSummary();
    renderDeadlines();
}

function addDeadline(event) {
    event.preventDefault();

    const title = titleInput.value.trim();
    const dueDate = dateInput.value;

    if (!title || !dueDate) return;

    const newDeadline = {
        id: window.crypto?.randomUUID?.() || String(Date.now()),
        title,
        course: courseInput.value.trim(),
        dueDate,
        priority: priorityInput.value,
        completed: false,
        createdAt: new Date().toISOString(),
    };

    deadlines.push(newDeadline);
    saveDeadlines();
    refresh();

    form.reset();
    dateInput.min = localDateString();
    titleInput.focus();
    showToast("Deadline added to your plan.");
}

function toggleDeadline(id) {
    deadlines = deadlines.map((deadline) =>
        deadline.id === id
            ? { ...deadline, completed: !deadline.completed }
            : deadline,
    );

    saveDeadlines();
    refresh();
}

function deleteDeadline(id) {
    const deadline = deadlines.find((item) => item.id === id);
    deadlines = deadlines.filter((item) => item.id !== id);

    saveDeadlines();
    refresh();

    if (deadline) {
        showToast("Deadline deleted.");
    }
}

function showToast(message) {
    toastElement.textContent = message;
    toastElement.classList.add("visible");

    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => {
        toastElement.classList.remove("visible");
    }, 2400);
}

form.addEventListener("submit", addDeadline);

document.querySelectorAll(".filter-button").forEach((button) => {
    button.addEventListener("click", () => {
        currentFilter = button.dataset.filter;

        document.querySelectorAll(".filter-button").forEach((item) => {
            item.classList.toggle("selected", item === button);
        });

        renderDeadlines();
    });
});

searchInput.addEventListener("input", (event) => {
    searchTerm = event.target.value.trim().toLowerCase();
    renderDeadlines();
});

document.querySelector("#today-label").textContent =
    new Intl.DateTimeFormat(undefined, {
        weekday: "short",
        month: "long",
        day: "numeric",
    }).format(new Date());

dateInput.min = localDateString();
refresh();