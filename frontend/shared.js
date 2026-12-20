"use strict";

const PAGE_SIZE = 18;
const results = document.querySelector("#shared-results");
const resultCount = document.querySelector("#result-count");
const filters = document.querySelector("#shared-filters");
const scopeTabs = [...document.querySelectorAll(".social-tabs [role=tab]")];

const params = new URLSearchParams(location.search);
let scope = ["everyone", "friends", "saved", "mine"].includes(params.get("scope"))
    ? params.get("scope") : "everyone";
let items = [];
let total = 0;
let requestNumber = 0;

document.querySelector("#filter-code").value = params.get("course_code") || "";
document.querySelector("#filter-q").value = params.get("q") || "";

const EMPTY = {
    everyone: ["Nothing shared yet", "Be the first: share your notes from My Library."],
    friends: ["Your friends haven’t shared anything", "Add classmates as friends to see what they share."],
    saved: ["No saved materials", "Use Save on any shared material to keep it here."],
    mine: ["You haven’t shared anything", "Open a course in My Library and choose Share on a file."],
};

function query(offset) {
    const search = new URLSearchParams({ scope, sort: document.querySelector("#filter-sort").value });
    const q = document.querySelector("#filter-q").value.trim();
    const code = document.querySelector("#filter-code").value.trim();
    const category = document.querySelector("#filter-category").value;
    if (q) search.set("q", q);
    if (code) search.set("course_code", code);
    if (category) search.set("category", category);
    search.set("limit", String(PAGE_SIZE));
    search.set("offset", String(offset));
    return search;
}

function render() {
    resultCount.textContent = `${total} material${total === 1 ? "" : "s"}`;
    if (!items.length) {
        const filtered = ["filter-q", "filter-code", "filter-category"]
            .some((id) => document.querySelector(`#${id}`).value.trim());
        const [title, text] = filtered
            ? ["No materials match", "Try a different search, course code, or category."]
            : EMPTY[scope];
        let action = null;
        if (!filtered && (scope === "mine" || scope === "everyone")) {
            action = el("a", "btn primary", "Go to My Library");
            action.href = "library.html";
        } else if (!filtered && scope === "friends") {
            action = el("a", "btn primary", "Find friends");
            action.href = "friends.html#find";
        }
        results.replaceChildren(uiEmptyState({ title, text, icon: "share", action }));
        return;
    }
    const grid = el("div", "shared-grid");
    items.forEach((item) => grid.append(sharedDocumentCard(item, {
        // On the Saved tab, unsaving should remove the card.
        onChange: scope === "saved" ? () => load() : null,
        // After unsharing or deleting your own material, refresh the list and count.
        onOwnerChange: () => load(),
    })));
    results.replaceChildren(grid);
    if (items.length < total) {
        const more = button(`Load more (${total - items.length} left)`, async (event) => {
            event.currentTarget.disabled = true;
            await load(true);
        }, { className: "btn load-more" });
        results.append(more);
    }
}

async function load(append = false) {
    const thisRequest = ++requestNumber;
    try {
        const page = await apiJson(`/api/shared/documents?${query(append ? items.length : 0)}`,
            {}, "Could not load shared materials.");
        if (thisRequest !== requestNumber) return; // A newer search replaced this one.
        items = append ? items.concat(page.items) : page.items;
        total = page.total;
        render();
    } catch (error) {
        results.replaceChildren(uiEmptyState({ title: "Could not load materials", text: error.message }));
    }
}

function selectScope(next) {
    scope = next;
    scopeTabs.forEach((tab) => {
        const selected = tab.dataset.scope === scope;
        tab.setAttribute("aria-selected", String(selected));
        tab.tabIndex = selected ? 0 : -1;
    });
    const url = new URL(location.href);
    url.searchParams.set("scope", scope);
    history.replaceState(null, "", url);
    return load();
}

scopeTabs.forEach((tab, index) => {
    tab.addEventListener("click", () => selectScope(tab.dataset.scope));
    tab.addEventListener("keydown", (event) => {
        const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
        if (!step) return;
        const next = scopeTabs[(index + step + scopeTabs.length) % scopeTabs.length];
        next.focus();
        selectScope(next.dataset.scope);
    });
});

let searchTimer = null;
filters.addEventListener("input", (event) => {
    if (event.target.tagName === "SELECT") return;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => load(), 300);
});
filters.addEventListener("change", (event) => {
    if (event.target.tagName === "SELECT") load();
});
filters.addEventListener("submit", (event) => {
    event.preventDefault();
    clearTimeout(searchTimer);
    load();
});

async function fillCourseCodes() {
    const subjects = await apiJson("/api/subjects", {}, "").catch(() => []);
    const list = document.querySelector("#my-course-codes");
    const codes = [...new Set(subjects.map((subject) => subject.code).filter(Boolean))];
    list.replaceChildren(...codes.map((code) => {
        const option = el("option");
        option.value = code;
        return option;
    }));
}

(async function start() {
    try {
        await loadShellUser();
    } catch (error) {
        setPageMessage(error.message, true);
        return;
    }
    fillCourseCodes();
    await selectScope(scope);
})();
