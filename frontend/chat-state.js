"use strict";

// Page mode, URL parameters, page elements, and the state the other chat
// scripts share. Used by assistant.html and chat-history.html; load order:
// chat-state.js, chat-messages.js, chat-sidebar.js, chat-composer.js,
// chat-history.js.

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

function formatDate(value) {
    return new Intl.DateTimeFormat(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
    }).format(new Date(value));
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
