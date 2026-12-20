"use strict";

const panel = document.querySelector("#panel");
const tabs = [...document.querySelectorAll(".social-tabs [role=tab]")];
const TAB_NAMES = ["friends", "requests", "find", "blocked"];

let activeTab = TAB_NAMES.includes(location.hash.slice(1)) ? location.hash.slice(1) : "friends";
let lastSearch = "";

function setCount(id, count, alert = false) {
    const badge = document.querySelector(id);
    badge.textContent = String(count);
    badge.classList.toggle("alert", alert && count > 0);
}

function showTab(name) {
    activeTab = name;
    history.replaceState(null, "", `#${name}`);
    tabs.forEach((tab) => {
        const selected = tab.dataset.tab === name;
        tab.setAttribute("aria-selected", String(selected));
        tab.tabIndex = selected ? 0 : -1;
    });
    panel.setAttribute("aria-labelledby", `tab-${name}`);
    return renderTab();
}

function peopleList(people, emptyState) {
    if (!people.length) return emptyState;
    const list = el("div", "people-list");
    people.forEach((person) => list.append(personCard(person, refresh)));
    return list;
}

async function refreshCounts() {
    const [friends, requests] = await Promise.all([
        apiJson("/api/social/friends", {}, "Could not load your friends."),
        apiJson("/api/social/friends/requests", {}, "Could not load friend requests."),
    ]);
    setCount("#count-friends", friends.length);
    setCount("#count-requests", requests.incoming.length, true);
    return { friends, requests };
}

async function renderFriends({ friends }) {
    panel.replaceChildren(peopleList(friends, uiEmptyState({
        title: "No friends yet",
        text: "Find classmates by name or username, or check the suggestions.",
        icon: "users",
        action: button("Find people", () => showTab("find"), { className: "btn primary" }),
    })));
}

async function renderRequests({ requests }) {
    const incomingHeading = el("div", "section-heading");
    incomingHeading.append(el("h2", "", "Received"));
    const outgoingHeading = el("div", "section-heading");
    outgoingHeading.append(el("h2", "", "Sent"));
    panel.replaceChildren(
        incomingHeading,
        peopleList(requests.incoming, uiEmptyState({ title: "No requests waiting", icon: "userPlus" })),
        outgoingHeading,
        peopleList(requests.outgoing, uiEmptyState({ title: "No sent requests", icon: "userPlus" })),
    );
}

async function renderFind() {
    const form = el("form", "search-row");
    form.setAttribute("role", "search");
    const input = el("input");
    input.type = "search";
    input.placeholder = "Search by name or @username";
    input.minLength = 2;
    input.maxLength = 80;
    input.value = lastSearch;
    input.setAttribute("aria-label", "Search students");
    const submit = el("button", "btn primary");
    submit.type = "submit";
    submit.append(uiIcon("search"), "Search");
    form.append(input, submit);

    const results = el("div");
    const suggestionsHeading = el("div", "section-heading");
    suggestionsHeading.append(
        el("h2", "", "Suggested for you"),
        el("p", "", "Based on mutual friends, course codes, and your university."),
    );
    const suggestions = el("div");

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        lastSearch = input.value.trim();
        await runSearch(results);
    });

    panel.replaceChildren(form, results, suggestionsHeading, suggestions);
    if (lastSearch.length >= 2) await runSearch(results);

    const suggested = await apiJson("/api/social/people/suggestions", {}, "Could not load suggestions.");
    suggestions.replaceChildren(peopleList(suggested, uiEmptyState({
        title: "No suggestions yet",
        text: "Add your university on your profile and course codes on your courses to get suggestions.",
        icon: "lightbulb",
        action: (() => {
            const link = el("a", "btn", "Edit my profile");
            link.href = "profile.html#edit";
            return link;
        })(),
    })));
}

async function runSearch(results) {
    if (lastSearch.length < 2) {
        results.replaceChildren();
        setPageMessage("Type at least 2 characters to search.");
        return;
    }
    const heading = el("div", "section-heading");
    heading.append(el("h2", "", `Results for “${lastSearch}”`));
    const people = await apiJson(
        `/api/social/people/search?q=${encodeURIComponent(lastSearch)}`, {}, "Search failed.",
    );
    results.replaceChildren(heading, peopleList(people, uiEmptyState({
        title: "No students found",
        text: "Check the spelling, or ask your classmate for their @username.",
        icon: "search",
    })));
    setPageMessage("");
}

async function renderBlocked() {
    const blocked = await apiJson("/api/social/blocks", {}, "Could not load blocked students.");
    const note = el("p", "field-help",
        "Blocked students cannot see your profile or shared materials, or send you requests. They are not told they were blocked.");
    panel.replaceChildren(note, peopleList(blocked, uiEmptyState({ title: "You haven’t blocked anyone", icon: "ban" })));
}

async function renderTab() {
    try {
        const data = await refreshCounts();
        if (activeTab === "friends") await renderFriends(data);
        else if (activeTab === "requests") await renderRequests(data);
        else if (activeTab === "find") await renderFind();
        else await renderBlocked();
    } catch (error) {
        panel.replaceChildren(uiEmptyState({ title: "Could not load this section", text: error.message }));
    }
}

// Called after any friend action so counts and lists stay current.
async function refresh() {
    await renderTab();
    const badge = document.querySelector('a[href="friends.html"] .nav-badge');
    const waiting = Number(document.querySelector("#count-requests").textContent);
    if (badge && !waiting) badge.remove();
    else if (badge) badge.textContent = String(waiting);
}

tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => showTab(tab.dataset.tab));
    tab.addEventListener("keydown", (event) => {
        const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
        if (!step) return;
        const next = tabs[(index + step + tabs.length) % tabs.length];
        next.focus();
        showTab(next.dataset.tab);
    });
});

(async function start() {
    try {
        await loadShellUser();
    } catch (error) {
        setPageMessage(error.message, true);
        return;
    }
    await showTab(activeTab);
})();
