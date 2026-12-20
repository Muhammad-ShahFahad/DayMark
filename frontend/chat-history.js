"use strict";

// Shared by assistant.html (data-view="assistant": compose and chat) and
// chat-history.html (data-view="history": browse, read, and delete saved chats).
const API_URL = window.APP_CONFIG.API_BASE_URL;
const token = sessionStorage.getItem("access_token");
const view = document.body.dataset.view === "history" ? "history" : "assistant";
const params = new URLSearchParams(window.location.search);
const requestedSubjectId = Number(params.get("subject_id")) || null;
const requestedConversationId = Number(params.get("conversation_id")) || null;

const groupsContainer = document.querySelector("#conversation-groups");
const searchInput = document.querySelector("#conversation-search");
const newConversationButton = document.querySelector("#new-conversation");
const continueLink = document.querySelector("#continue-conversation");
const titleElement = document.querySelector("#conversation-title");
const subtitleElement = document.querySelector("#conversation-subtitle");
const scopeElement = document.querySelector("#assistant-scope");
const messagesContainer = document.querySelector("#chat-messages");
const errorElement = document.querySelector("#chat-error");
const artifactsContainer = document.querySelector("#generated-artifacts");
const chatForm = document.querySelector("#chat-form");
const chatInput = document.querySelector("#chat-input");
const sendButton = document.querySelector("#send-message");
const subjectSelect = document.querySelector("#chat-subject");
const actionSelect = document.querySelector("#chat-action");
const documentPickerLabel = document.querySelector("#document-picker-label");
const documentSelect = document.querySelector("#chat-document");

let conversations = [];
let activeConversation = null;
let searchTimer = null;
let loading = false;
let userFirstName = "";

const SUGGESTIONS = [
    {
        action: "summarize",
        title: "Summarize my notes",
        detail: "Turn lecture material into key points",
        prompt: "Summarize the most important points from my latest notes.",
    },
    {
        action: "mcqs",
        title: "Quiz me",
        detail: "Practice with multiple-choice questions",
        prompt: "Create 10 multiple-choice questions to test my understanding.",
    },
    {
        action: "explain",
        title: "Explain a topic",
        detail: "Break down a difficult concept simply",
        prompt: "Explain this topic in simple terms with an example: ",
    },
    {
        action: "exam_plan",
        title: "Plan my exam prep",
        detail: "Build a day-by-day revision schedule",
        prompt: "Build me a revision plan for my upcoming exams.",
    },
];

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
    return result.detail || fallback;
}

function formatDate(value) {
    return new Intl.DateTimeFormat(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
    }).format(new Date(value));
}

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

function setUrlParam(name, value) {
    const url = new URL(window.location.href);
    if (value === null) {
        url.searchParams.delete(name);
    } else {
        url.searchParams.set(name, String(value));
    }
    url.searchParams.delete("new");
    window.history.replaceState(null, "", url);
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
    if (!response.ok) throw new Error(await responseError(response, "Could not load chat history."));
    conversations = await response.json();
    renderConversations();
}

function clearChat() {
    messagesContainer.replaceChildren();
    artifactsContainer.replaceChildren();
    errorElement.textContent = "";
}

function showWelcome(text) {
    const welcome = document.createElement("p");
    welcome.className = "chat-welcome";
    welcome.textContent = text;
    messagesContainer.append(welcome);
}

function useSuggestion(suggestion) {
    actionSelect.value = suggestion.action;
    chatInput.value = suggestion.prompt;
    resizeInput();
    chatInput.focus();
    chatInput.setSelectionRange(chatInput.value.length, chatInput.value.length);
}

