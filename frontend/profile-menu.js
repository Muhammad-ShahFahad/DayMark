"use strict";

const profileMenu = document.querySelector("#profile-menu");
const profileMenuButton = document.querySelector("#profile-menu-button");
const profileDropdown = document.querySelector("#profile-dropdown");
let profileMenuCloseTimer = null;

function setProfileMenuOpen(isOpen) {
    profileMenuButton.setAttribute("aria-expanded", String(isOpen));
    profileDropdown.classList.toggle("open", isOpen);
}

function cancelProfileMenuClose() {
    if (profileMenuCloseTimer !== null) {
        window.clearTimeout(profileMenuCloseTimer);
        profileMenuCloseTimer = null;
    }
}

function scheduleProfileMenuClose() {
    cancelProfileMenuClose();

    profileMenuCloseTimer = window.setTimeout(() => {
        setProfileMenuOpen(false);
        profileMenuCloseTimer = null;
    }, 250);
}

profileMenu.addEventListener("mouseenter", () => {
    cancelProfileMenuClose();
    setProfileMenuOpen(true);
});

profileMenu.addEventListener("mouseleave", scheduleProfileMenuClose);

profileMenu.addEventListener("focusin", () => {
    cancelProfileMenuClose();
    setProfileMenuOpen(true);
});

profileMenu.addEventListener("focusout", (event) => {
    if (!profileMenu.contains(event.relatedTarget)) {
        scheduleProfileMenuClose();
    }
});

profileMenuButton.addEventListener("click", (event) => {
    event.stopPropagation();
    cancelProfileMenuClose();

    const isOpen =
        profileMenuButton.getAttribute("aria-expanded") === "true";
    const supportsHover = window.matchMedia("(hover: hover)").matches;

    if (!supportsHover || event.detail === 0) {
        setProfileMenuOpen(!isOpen);
    } else if (!isOpen) {
        setProfileMenuOpen(true);
    }
});

document.addEventListener("click", (event) => {
    if (!profileMenu.contains(event.target)) {
        cancelProfileMenuClose();
        setProfileMenuOpen(false);
    }
});

document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
        cancelProfileMenuClose();
        profileMenuButton.focus();
        setProfileMenuOpen(false);
    }
});

document.querySelectorAll(".profile-logout").forEach((button) => {
    button.addEventListener("click", () => {
        sessionStorage.removeItem("access_token");
        window.location.replace("login.html");
    });
});

// On small screens the sidebar is a horizontal strip: keep the current page's tab in view.
(function centerActiveNavItem() {
    const sidebar = document.querySelector(".sidebar");
    const active = sidebar && sidebar.querySelector(".nav-item.active");
    if (!active || sidebar.scrollWidth <= sidebar.clientWidth) return;
    sidebar.scrollLeft = active.offsetLeft - (sidebar.clientWidth - active.offsetWidth) / 2;
})();
