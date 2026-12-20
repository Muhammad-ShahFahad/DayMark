"use strict";

// Shared by the Friends, Profile, and Shared Materials pages: API access,
// person cards, shared-document cards, and the report dialog.

const API_URL = window.APP_CONFIG.API_BASE_URL;
const token = sessionStorage.getItem("access_token");

const CATEGORY_LABELS = {
    lecture_notes: "Lecture Notes",
    previous_exam_papers: "Past Papers",
    assignments: "Assignments",
    books_references: "Books & References",
    other_materials: "Other",
};

function goToLogin() {
    sessionStorage.removeItem("access_token");
    window.location.replace("login.html");
}

async function apiRequest(path, options = {}) {
    const headers = { Authorization: `Bearer ${token}`, ...options.headers };
    // JSON bodies only: FormData uploads must let the browser set the boundary.
    if (typeof options.body === "string") headers["Content-Type"] = "application/json";
    const response = await fetch(`${API_URL}${path}`, { ...options, headers });
    if (response.status === 401) {
        goToLogin();
        throw new Error("Your login expired. Please log in again.");
    }
    return response;
}

async function errorMessage(response, fallback) {
    const result = await response.json().catch(() => ({}));
    if (Array.isArray(result.detail)) return result.detail[0]?.msg || fallback;
    return result.detail || fallback;
}

// Calls the API and returns parsed JSON (or null for 204); throws a readable error.
async function apiJson(path, options = {}, fallback = "Something went wrong.") {
    const response = await apiRequest(path, options);
    if (!response.ok) throw new Error(await errorMessage(response, fallback));
    return response.status === 204 ? null : response.json();
}

function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
}

function button(label, onClick, { className = "btn", icon = null, title = null } = {}) {
    const node = el("button", className);
    node.type = "button";
    if (icon) node.append(uiIcon(icon));
    node.append(label);
    if (title) node.setAttribute("aria-label", title);
    node.addEventListener("click", onClick);
    return node;
}

function initials(name) {
    return name.trim().split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
}

// Profile pictures need the login token, so they are fetched rather than
// linked, and each versioned URL is fetched only once per page.
const avatarCache = new Map();

function loadAvatar(url) {
    if (!avatarCache.has(url)) {
        avatarCache.set(url, apiRequest(url)
            .then((response) => (response.ok ? response.blob() : null))
            .then((blob) => (blob ? URL.createObjectURL(blob) : null))
            .catch(() => null));
    }
    return avatarCache.get(url);
}

// Initials at once, replaced by the picture when there is one.
function avatar(name, size = "", url = null) {
    const node = el("span", `person-avatar ${size}`.trim(), initials(name));
    node.setAttribute("aria-hidden", "true");
    if (url) {
        loadAvatar(url).then((src) => {
            if (!src) return;
            const image = el("img");
            image.src = src;
            image.alt = "";
            node.replaceChildren(image);
            node.classList.add("has-image");
        });
    }
    return node;
}

function profileUrl(username) {
    return `profile.html?u=${encodeURIComponent(username)}`;
}

function setPageMessage(text, isError = false) {
    const message = document.querySelector("#page-message");
    if (!message) return;
    message.textContent = text;
    message.classList.toggle("error", isError);
}

async function loadShellUser() {
    if (!token) {
        goToLogin();
        throw new Error("Please log in.");
    }
    const user = await apiJson("/api/auth/me", {}, "Could not load your profile.");
    document.querySelector("#user-initial").textContent =
        user.full_name.trim().charAt(0).toUpperCase();
    document.querySelector("#menu-user-name").textContent = user.full_name;
    return user;
}

// --- Friend actions -------------------------------------------------------

const enc = encodeURIComponent;

const friendActions = {
    add: (username) => apiJson("/api/social/friends/requests", {
        method: "POST",
        body: JSON.stringify({ username }),
    }, "Could not send the friend request."),
    accept: (username) => apiJson(`/api/social/friends/requests/${enc(username)}/accept`,
        { method: "POST" }, "Could not accept the request."),
    decline: (username) => apiJson(`/api/social/friends/requests/${enc(username)}/decline`,
        { method: "POST" }, "Could not decline the request."),
    cancel: (username) => apiJson(`/api/social/friends/requests/${enc(username)}`,
        { method: "DELETE" }, "Could not cancel the request."),
    remove: (username) => apiJson(`/api/social/friends/${enc(username)}`,
        { method: "DELETE" }, "Could not remove this friend."),
    block: (username) => apiJson("/api/social/blocks", {
        method: "POST",
        body: JSON.stringify({ username }),
    }, "Could not block this student."),
    unblock: (username) => apiJson(`/api/social/blocks/${enc(username)}`,
        { method: "DELETE" }, "Could not unblock this student."),
};

