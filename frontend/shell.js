"use strict";

// The app shell shared by every signed-in page: sidebar, top bar, user menu,
// and the icon set. Runs before each page script, which fills in the user's name.

// Outline icons in the Lucide style, drawn on a 24px grid.
const ICON_PATHS = {
    dashboard: '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>',
    calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
    bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0"/>',
    courses: '<path d="M2 4h6a4 4 0 0 1 4 4v13a3 3 0 0 0-3-3H2z"/><path d="M22 4h-6a4 4 0 0 0-4 4v13a3 3 0 0 1 3-3h7z"/>',
    assignment: '<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><path d="m9 14 2 2 4-4"/>',
    exam: '<path d="M22 10 12 5 2 10l10 5z"/><path d="M6 12v5c3 3 9 3 12 0v-5M22 10v6"/>',
    plan: '<path d="M10 6h11M10 12h11M10 18h11M3 6l1 1 2-2M3 12l1 1 2-2M3 18l1 1 2-2"/>',
    library: '<path d="M4 4v16M8 8v12M12 6v14M16 6l4 14"/>',
    sparkles: '<path d="m12 3-1.9 5.6a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-2.1a2 2 0 0 1-1.3-1.3z"/><path d="M20 3v4M22 5h-4"/>',
    history: '<path d="M3 12a9 9 0 1 0 9-9 9.7 9.7 0 0 0-6.7 2.7L3 8"/><path d="M3 3v5h5M12 7v5l4 2"/>',
    chart: '<path d="M3 3v16a2 2 0 0 0 2 2h16M8 17v-4M13 17V7M18 17v-7"/>',
    user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
    menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
    close: '<path d="M18 6 6 18M6 6l12 12"/>',
    plus: '<path d="M5 12h14M12 5v14"/>',
    chevrons: '<path d="m7 15 5 5 5-5M7 9l5-5 5 5"/>',
    left: '<path d="m15 18-6-6 6-6"/>',
    right: '<path d="m9 18 6-6-6-6"/>',
    arrowRight: '<path d="M5 12h14m-7-7 7 7-7 7"/>',
    arrowUp: '<path d="m5 12 7-7 7 7M12 19V5"/>',
    check: '<path d="M20 6 9 17l-5-5"/>',
    trash: '<path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
    undo: '<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-15-6.7L3 13"/>',
    edit: '<path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
    file: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7z"/><path d="M14 2v5h6M8 13h8M8 17h8"/>',
    upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/>',
    lightbulb: '<path d="M15 14c.2-1 .7-1.7 1.5-2.5a6 6 0 1 0-9 0c.8.8 1.3 1.5 1.5 2.5M9 18h6M10 22h4"/>',
    users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8"/>',
    userPlus: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M19 8v6M22 11h-6"/>',
    share: '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.6 13.5 6.8 4M15.4 6.5l-6.8 4"/>',
    heart: '<path d="M19 14c1.5-1.5 3-3.2 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.8 0-3 .5-4.5 2-1.5-1.5-2.7-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4 3 5.5l7 7z"/>',
    bookmark: '<path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>',
    flag: '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1zM4 22v-7"/>',
    search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>',
    ban: '<circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/>',
    archive: '<rect x="2" y="3" width="20" height="5" rx="1"/><path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8M10 12h4"/>',
};

function uiIcon(name) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("class", "icon");
    svg.setAttribute("aria-hidden", "true");
    svg.innerHTML = ICON_PATHS[name] || ""; // Static strings from the table above only.
    return svg;
}

// <span data-icon="plus"></span> in page markup becomes the matching icon.
function hydrateIcons(root) {
    root.querySelectorAll("[data-icon]").forEach((holder) => {
        holder.replaceChildren(uiIcon(holder.dataset.icon));
    });
}

// The one empty-state component: icon, short title, one sentence, optional link or button.
function uiEmptyState({ title, text = "", icon = "file", action = null, className = "" }) {
    const box = document.createElement("div");
    box.className = `empty-state ${className}`.trim();
    const holder = document.createElement("span");
    holder.className = "empty-icon";
    holder.append(uiIcon(icon));
    const heading = document.createElement("strong");
    heading.textContent = title;
    box.append(holder, heading);
    if (text) {
        const paragraph = document.createElement("p");
        paragraph.textContent = text;
        box.append(paragraph);
    }
    if (action) box.append(action);
    return box;
}

// The one confirmation for anything that deletes or removes. The student has
// 10 seconds to choose; if they don't, it closes as "Cancel", so nothing is
// ever deleted by waiting. Resolves true only when they confirm.
const CONFIRM_DELETE_SECONDS = 10;
let confirmDeleteCount = 0;

