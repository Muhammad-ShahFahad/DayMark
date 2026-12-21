"use strict";

// Opening a conversation and starting the page. Loaded last: the other chat
// scripts must already be defined.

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
            throw new Error(await errorMessage(messageResponse, "Could not open this conversation."));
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

async function initialize() {
    if (!signedIn) {
        goToLogin();
        return;
    }
    try {
        const profileResponse = await apiRequest("/api/auth/me");
        if (!profileResponse.ok) throw new Error(await errorMessage(profileResponse, "Could not load your profile."));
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