// Buttons for whatever the viewer can do next with this person.
// `onChange` runs after any successful action so the page can refresh.
function relationshipButtons(person, onChange) {
    // `confirmation`, when given, is shown in the 10-second delete popup first.
    const run = (action, message, confirmation = null) => async (event) => {
        // currentTarget is cleared once the click handler yields, so keep it.
        const target = event.currentTarget;
        if (confirmation && !await confirmDelete(confirmation)) return;
        target.disabled = true;
        try {
            await friendActions[action](person.username);
            setPageMessage(message);
            await onChange();
        } catch (error) {
            setPageMessage(error.message, true);
            target.disabled = false;
        }
    };
    const name = person.full_name;
    switch (person.relationship) {
        case "none":
            return [button("Add friend", run("add", `Friend request sent to ${name}.`),
                { className: "btn primary", icon: "userPlus" })];
        case "request_sent":
            return [button("Cancel request", run("cancel", `Request to ${name} cancelled.`))];
        case "request_received":
            return [
                button("Accept", run("accept", `You and ${name} are now friends.`), { className: "btn primary" }),
                button("Decline", run("decline", `Request from ${name} declined.`)),
            ];
        case "friends":
            return [button("Remove friend", run("remove", `${name} was removed from your friends.`, {
                title: `Remove ${name} from your friends?`,
                description: `You’ll stop seeing materials ${name} shares with friends only, and they’ll stop seeing yours. You can send a new request later.`,
                confirmLabel: "Remove friend",
                eyebrow: "REMOVE FRIEND",
            }))];
        case "blocked":
            return [button("Unblock", run("unblock", `${name} was unblocked.`))];
        default:
            return [];
    }
}

function relationshipLabel(relationship) {
    return {
        friends: "Friends",
        request_sent: "Request sent",
        request_received: "Wants to be friends",
        blocked: "Blocked",
    }[relationship] || null;
}

function personCard(person, onChange, { showActions = true } = {}) {
    const card = el("article", "person-card");
    const link = el("a", "person-link");
    link.href = profileUrl(person.username);
    const text = el("span", "person-text");
    text.append(el("strong", "", person.full_name), el("span", "person-handle", `@${person.username}`));
    const details = [person.university, person.reason ||
        (person.mutual_friend_count ? `${person.mutual_friend_count} mutual friend${person.mutual_friend_count === 1 ? "" : "s"}` : null)]
        .filter(Boolean).join(" · ");
    if (details) text.append(el("span", "person-meta", details));
    link.append(avatar(person.full_name, "", person.avatar_url), text);
    card.append(link);

    if (showActions) {
        const actions = el("div", "person-actions");
        const label = relationshipLabel(person.relationship);
        if (label && person.relationship !== "request_received") {
            actions.append(el("span", `badge${person.relationship === "friends" ? " success" : ""}`, label));
        }
        actions.append(...relationshipButtons(person, onChange));
        card.append(actions);
    }
    return card;
}

// --- Report dialog --------------------------------------------------------

function openReportDialog(targetType, target, targetLabel) {
    let dialog = document.querySelector("#report-dialog");
    if (!dialog) {
        dialog = el("dialog", "edit-dialog report-dialog");
        dialog.id = "report-dialog";
        dialog.innerHTML = `
            <form class="edit-form" method="dialog">
                <p class="eyebrow">REPORT</p>
                <h2 id="report-title">Report</h2>
                <p class="report-help">Reports are private. The student is not told who reported them.</p>
                <div class="field">
                    <label for="report-reason">Reason</label>
                    <select id="report-reason" required>
                        <option value="spam">Spam or advertising</option>
                        <option value="harassment">Harassment or bullying</option>
                        <option value="inappropriate">Inappropriate content</option>
                        <option value="copyright">Copyright violation</option>
                        <option value="cheating">Exam leak or cheating</option>
                        <option value="other">Something else</option>
                    </select>
                </div>
                <div class="field">
                    <label for="report-details">Details (optional)</label>
                    <textarea id="report-details" rows="3" maxlength="1000"></textarea>
                </div>
                <p id="report-error" class="dialog-error" role="alert"></p>
                <div class="edit-actions">
                    <button class="cancel-button" type="button" value="cancel">Cancel</button>
                    <button class="confirm-delete-button" type="submit">Send report</button>
                </div>
            </form>`;
        document.body.append(dialog);
        dialog.querySelector(".cancel-button").addEventListener("click", () => dialog.close());
    }

    dialog.querySelector("#report-title").textContent = `Report ${targetLabel}`;
    dialog.querySelector("#report-details").value = "";
    dialog.querySelector("#report-error").textContent = "";
    const form = dialog.querySelector("form");
    form.onsubmit = async (event) => {
        event.preventDefault();
        try {
            await apiJson("/api/social/reports", {
                method: "POST",
                body: JSON.stringify({
                    target_type: targetType,
                    target: String(target),
                    reason: dialog.querySelector("#report-reason").value,
                    details: dialog.querySelector("#report-details").value.trim() || null,
                }),
            }, "Could not send the report.");
            dialog.close();
            setPageMessage("Thanks. Your report was sent for review.");
        } catch (error) {
            dialog.querySelector("#report-error").textContent = error.message;
        }
    };
    dialog.showModal();
}