function confirmDelete({
    title,
    description,
    confirmLabel = "Delete",
    eyebrow = "CONFIRM DELETE",
}) {
    return new Promise((resolve) => {
        const id = `confirm-delete-${++confirmDeleteCount}`;
        const dialog = document.createElement("dialog");
        dialog.className = "delete-dialog";
        dialog.setAttribute("aria-labelledby", `${id}-title`);
        dialog.setAttribute("aria-describedby", `${id}-description`);
        dialog.innerHTML = `
            <div class="delete-dialog-content">
                <span class="delete-dialog-icon" aria-hidden="true">!</span>
                <p class="eyebrow"></p>
                <h2 id="${id}-title"></h2>
                <p id="${id}-description" class="delete-dialog-description"></p>
                <p class="delete-countdown">
                    Choose an option within <strong><span class="delete-seconds"></span>s</strong>
                </p>
                <div class="delete-dialog-actions">
                    <button class="cancel-button" type="button">Cancel</button>
                    <button class="confirm-delete-button" type="button"></button>
                </div>
            </div>`;
        // Text is set as text, never as HTML: titles come from user content.
        dialog.querySelector(".eyebrow").textContent = eyebrow;
        dialog.querySelector("h2").textContent = title;
        dialog.querySelector(".delete-dialog-description").textContent = description;
        dialog.querySelector(".confirm-delete-button").textContent = confirmLabel;

        const seconds = dialog.querySelector(".delete-seconds");
        let secondsLeft = CONFIRM_DELETE_SECONDS;
        seconds.textContent = String(secondsLeft);
        const timer = window.setInterval(() => {
            secondsLeft -= 1;
            seconds.textContent = String(secondsLeft);
            if (secondsLeft <= 0) finish(false);
        }, 1000);

        let done = false;
        function finish(confirmed) {
            if (done) return;
            done = true;
            window.clearInterval(timer);
            if (dialog.open) dialog.close();
            dialog.remove();
            resolve(confirmed);
        }

        dialog.querySelector(".cancel-button").addEventListener("click", () => finish(false));
        dialog.querySelector(".confirm-delete-button").addEventListener("click", () => finish(true));
        dialog.addEventListener("cancel", (event) => {
            event.preventDefault();
            finish(false);
        });
        dialog.addEventListener("click", (event) => {
            if (event.target === dialog) finish(false);
        });

        document.body.append(dialog);
        dialog.showModal();
        // Start on the safe choice so Enter or Space never deletes by accident.
        dialog.querySelector(".cancel-button").focus();
    });
}

