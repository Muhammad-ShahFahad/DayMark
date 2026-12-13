"use strict";

const API_URL = window.APP_CONFIG.API_BASE_URL;
const token = sessionStorage.getItem("access_token");

const pageMessage = document.querySelector("#page-message");
const deadlineForm = document.querySelector("#deadline-form");
const deadlinesList = document.querySelector("#deadlines-list");
const deadlineCount = document.querySelector("#deadline-count");

const editDialog = document.querySelector("#edit-dialog");
const editForm = document.querySelector("#edit-form");
const cancelEditButton = document.querySelector("#cancel-edit");

const deleteDialog = document.querySelector("#delete-dialog");
const deleteItemName = document.querySelector("#delete-dialog-description");
const deleteCountdown = document.querySelector("#delete-countdown");
const confirmDeleteButton = document.querySelector("#confirm-delete");
const cancelDeleteButton = document.querySelector("#cancel-delete");

let deleteTimer = null;
let finishDeletePrompt = null;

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

async function getErrorMessage(response, fallback) {
    const result = await response.json().catch(() => ({}));
    return result.detail || fallback;
}

async function loadProfile() {
    const response = await apiRequest("/api/auth/me");

    if (!response.ok) {
        throw new Error("Could not load your profile.");
    }

    const user = await response.json();
    const initial = user.full_name.trim().charAt(0).toUpperCase();

    document.querySelector("#user-name").textContent = user.full_name;
    document.querySelector("#user-initial").textContent = initial;
    document.querySelector("#menu-user-name").textContent = user.full_name;
}

function formatDueDate(value) {
    const [year, month, day] = value.split("-").map(Number);

    return new Intl.DateTimeFormat(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
    }).format(new Date(year, month - 1, day));
}

function createDeadlineRow(deadline) {
    const row = document.createElement("article");
    row.className = `deadline-row${deadline.completed ? " is-complete" : ""}`;

    const mark = document.createElement("span");
    mark.className = "deadline-kind-mark";
    mark.setAttribute("aria-hidden", "true");
    mark.textContent = deadline.kind === "exam" ? "▤" : "◷";

    const copy = document.createElement("div");
    copy.className = "deadline-copy";

    const title = document.createElement("strong");
    title.textContent = deadline.title;

    const detail = document.createElement("span");
    detail.textContent = `${deadline.course || "Personal"} · ${deadline.kind}`;
    copy.append(title, detail);

    const date = document.createElement("time");
    date.className = "deadline-date";
    date.dateTime = deadline.due_date;
    date.textContent = formatDueDate(deadline.due_date);

    const priority = document.createElement("span");
    priority.className = `priority-badge ${deadline.priority}`;
    priority.textContent = deadline.priority;

    const editButton = document.createElement("button");
    editButton.className = "deadline-action";
    editButton.type = "button";
    editButton.textContent = "Edit";
    editButton.setAttribute("aria-label", `Edit: ${deadline.title}`);
    editButton.addEventListener("click", () => openEditDialog(deadline));

    const completeButton = document.createElement("button");
    completeButton.className = "deadline-action complete-action";
    completeButton.type = "button";
    completeButton.textContent = deadline.completed ? "Undo" : "Complete";
    completeButton.setAttribute(
        "aria-label",
        `${deadline.completed ? "Mark incomplete" : "Mark complete"}: ${deadline.title}`,
    );
    completeButton.addEventListener("click", () => changeDeadlineStatus(deadline));

    const deleteButton = document.createElement("button");
    deleteButton.className = "deadline-action delete-action";
    deleteButton.type = "button";
    deleteButton.textContent = "Delete";
    deleteButton.setAttribute("aria-label", `Delete: ${deadline.title}`);
    deleteButton.addEventListener("click", () => removeDeadline(deadline));

    row.append(
        mark,
        copy,
        date,
        priority,
        editButton,
        completeButton,
        deleteButton,
    );

    return row;
}

async function loadDeadlines() {
    const response = await apiRequest("/api/deadlines");

    if (!response.ok) {
        throw new Error(
            await getErrorMessage(response, "Could not load deadlines."),
        );
    }

    const deadlines = await response.json();
    deadlinesList.replaceChildren();

    deadlineCount.textContent =
        `${deadlines.length} ${deadlines.length === 1 ? "item" : "items"}`;

    if (deadlines.length === 0) {
        const empty = document.createElement("div");
        empty.className = "deadline-empty";
        empty.textContent = "No deadlines yet. Add your first one above.";
        deadlinesList.append(empty);
        return;
    }

    deadlines.forEach((deadline) => {
        deadlinesList.append(createDeadlineRow(deadline));
    });
}

async function changeDeadlineStatus(deadline) {
    try {
        const response = await apiRequest(`/api/deadlines/${deadline.id}`, {
            method: "PATCH",
            body: JSON.stringify({ completed: !deadline.completed }),
        });

        if (!response.ok) {
            throw new Error(
                await getErrorMessage(response, "Could not update this deadline."),
            );
        }

        await loadDeadlines();

        pageMessage.textContent = deadline.completed
            ? "Deadline marked as not complete."
            : "Deadline marked as complete.";
    } catch (error) {
        pageMessage.textContent = error.message;
    }
}

