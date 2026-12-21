"use strict";

// Drawing chat messages (with a small, safe markdown renderer) and the
// generated-file download buttons.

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

async function loadArtifacts(conversationId) {
    const response = await apiRequest(`/api/ai/conversations/${conversationId}/artifacts`);
    if (!response.ok) throw new Error(await errorMessage(response, "Could not load generated files."));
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
        if (!response.ok) throw new Error(await errorMessage(response, "Could not download this file."));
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