// --- Shared document cards ------------------------------------------------

function formatFileSize(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatShortDate(value) {
    return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" })
        .format(new Date(value));
}

async function openSharedFile(item, download) {
    const response = await apiRequest(
        `/api/shared/documents/${item.id}/file${download ? "?download=true" : ""}`,
    );
    if (!response.ok) throw new Error(await errorMessage(response, "Could not open this file."));
    const url = URL.createObjectURL(await response.blob());
    if (download) {
        const link = el("a");
        link.href = url;
        link.download = item.original_filename;
        document.body.append(link);
        link.click();
        link.remove();
    } else {
        window.open(url, "_blank", "noopener");
    }
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

const SHARE_AUDIENCES = [
    ["friends", "My friends"],
    ["public", "Everyone on Daymark"],
];

// A shared material. The owner's own card also gets controls to change who
// can see it, unshare it, or delete it. `onOwnerChange` runs after unsharing
// or deleting (default: the card is removed). Who a material is shared with
// is only ever shown to its owner: for others the API leaves it out.
function sharedDocumentCard(item, { onChange = null, onOwnerChange = null, showOwner = true } = {}) {
    const card = el("article", "shared-card");

    const top = el("div", "shared-card-top");
    const fileType = el("span", "shared-file-type", item.file_type.toUpperCase());
    const heading = el("div", "shared-card-heading");
    const title = el("h3", "", item.title);
    const course = el("p", "shared-course",
        [item.course_code, item.course_name, item.semester_name].filter(Boolean).join(" · "));
    heading.append(title, course);
    top.append(fileType, heading);
    card.append(top);

    if (item.description) card.append(el("p", "shared-description", item.description));

    const meta = el("div", "shared-meta");
    meta.append(el("span", "document-chip", CATEGORY_LABELS[item.category] || "Other"));
    meta.append(el("span", "shared-meta-text", `${formatFileSize(item.file_size)} · ${formatShortDate(item.uploaded_at)}`));
    card.append(meta);

    const footer = el("div", "shared-card-footer");
    if (showOwner) {
        const owner = el("a", "shared-owner");
        owner.href = profileUrl(item.owner.username);
        owner.append(avatar(item.owner.full_name, "small", item.owner.avatar_url), item.is_mine ? "You" : item.owner.full_name);
        footer.append(owner);
    }

    const actions = el("div", "shared-actions");
    const safe = (work) => async (event) => {
        const target = event.currentTarget;
        target.disabled = true;
        try {
            await work();
        } catch (error) {
            setPageMessage(error.message, true);
        } finally {
            target.disabled = false;
        }
    };

    actions.append(
        button("Open", safe(() => openSharedFile(item, false)), { className: "icon-text-button", icon: "file", title: `Open ${item.title}` }),
        button("", safe(() => openSharedFile(item, true)), { className: "icon-text-button", icon: "download", title: `Download ${item.title}` }),
    );

    if (!item.is_mine) {
        const like = button(String(item.like_count), safe(async () => {
            const state = await apiJson(`/api/shared/documents/${item.id}/like`,
                { method: item.liked_by_me ? "DELETE" : "POST" }, "Could not update your like.");
            item.like_count = state.like_count;
            item.liked_by_me = state.liked_by_me;
            like.lastChild.textContent = String(item.like_count);
            like.classList.toggle("active", item.liked_by_me);
            like.setAttribute("aria-pressed", String(item.liked_by_me));
        }), { className: `icon-text-button${item.liked_by_me ? " active" : ""}`, icon: "heart", title: `Like ${item.title}` });
        // The button's last child is its label text node, updated in place above.
        like.setAttribute("aria-pressed", String(item.liked_by_me));

        const save = button(item.saved_by_me ? "Saved" : "Save", safe(async () => {
            const state = await apiJson(`/api/shared/documents/${item.id}/save`,
                { method: item.saved_by_me ? "DELETE" : "POST" }, "Could not update saved materials.");
            item.saved_by_me = state.saved_by_me;
            save.lastChild.textContent = item.saved_by_me ? "Saved" : "Save";
            save.classList.toggle("active", item.saved_by_me);
            save.setAttribute("aria-pressed", String(item.saved_by_me));
            setPageMessage(item.saved_by_me ? `“${item.title}” saved.` : `“${item.title}” removed from saved.`);
            if (onChange) await onChange();
        }), { className: `icon-text-button${item.saved_by_me ? " active" : ""}`, icon: "bookmark", title: `Save ${item.title}` });
        save.setAttribute("aria-pressed", String(item.saved_by_me));

        const report = button("", () => openReportDialog("document", item.id, `“${item.title}”`),
            { className: "icon-text-button subtle", icon: "flag", title: `Report ${item.title}` });
        actions.append(like, save, report);
    } else if (item.like_count) {
        actions.append(el("span", "shared-like-count", `${item.like_count} like${item.like_count === 1 ? "" : "s"}`));
    }

    footer.append(actions);
    card.append(footer);
    if (item.is_mine && item.visibility && item.visibility !== "private") {
        card.append(sharedOwnerControls(item, card, onOwnerChange));
    }
    return card;
}

function sharedOwnerControls(item, card, onOwnerChange) {
    const bar = el("div", "shared-manage");

    const label = el("label", "shared-audience");
    const select = el("select");
    select.setAttribute("aria-label", `Who can see ${item.title}`);
    SHARE_AUDIENCES.forEach(([value, text]) => {
        const option = el("option", "", text);
        option.value = value;
        select.append(option);
    });
    select.value = item.visibility;
    label.append(el("span", "", "Shared with"), select);
    select.addEventListener("change", async () => {
        const previous = item.visibility;
        select.disabled = true;
        try {
            const state = await apiJson(`/api/shared/documents/${item.id}/visibility`, {
                method: "PUT",
                body: JSON.stringify({ visibility: select.value }),
            }, "Could not change who can see this material.");
            item.visibility = state.visibility;
            setPageMessage(item.visibility === "public"
                ? `“${item.title}” is now shared with everyone on Daymark.`
                : `“${item.title}” is now shared with your friends only.`);
        } catch (error) {
            select.value = previous;
            setPageMessage(error.message, true);
        } finally {
            select.disabled = false;
        }
    });

    const removed = async (message) => {
        setPageMessage(message);
        if (onOwnerChange) await onOwnerChange();
        else card.remove();
    };

    const unshare = button("Unshare", async (event) => {
        const target = event.currentTarget;
        const confirmed = await confirmDelete({
            title: `Stop sharing “${item.title}”?`,
            description: "Nobody else will be able to see or download it, including students who saved it. It stays in your library, and you can share it again later.",
            confirmLabel: "Unshare",
            eyebrow: "UNSHARE",
        });
        if (!confirmed) return;
        target.disabled = true;
        try {
            await apiJson(`/api/shared/documents/${item.id}/visibility`, {
                method: "PUT",
                body: JSON.stringify({ visibility: "private" }),
            }, "Could not unshare this material.");
            await removed(`“${item.title}” is no longer shared. It is still in your library.`);
        } catch (error) {
            setPageMessage(error.message, true);
            target.disabled = false;
        }
    }, { className: "icon-text-button", icon: "close", title: `Unshare ${item.title}` });

    const remove = button("Delete", async (event) => {
        const target = event.currentTarget;
        const confirmed = await confirmDelete({
            title: `Delete “${item.title}”?`,
            description: "The file will be permanently deleted from your library, and everyone you shared it with will lose access. This cannot be undone.",
            confirmLabel: "Delete material",
        });
        if (!confirmed) return;
        target.disabled = true;
        try {
            await apiJson(`/api/shared/documents/${item.id}`, { method: "DELETE" },
                "Could not delete this material.");
            await removed(`“${item.title}” was deleted.`);
        } catch (error) {
            setPageMessage(error.message, true);
            target.disabled = false;
        }
    }, { className: "icon-text-button danger", icon: "trash", title: `Delete ${item.title}` });

    const buttons = el("div", "shared-manage-actions");
    buttons.append(unshare, remove);
    bar.append(label, buttons);
    return bar;
}