function showAssistantWelcome(subjectId) {
    const welcome = document.createElement("div");
    welcome.className = "chat-welcome assistant-welcome";

    const badge = document.createElement("span");
    badge.className = "welcome-badge";
    badge.setAttribute("aria-hidden", "true");
    badge.append(uiIcon("sparkles"));

    const heading = document.createElement("h3");
    heading.textContent = userFirstName
        ? `Hi ${userFirstName}, what are we studying today?`
        : "What are we studying today?";

    const subjectName = subjectId ? subjectSelect.selectedOptions[0]?.textContent : "";
    const intro = document.createElement("p");
    intro.textContent = subjectName
        ? `Answers use your ${subjectName} materials. Pick a starting point or ask your own question.`
        : "Ask about your courses, deadlines, or any topic. Pick a starting point or type your own question.";

    const grid = document.createElement("div");
    grid.className = "suggestion-grid";
    SUGGESTIONS.forEach((suggestion) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "suggestion-card";
        const title = document.createElement("strong");
        title.textContent = suggestion.title;
        const detail = document.createElement("span");
        detail.textContent = suggestion.detail;
        button.append(title, detail);
        button.addEventListener("click", () => useSuggestion(suggestion));
        grid.append(button);
    });

    welcome.append(badge, heading, intro, grid);
    messagesContainer.append(welcome);
}

// Minimal, safe markdown: builds DOM nodes with textContent only (never innerHTML).
function appendInline(parent, text) {
    const pattern = /(\*\*[^*]+\*\*|`[^`]+`)/g;
    let last = 0;
    for (const match of text.matchAll(pattern)) {
        if (match.index > last) parent.append(text.slice(last, match.index));
        const token = match[0];
        const element = document.createElement(token.startsWith("**") ? "strong" : "code");
        element.textContent = token.startsWith("**") ? token.slice(2, -2) : token.slice(1, -1);
        parent.append(element);
        last = match.index + token.length;
    }
    if (last < text.length) parent.append(text.slice(last));
}

function renderMarkdown(container, text) {
    let paragraph = null;
    let list = null;
    let code = null;
    const closeBlocks = () => {
        paragraph = null;
        list = null;
    };

    text.split(/\r?\n/).forEach((line) => {
        if (line.trim().startsWith("```")) {
            closeBlocks();
            if (code) {
                code = null;
            } else {
                const pre = document.createElement("pre");
                code = document.createElement("code");
                pre.append(code);
                container.append(pre);
            }
            return;
        }
        if (code) {
            code.textContent += `${code.textContent ? "\n" : ""}${line}`;
            return;
        }
        if (!line.trim()) {
            closeBlocks();
            return;
        }
        const heading = line.match(/^#{1,4}\s+(.*)$/);
        const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
        const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
        if (heading) {
            closeBlocks();
            const element = document.createElement("h4");
            appendInline(element, heading[1]);
            container.append(element);
        } else if (bullet || numbered) {
            paragraph = null;
            const tag = bullet ? "UL" : "OL";
            if (!list || list.tagName !== tag) {
                list = document.createElement(tag.toLowerCase());
                container.append(list);
            }
            const item = document.createElement("li");
            appendInline(item, (bullet || numbered)[1]);
            list.append(item);
        } else {
            list = null;
            if (paragraph) {
                paragraph.append(document.createElement("br"));
            } else {
                paragraph = document.createElement("p");
                container.append(paragraph);
            }
            appendInline(paragraph, line);
        }
    });
}

function createMessageRow(role, content, { sources = [], pending = false } = {}) {
    const row = document.createElement("div");
    row.className = `chat-row ${role}`;
    const bubble = document.createElement("article");
    bubble.className = `chat-message ${role}${pending ? " pending" : ""}`;

    if (role === "assistant") {
        const avatar = document.createElement("span");
        avatar.className = "chat-avatar";
        avatar.setAttribute("aria-hidden", "true");
        avatar.append(uiIcon("sparkles"));
        row.append(avatar);
    }

    if (pending) {
        const dots = document.createElement("span");
        dots.className = "typing-dots";
        dots.setAttribute("aria-hidden", "true");
        dots.append(document.createElement("i"), document.createElement("i"), document.createElement("i"));
        const label = document.createElement("span");
        label.textContent = content;
        bubble.append(dots, label);
    } else if (role === "assistant") {
        renderMarkdown(bubble, content);
    } else {
        bubble.textContent = content;
    }

    if (sources.length > 0) {
        const sourceList = document.createElement("div");
        sourceList.className = "chat-message-source";
        sourceList.textContent = `Sources: ${sources.join(", ")}`;
        bubble.append(sourceList);
    }
    row.append(bubble);
    return row;
}