function openEditDialog(deadline) {
    editForm.elements.title.value = deadline.title;
    editForm.elements.course.value = deadline.course || "";
    editForm.elements.due_date.value = deadline.due_date;
    editForm.elements.kind.value = deadline.kind;
    editForm.elements.priority.value = deadline.priority;
    editForm.dataset.deadlineId = deadline.id;

    editDialog.showModal();
}

cancelEditButton.addEventListener("click", () => {
    editDialog.close();
});

editForm.addEventListener("submit", async (event) => {
    event.preventDefault();

    const id = editForm.dataset.deadlineId;
    const formData = new FormData(editForm);
    const saveButton = editForm.querySelector('button[type="submit"]');

    const updatedDeadline = {
        title: formData.get("title").trim(),
        course: formData.get("course").trim() || null,
        due_date: formData.get("due_date"),
        kind: formData.get("kind"),
        priority: formData.get("priority"),
    };

    saveButton.disabled = true;
    saveButton.textContent = "Saving…";

    try {
        const response = await apiRequest(`/api/deadlines/${id}`, {
            method: "PUT",
            body: JSON.stringify(updatedDeadline),
        });

        if (!response.ok) {
            throw new Error(
                await getErrorMessage(response, "Could not update this deadline."),
            );
        }

        editDialog.close();
        await loadDeadlines();
        pageMessage.textContent = "Deadline updated.";
    } catch (error) {
        pageMessage.textContent = error.message;
    } finally {
        saveButton.disabled = false;
        saveButton.textContent = "Save changes";
    }
});

function finishDeleteConfirmation(confirmed) {
    if (deleteTimer !== null) {
        window.clearInterval(deleteTimer);
        deleteTimer = null;
    }

    if (deleteDialog.open) {
        deleteDialog.close();
    }

    const finish = finishDeletePrompt;
    finishDeletePrompt = null;

    if (finish) {
        finish(confirmed);
    }
}

function askToDeleteDeadline(title) {
    return new Promise((resolve) => {
        finishDeletePrompt = resolve;
        deleteItemName.textContent = `“${title}” will be removed from your list.`;

        let secondsLeft = 10;
        deleteCountdown.textContent = secondsLeft;
        deleteDialog.showModal();

        deleteTimer = window.setInterval(() => {
            secondsLeft -= 1;
            deleteCountdown.textContent = secondsLeft;

            if (secondsLeft <= 0) {
                finishDeleteConfirmation(false);
            }
        }, 1000);
    });
}

confirmDeleteButton.addEventListener("click", () => {
    finishDeleteConfirmation(true);
});

cancelDeleteButton.addEventListener("click", () => {
    finishDeleteConfirmation(false);
});

deleteDialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    finishDeleteConfirmation(false);
});

deleteDialog.addEventListener("click", (event) => {
    if (event.target === deleteDialog) {
        finishDeleteConfirmation(false);
    }
});

async function removeDeadline(deadline) {
    const confirmed = await askToDeleteDeadline(deadline.title);

    if (!confirmed) {
        pageMessage.textContent = "Deletion cancelled. No changes were made.";
        return;
    }

    try {
        const response = await apiRequest(`/api/deadlines/${deadline.id}`, {
            method: "DELETE",
        });

        if (!response.ok) {
            throw new Error(
                await getErrorMessage(response, "Could not delete this deadline."),
            );
        }

        await loadDeadlines();
        pageMessage.textContent = "Deadline deleted.";
    } catch (error) {
        pageMessage.textContent = error.message;
    }
}

deadlineForm.addEventListener("submit", async (event) => {
    event.preventDefault();

    const button = deadlineForm.querySelector('button[type="submit"]');
    const data = new FormData(deadlineForm);

    const newDeadline = {
        title: data.get("title").trim(),
        course: data.get("course").trim() || null,
        due_date: data.get("due_date"),
        kind: data.get("kind"),
        priority: data.get("priority"),
    };

    button.disabled = true;
    button.textContent = "Adding…";

    try {
        const response = await apiRequest("/api/deadlines", {
            method: "POST",
            body: JSON.stringify(newDeadline),
        });

        if (!response.ok) {
            throw new Error(
                await getErrorMessage(response, "Could not add the deadline."),
            );
        }

        deadlineForm.reset();
        await loadDeadlines();
        pageMessage.textContent = "Deadline added to your plan.";
    } catch (error) {
        pageMessage.textContent = error.message;
    } finally {
        button.disabled = false;
        button.innerHTML = 'Add deadline <span aria-hidden="true">＋</span>';
    }
});

async function loadDashboard() {
    if (!token) {
        window.location.replace("login.html");
        return;
    }

    try {
        pageMessage.textContent = "Loading your account…";
        await loadProfile();
        await loadDeadlines();
        pageMessage.textContent = "Your account is connected.";
    } catch (error) {
        pageMessage.textContent =
            error.message ||
            "Could not load the dashboard. Check that the API is running.";
    }
}

loadDashboard();