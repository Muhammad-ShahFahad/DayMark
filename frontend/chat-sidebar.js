"use strict";

// The saved-conversation list: grouping by date, search, rename, and delete.

function dateGroup(value) {
    const date = new Date(value);
    const today = new Date();
    const startOfToday = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    const startOfDate = new Date(date.getFullYear(), date.getMonth(), date.getDate());
    const daysAgo = Math.floor((startOfToday - startOfDate) / 86400000);
    if (daysAgo <= 0) return "Today";
    if (daysAgo === 1) return "Yesterday";
    if (daysAgo <= 7) return "Previous 7 days";
    return "Older";
}

function renderConversations() {
    if (!groupsContainer) return;
    groupsContainer.replaceChildren();
    const grouped = new Map([
        ["Today", []],
        ["Yesterday", []],
        ["Previous 7 days", []],
        ["Older", []],
    ]);
    conversations.forEach((conversation) => {
        grouped.get(dateGroup(conversation.updated_at)).push(conversation);
    });

    let hasConversations = false;
    for (const [label, items] of grouped) {
        if (items.length === 0) continue;
        hasConversations = true;
        const group = document.createElement("section");
        group.className = "conversation-group";
        const heading = document.createElement("h2");
        heading.textContent = label;
        group.append(heading);

        items.forEach((conversation) => {
            const item = document.createElement("div");
            item.className = "conversation-item";
            if (activeConversation && conversation.id === activeConversation.id) {
                item.classList.add("active");
            }

            const selectButton = document.createElement("button");
            selectButton.className = "conversation-select";
            selectButton.type = "button";
            selectButton.addEventListener("click", () => openConversation(conversation));
            const title = document.createElement("strong");
            title.textContent = conversation.title;
            const subject = document.createElement("span");
            subject.textContent = [
                conversation.subject_name || "General",
                formatDate(conversation.updated_at),
            ].join(" · ");
            selectButton.append(title, subject);

            const actions = document.createElement("div");
            actions.className = "conversation-actions";
            const rename = document.createElement("button");
            rename.type = "button";
            rename.textContent = "Edit";
            rename.setAttribute("aria-label", `Rename ${conversation.title}`);
            rename.addEventListener("click", () => renameConversation(conversation));
            const remove = document.createElement("button");
            remove.type = "button";
            remove.textContent = "Delete";
            remove.setAttribute("aria-label", `Delete ${conversation.title}`);
            remove.addEventListener("click", () => deleteConversation(conversation));
            actions.append(rename, remove);
            item.append(selectButton, actions);
            group.append(item);
        });
        groupsContainer.append(group);
    }

    if (!hasConversations) {
        const empty = document.createElement("p");
        empty.className = "conversation-empty";
        if (searchInput && searchInput.value.trim()) {
            empty.textContent = "No conversations match your search.";
        } else {
            empty.textContent = "No saved conversations yet. ";
            const link = document.createElement("a");
            link.href = "assistant.html?new=1";
            link.textContent = "Start a chat";
            empty.append(link);
        }
        groupsContainer.append(empty);
    }
}

async function loadConversations(search = "") {
    const query = new URLSearchParams({ limit: "200" });
    if (requestedSubjectId) query.set("subject_id", String(requestedSubjectId));
    if (search.trim()) query.set("search", search.trim());
    const response = await apiRequest(`/api/ai/conversations?${query}`);
    if (!response.ok) throw new Error(await errorMessage(response, "Could not load chat history."));
    conversations = await response.json();
    renderConversations();
}

function showNoConversation() {
    clearChat();
    setConversationHeader(null);
    renderConversations();
    showWelcome(conversations.length
        ? "Choose a conversation from the list to read it."
        : "Your saved conversations will appear here once you chat with the AI Study Assistant.");
}

async function renameConversation(conversation) {
    const title = window.prompt("Rename conversation", conversation.title);
    if (title === null || !title.trim()) return;
    try {
        const response = await apiRequest(`/api/ai/conversations/${conversation.id}`, {
            method: "PATCH",
            body: JSON.stringify({ title: title.trim() }),
        });
        if (!response.ok) throw new Error(await errorMessage(response, "Could not rename this conversation."));
        const updated = await response.json();
        conversations = conversations.map((item) => item.id === updated.id ? updated : item);
        if (activeConversation && activeConversation.id === updated.id) setConversationHeader(updated);
        renderConversations();
    } catch (error) {
        errorElement.textContent = error.message;
    }
}

async function deleteConversation(conversation) {
    const confirmed = await confirmDelete({
        title: `Delete “${conversation.title}”?`,
        description: "This conversation, its saved messages, and any PDFs generated in it will be permanently deleted.",
        confirmLabel: "Delete conversation",
    });
    if (!confirmed) return;
    try {
        const response = await apiRequest(`/api/ai/conversations/${conversation.id}`, { method: "DELETE" });
        if (!response.ok) throw new Error(await errorMessage(response, "Could not delete this conversation."));
        conversations = conversations.filter((item) => item.id !== conversation.id);
        if (activeConversation && activeConversation.id === conversation.id) {
            if (conversations.length > 0) {
                await openConversation(conversations[0]);
            } else {
                showNoConversation();
            }
        } else {
            renderConversations();
        }
    } catch (error) {
        errorElement.textContent = error.message;
    }
}

if (searchInput) {
    searchInput.addEventListener("input", () => {
        window.clearTimeout(searchTimer);
        searchTimer = window.setTimeout(async () => {
            try {
                await loadConversations(searchInput.value);
            } catch (error) {
                errorElement.textContent = error.message;
            }
        }, 180);
    });
}