function createMessage(message) {
    const sources = message.metadata_json && message.metadata_json.sources;
    return createMessageRow(message.role, message.content, {
        sources: Array.isArray(sources) ? sources : [],
    });
}

function resizeInput() {
    if (!chatInput) return;
    chatInput.style.height = "auto";
    chatInput.style.height = `${Math.min(chatInput.scrollHeight, 200)}px`;
}

async function loadArtifacts(conversationId) {
    const response = await apiRequest(`/api/ai/conversations/${conversationId}/artifacts`);
    if (!response.ok) throw new Error(await responseError(response, "Could not load generated files."));
    const artifacts = await response.json();
    artifactsContainer.replaceChildren();
    artifacts.forEach((artifact) => {
        const button = document.createElement("button");
        button.className = "artifact-download";
        button.type = "button";
        button.textContent = `Download: ${artifact.title}`;
        button.addEventListener("click", () => downloadArtifact(artifact));
        artifactsContainer.append(button);
    });
}

async function downloadArtifact(artifact) {
    try {
        const response = await apiRequest(`/api/ai/artifacts/${artifact.id}/download`);
        if (!response.ok) throw new Error(await responseError(response, "Could not download this file."));
        const blob = await response.blob();
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = `${artifact.title.replace(/[^\w.-]+/g, "_")}.pdf`;
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
        errorElement.textContent = error.message;
    }
}

async function loadDocuments(subjectId) {
    if (!documentSelect) return;
    documentSelect.replaceChildren();
    const relevantOption = document.createElement("option");
    relevantOption.value = "";
    relevantOption.textContent = "Relevant subject materials";
    documentSelect.append(relevantOption);
    documentPickerLabel.hidden = !subjectId;
    if (!subjectId) return;

    const response = await apiRequest(`/api/library/${subjectId}/documents?archived=active`);
    if (!response.ok) throw new Error(await responseError(response, "Could not load subject documents."));
    const documents = await response.json();
    documents.filter((item) => item.processing_status === "ready").forEach((item) => {
        const option = document.createElement("option");
        option.value = String(item.id);
        option.textContent = item.title;
        documentSelect.append(option);
    });
}

function setConversationHeader(conversation) {
    activeConversation = conversation;

    if (view === "history") {
        titleElement.textContent = conversation ? conversation.title : "Select a conversation";
        scopeElement.textContent = conversation && conversation.subject_name
            ? conversation.subject_name.toUpperCase()
            : "SAVED CONVERSATION";
        subtitleElement.textContent = conversation
            ? `Last updated ${formatDate(conversation.updated_at)}.`
            : "Choose a chat from the list to read it.";
        continueLink.hidden = !conversation;
        if (conversation) {
            continueLink.href = `assistant.html?conversation_id=${encodeURIComponent(conversation.id)}`;
        }
        return;
    }

    titleElement.textContent = conversation ? conversation.title : "New chat";
    const subjectName = conversation
        ? conversation.subject_name
        : subjectSelect.selectedOptions[0]?.textContent;
    const hasSubject = conversation ? Boolean(conversation.subject_id) : Boolean(subjectSelect.value);
    scopeElement.textContent = subjectName && hasSubject
        ? subjectName.toUpperCase()
        : "GENERAL ACADEMIC";
    if (conversation) {
        subjectSelect.value = conversation.subject_id ? String(conversation.subject_id) : "";
        subjectSelect.disabled = true;
    } else {
        subjectSelect.disabled = Boolean(requestedSubjectId);
    }
    subtitleElement.textContent = conversation
        ? "Continue your saved conversation."
        : "Responses use your saved chat history.";
}

