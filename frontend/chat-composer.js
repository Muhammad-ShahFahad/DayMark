"use strict";

// The assistant page's composer: subject and document pickers, starter
// suggestions, and sending a message. chat-history.html loads it too, because
// opening a conversation refreshes the document picker (absent there, so a no-op).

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

function resizeInput() {
    if (!chatInput) return;
    chatInput.style.height = "auto";
    chatInput.style.height = `${Math.min(chatInput.scrollHeight, 200)}px`;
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
    if (!response.ok) throw new Error(await errorMessage(response, "Could not load subject documents."));
    const documents = await response.json();
    documents.filter((item) => item.processing_status === "ready").forEach((item) => {
        const option = document.createElement("option");
        option.value = String(item.id);
        option.textContent = item.title;
        documentSelect.append(option);
    });
}

async function loadSubjects() {
    const response = await apiRequest("/api/subjects?include_completed=true");
    if (!response.ok) throw new Error(await errorMessage(response, "Could not load your subjects."));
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
    if (!response.ok) throw new Error(await errorMessage(response, "Could not start a conversation."));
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
        if (!response.ok) throw new Error(await errorMessage(response, "The AI assistant could not respond."));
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