(function buildShell() {
    const NAV = [
        ["Overview", [
            ["app.html", "Dashboard", "dashboard"],
            ["calendar.html", "Calendar", "calendar"],
            ["notifications.html", "Notifications", "bell"],
        ]],
        ["Coursework", [
            ["courses.html", "My Courses", "courses"],
            ["assignments.html", "Assignments", "assignment"],
            ["examinations.html", "Examinations", "exam"],
            ["study-plans.html", "Study Plans", "plan"],
            ["past-semesters.html", "Past Semesters", "archive"],
        ]],
        ["Study", [
            ["library.html", "My Library", "library"],
            ["assistant.html", "AI Assistant", "sparkles"],
            ["chat-history.html", "Chat History", "history"],
        ]],
        ["Community", [
            ["friends.html", "Friends", "users"],
            ["shared.html", "Shared Materials", "share"],
            ["profile.html", "My Profile", "user"],
        ]],
        ["Insights", [
            ["performance.html", "Performance", "chart"],
        ]],
    ];

    const sidebar = document.querySelector(".sidebar");
    const topbar = document.querySelector(".topbar");
    if (!sidebar || !topbar) return;

    const file = window.location.pathname.split("/").pop().replace(/\.html$/, "") || "app";
    const isSubjectPage = file === "subject-library";
    const currentHref = `${isSubjectPage ? "library" : file}.html`;
    const items = NAV.flatMap(([, links]) => links);
    const current = items.find(([href]) => href === currentHref);
    const pageName = current ? current[1] : "Account";

    sidebar.id = "sidebar";
    sidebar.setAttribute("aria-label", "Main navigation");
    sidebar.innerHTML = `
        <div class="sidebar-brand">
            <a class="brand" href="app.html" aria-label="Daymark dashboard">
                <img class="brand-mark" src="logo.svg" alt="" width="26" height="26" /><span>daymark</span>
            </a>
            <button class="sidebar-close" type="button" aria-label="Close menu"><span data-icon="close"></span></button>
        </div>
        <nav class="sidebar-nav" aria-label="Pages">
            ${NAV.map(([group, links]) => `
                <div class="nav-group">
                    <p class="nav-group-label">${group}</p>
                    ${links.map(([href, label, icon]) => `
                        <a class="nav-item${href === currentHref ? " active" : ""}" href="${href}"${href === currentHref && !isSubjectPage ? ' aria-current="page"' : ""}>
                            <span data-icon="${icon}"></span>${label}
                        </a>`).join("")}
                </div>`).join("")}
        </nav>
        <div class="sidebar-footer">
            <div id="profile-menu" class="profile-menu">
                <button id="profile-menu-button" class="profile-menu-button" type="button"
                    aria-controls="profile-dropdown" aria-expanded="false">
                    <span class="avatar" aria-hidden="true"><span id="user-initial">·</span></span>
                    <span id="menu-user-name" class="profile-dropdown-name">Student</span>
                    <span data-icon="chevrons"></span>
                </button>
                <div id="profile-dropdown" class="profile-dropdown">
                    <a class="profile-account" href="profile.html"><span data-icon="user"></span>My profile</a>
                    <a class="profile-account" href="account.html"><span data-icon="user"></span>Account settings</a>
                    <button class="profile-logout" type="button"><span data-icon="logout"></span>Log out</button>
                </div>
            </div>
        </div>`;

    topbar.innerHTML = `
        <button class="menu-toggle" type="button" aria-controls="sidebar" aria-expanded="false" aria-label="Open menu">
            <span data-icon="menu"></span>
        </button>
        <nav aria-label="Breadcrumb">
            <ol class="breadcrumb">
                ${isSubjectPage
                    ? '<li><a href="library.html">My Library</a></li><li id="breadcrumb-subject" aria-current="page">Subject</li>'
                    : `<li aria-current="page">${pageName}</li>`}
            </ol>
        </nav>`;

    const overlay = document.createElement("div");
    overlay.className = "sidebar-overlay";
    sidebar.after(overlay);
    hydrateIcons(document);

    const main = document.querySelector(".main-content");
    const toggle = topbar.querySelector(".menu-toggle");
    const drawerQuery = window.matchMedia("(max-width: 1024px)");

    function setDrawer(open, restoreFocus = true) {
        document.body.classList.toggle("nav-open", open);
        toggle.setAttribute("aria-expanded", String(open));
        main.inert = open;
        if (open) {
            sidebar.querySelector(".sidebar-close").focus();
        } else if (restoreFocus) {
            toggle.focus();
        }
    }

    toggle.addEventListener("click", () => setDrawer(true));
    overlay.addEventListener("click", () => setDrawer(false));
    sidebar.querySelector(".sidebar-close").addEventListener("click", () => setDrawer(false));
    drawerQuery.addEventListener("change", () => setDrawer(false, false));

    const menu = sidebar.querySelector("#profile-menu");
    const button = menu.querySelector("#profile-menu-button");
    const dropdown = menu.querySelector("#profile-dropdown");

    function setMenu(open) {
        button.setAttribute("aria-expanded", String(open));
        dropdown.classList.toggle("open", open);
    }

    button.addEventListener("click", () => setMenu(button.getAttribute("aria-expanded") !== "true"));
    document.addEventListener("click", (event) => {
        if (!menu.contains(event.target)) setMenu(false);
    });
    menu.addEventListener("focusout", (event) => {
        if (event.relatedTarget && !menu.contains(event.relatedTarget)) setMenu(false);
    });
    document.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        if (dropdown.classList.contains("open")) {
            setMenu(false);
            button.focus();
        } else if (document.body.classList.contains("nav-open")) {
            setDrawer(false);
        }
    });
    menu.querySelector(".profile-logout").addEventListener("click", () => {
        sessionStorage.removeItem("access_token");
        window.location.replace("login.html");
    });

    refreshSidebarAvatar();

    // Show how many friend requests are waiting next to "Friends".
    const token = sessionStorage.getItem("access_token");
    const friendsLink = sidebar.querySelector('a[href="friends.html"]');
    if (token && friendsLink && window.APP_CONFIG) {
        fetch(`${window.APP_CONFIG.API_BASE_URL}/api/social/friends/requests/count`, {
            headers: { Authorization: `Bearer ${token}` },
        })
            .then((response) => (response.ok ? response.json() : null))
            .then((result) => {
                if (!result || !result.incoming) return;
                const badge = document.createElement("span");
                badge.className = "nav-badge";
                badge.textContent = result.incoming > 99 ? "99+" : String(result.incoming);
                badge.setAttribute("aria-label", `${result.incoming} friend request${result.incoming === 1 ? "" : "s"} waiting`);
                friendsLink.append(badge);
            })
            .catch(() => {});
    }
})();

// Shows the student's profile picture in the sidebar account menu, or their
// initial when they have none. Called again after the picture changes.
function refreshSidebarAvatar() {
    const token = sessionStorage.getItem("access_token");
    const holder = document.querySelector(".profile-menu-button .avatar");
    if (!token || !holder || !window.APP_CONFIG) return;
    const base = window.APP_CONFIG.API_BASE_URL;
    const headers = { Authorization: `Bearer ${token}` };
    fetch(`${base}/api/social/profile`, { headers })
        .then((response) => (response.ok ? response.json() : null))
        .then((profile) => {
            holder.querySelector("img")?.remove();
            holder.classList.remove("has-image");
            if (!profile || !profile.avatar_url) return null;
            return fetch(`${base}${profile.avatar_url}`, { headers })
                .then((response) => (response.ok ? response.blob() : null))
                .then((blob) => {
                    if (!blob) return;
                    const image = document.createElement("img");
                    image.src = URL.createObjectURL(blob);
                    image.alt = "";
                    holder.append(image);
                    holder.classList.add("has-image");
                });
        })
        .catch(() => {});
}