async function openConversation(conversation) {
    clearChat();
    setConversationHeader(conversation);
    renderConversations();
    if (view === "assistant") setUrlParam("conversation_id", conversation.id);
    try {
        const [messageResponse] = await Promise.all([
            apiRequest(`/api/ai/conversations/${conversation.id}/messages`),
            loadArtifacts(conversation.id),
            loadDocuments(conversation.subject_id),
        ]);
        if (!messageResponse.ok) {
            throw new Error(await responseError(messageResponse, "Could not open this conversation."));
        }
        const messages = await messageResponse.json();
        messages.forEach((message) => messagesContainer.append(createMessage(message)));
        if (messages.length === 0) {
            showWelcome(view === "history"
                ? "This conversation has no messages yet."
                : "Send a message to begin. Your conversation will be saved here.");
        }
        messagesContainer.scrollTop = messagesContainer.scrollHeight;
    } catch (error) {
        errorElement.textContent = error.message;
    }
}

function showNoConversation() {
    clearChat();
    setConversationHeader(null);
    renderConversations();
    showWelcome(conversations.length
        ? "Choose a conversation from the list to read it."
        : "Your saved conversations will appear here once you chat with the AI Study Assistant.");
}

async function startNewConversation(subjectId = requestedSubjectId) {
    clearChat();
    activeConversation = null;
    setUrlParam("conversation_id", null);
    if (!requestedSubjectId) {
        subjectSelect.value = subjectId ? String(subjectId) : "";
    }
    setConversationHeader(null);
    try {
        await loadDocuments(subjectId);
        showAssistantWelcome(subjectId);
    } catch (error) {
        errorElement.textContent = error.message;
    }
    chatInput.focus();
}

async function ensureConversation() {
    if (activeConversation) return activeConversation;
    const selectedSubject = requestedSubjectId
        ? String(requestedSubjectId)
        : subjectSelect.value;
    const response = await apiRequest("/api/ai/conversations", {
        method: "POST",
        body: JSON.stringify({
            subject_id: selectedSubject ? Number(selectedSubject) : null,
        }),
    });
    if (!response.ok) throw new Error(await responseError(response, "Could not start a conversation."));
    activeConversation = await response.json();
    setConversationHeader(activeConversation);
    setUrlParam("conversation_id", activeConversation.id);
    return activeConversation;
}

async function sendMessage(event) {
    event.preventDefault();
    const content = chatInput.value.trim();
    if (!content || loading) return;
    loading = true;
    sendButton.disabled = true;
    errorElement.textContent = "";
    messagesContainer.querySelector(".chat-welcome")?.remove();
    const userMessage = createMessageRow("user", content);
    messagesContainer.append(userMessage);
    const pending = createMessageRow("assistant", "Thinking…", { pending: true });
    messagesContainer.append(pending);
    messagesContainer.scrollTop = messagesContainer.scrollHeight;
    chatInput.value = "";
    resizeInput();

    let messageSaved = false;
    try {
        const conversation = await ensureConversation();
        const payload = {
            content,
            action: actionSelect.value,
            document_id: documentSelect.value ? Number(documentSelect.value) : null,
        };
        const response = await apiRequest(`/api/ai/conversations/${conversation.id}/messages`, {
            method: "POST",
            body: JSON.stringify(payload),
        });
        if (!response.ok) throw new Error(await responseError(response, "The AI assistant could not respond."));
        const result = await response.json();
        pending.replaceWith(createMessage(result.assistant_message));
        messageSaved = true;
        try {
            await loadConversations();
            const persisted = conversations.find((item) => item.id === conversation.id);
            if (persisted) setConversationHeader(persisted);
        } catch (error) {
            errorElement.textContent = error.message;
        }
        if (result.artifact) {
            try {
                await loadArtifacts(conversation.id);
            } catch (error) {
                errorElement.textContent = error.message;
            }
        }
    } catch (error) {
        if (!messageSaved) {
            pending.remove();
            userMessage.remove();
            chatInput.value = content;
            resizeInput();
            if (!messagesContainer.children.length) {
                const subjectId = requestedSubjectId || Number(subjectSelect.value) || null;
                showAssistantWelcome(subjectId);
            }
        }
        errorElement.textContent = error.message;
    } finally {
        loading = false;
        sendButton.disabled = false;
        chatInput.focus();
        messagesContainer.scrollTop = messagesContainer.scrollHeight;
    }
}

async function renameConversation(conversation) {
    const title = window.prompt("Rename conversation", conversation.title);
    if (title === null || !title.trim()) return;
    try {
        const response = await apiRequest(`/api/ai/conversations/${conversation.id}`, {
            method: "PATCH",
            body: JSON.stringify({ title: title.trim() }),
        });
        if (!response.ok) throw new Error(await responseError(response, "Could not rename this conversation."));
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
        if (!response.ok) throw new Error(await responseError(response, "Could not delete this conversation."));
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

async function loadSubjects() {
    const response = await apiRequest("/api/subjects?include_completed=true");
    if (!response.ok) throw new Error(await responseError(response, "Could not load your subjects."));
    const subjects = await response.json();
    subjects.forEach((subject) => {
        const option = document.createElement("option");
        option.value = String(subject.id);
        option.textContent = subject.name;
        subjectSelect.append(option);
    });
    if (requestedSubjectId) {
        subjectSelect.value = String(requestedSubjectId);
        subjectSelect.disabled = true;
    }
    subjectSelect.addEventListener("change", () => startNewConversation(
        subjectSelect.value ? Number(subjectSelect.value) : null,
    ));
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

if (view === "assistant") {
    newConversationButton.addEventListener("click", () => startNewConversation());
    chatForm.addEventListener("submit", sendMessage);
    chatInput.addEventListener("input", resizeInput);
    chatInput.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            chatForm.requestSubmit();
        }
    });
}

// Links from the dashboard can pre-fill a question (it is never sent automatically).
function applyRequestedPrompt() {
    const prompt = params.get("prompt");
    const action = params.get("action");
    if (action && [...actionSelect.options].some((option) => option.value === action)) {
        actionSelect.value = action;
    }
    if (prompt) {
        chatInput.value = prompt.slice(0, 4000);
        resizeInput();
        chatInput.focus();
        chatInput.setSelectionRange(chatInput.value.length, chatInput.value.length);
    }
    setUrlParam("prompt", null);
    setUrlParam("action", null);
}

async function initialize() {
    if (!token) {
        goToLogin();
        return;
    }
    try {
        const profileResponse = await apiRequest("/api/auth/me");
        if (!profileResponse.ok) throw new Error(await responseError(profileResponse, "Could not load your profile."));
        const user = await profileResponse.json();
        document.querySelector("#user-initial").textContent = user.full_name.trim().charAt(0).toUpperCase();
        document.querySelector("#menu-user-name").textContent = user.full_name;
        userFirstName = user.full_name.trim().split(/\s+/)[0] || "";

        if (view === "assistant") await loadSubjects();
        await loadConversations();

        const requested = requestedConversationId
            ? conversations.find((item) => item.id === requestedConversationId)
            : null;
        if (view === "history") {
            const initial = requested || conversations[0];
            if (initial) {
                await openConversation(initial);
            } else {
                showNoConversation();
            }
        } else if (requested) {
            await openConversation(requested);
        } else {
            await startNewConversation(requestedSubjectId);
            applyRequestedPrompt();
        }
    } catch (error) {
        errorElement.textContent = error.message;
        if (groupsContainer) groupsContainer.textContent = "Chat history could not be loaded.";
        if (view === "history") messagesContainer.replaceChildren();
    }
}

initialize();
