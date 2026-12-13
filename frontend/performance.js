"use strict";

const API_URL = window.APP_CONFIG.API_BASE_URL;
const token = sessionStorage.getItem("access_token");

const pageMessage = document.querySelector("#page-message");
const chart = document.querySelector("#performance-chart");
const chartScroll = document.querySelector("#chart-scroll");
const graphEmpty = document.querySelector("#graph-empty");
const subjectResults = document.querySelector("#subject-results");
const chatOpenButton = document.querySelector("#ai-chat-open");
const chatCloseButton = document.querySelector("#ai-chat-close");
const chatPanel = document.querySelector("#ai-chat-panel");
const chatForm = document.querySelector("#ai-chat-form");
const chatInput = document.querySelector("#ai-chat-input");
const chatMessages = document.querySelector("#ai-chat-messages");
const chatSendButton = document.querySelector("#ai-chat-send");
const chatStatus = document.querySelector("#ai-chat-status");

let subjectsForChart = [];
const conversation = [];

function goToLogin() {
    sessionStorage.removeItem("access_token");
    window.location.replace("login.html");
}

async function apiRequest(path) {
    const response = await fetch(`${API_URL}${path}`, {
        headers: {
            Authorization: `Bearer ${token}`,
        },
    });

    if (response.status === 401) {
        goToLogin();
        throw new Error("Your login expired. Please log in again.");
    }

    return response;
}

async function loadProfile() {
    const response = await apiRequest("/api/auth/me");
    if (!response.ok) throw new Error("Could not load your profile.");

    const user = await response.json();
    document.querySelector("#user-initial").textContent =
        user.full_name.trim().charAt(0).toUpperCase();
    document.querySelector("#menu-user-name").textContent = user.full_name;
}

function formatPercent(value) {
    return `${Number(value).toFixed(1)}%`;
}

function createSubjectResult(subject) {
    const card = document.createElement("article");
    card.className = "subject-result";

    const header = document.createElement("div");
    header.className = "subject-result-header";

    const name = document.createElement("h3");
    name.textContent = subject.subject_name;

    const average = document.createElement("span");
    average.className = "subject-average";
    average.textContent =
        subject.average_percentage === null
            ? "No grades yet"
            : formatPercent(subject.average_percentage);

    header.append(name, average);

    const meta = document.createElement("p");
    meta.className = "subject-result-meta";
    meta.textContent =
        `${subject.graded_assessments} of ${subject.total_assessments} assessments graded · ` +
        `${subject.earned_marks} of ${subject.total_possible_marks} total marks earned`;

    const track = document.createElement("div");
    track.className = "progress-track";
    track.setAttribute(
        "aria-label",
        `Course assessment completion: ${formatPercent(subject.completion_percentage)}`,
    );

    const fill = document.createElement("div");
    fill.className = "progress-fill";
    fill.style.width = `${Math.max(0, Math.min(subject.completion_percentage, 100))}%`;
    track.append(fill);

    const typeAverages = document.createElement("div");
    typeAverages.className = "type-averages";

    for (const [type, value] of Object.entries(subject.averages_by_type)) {
        const badge = document.createElement("span");
        badge.className = "type-average";
        badge.textContent = `${type}: ${formatPercent(value)}`;
        typeAverages.append(badge);
    }

    card.append(header, meta, track, typeAverages);
    return card;
}

function drawChart(subjects) {
    const width = Math.max(chartScroll.clientWidth, subjects.length * 125, 360);
    const height = 300;
    const pixelRatio = window.devicePixelRatio || 1;

    chart.style.width = `${width}px`;
    chart.style.height = `${height}px`;
    chart.width = width * pixelRatio;
    chart.height = height * pixelRatio;

    const context = chart.getContext("2d");
    context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
    context.clearRect(0, 0, width, height);

    const left = 42;
    const right = width - 18;
    const top = 22;
    const bottom = 238;
    const plotHeight = bottom - top;
    const plotWidth = right - left;

    context.font = '10px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
    context.textAlign = "right";
    context.textBaseline = "middle";

    for (let percentage = 0; percentage <= 100; percentage += 25) {
        const y = bottom - (percentage / 100) * plotHeight;

        context.beginPath();
        context.strokeStyle = "#eeeeF2";
        context.lineWidth = 1;
        context.moveTo(left, y);
        context.lineTo(right, y);
        context.stroke();

        context.fillStyle = "#92949d";
        context.fillText(`${percentage}%`, left - 9, y);
    }

    if (subjects.length === 0) return;

    const slotWidth = plotWidth / subjects.length;
    const barWidth = Math.min(48, slotWidth * 0.48);

    subjects.forEach((subject, index) => {
        const centerX = left + slotWidth * index + slotWidth / 2;
        const value = subject.average_percentage;
        const barHeight = value === null ? 2 : (value / 100) * plotHeight;
        const barY = bottom - barHeight;

        context.fillStyle = value === null ? "#e3e3e8" : "#7772d8";
        context.fillRect(centerX - barWidth / 2, barY, barWidth, barHeight);

        context.textAlign = "center";
        context.fillStyle = "#555761";
        context.font = '10px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';

        const label =
            subject.subject_name.length > 15
                ? `${subject.subject_name.slice(0, 14)}…`
                : subject.subject_name;

        context.fillText(label, centerX, bottom + 22);

        if (value !== null) {
            context.fillStyle = "#625dc7";
            context.font = '600 10px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
            context.fillText(formatPercent(value), centerX, Math.max(top - 7, barY - 12));
        }
    });
}

function renderPerformance(summary) {
    document.querySelector("#graded-count").textContent =
        summary.graded_assessment_count;

    document.querySelector("#course-count").textContent =
        summary.subjects.length;

    document.querySelector("#overall-average").textContent =
        summary.overall_average_percentage === null
            ? "—"
            : formatPercent(summary.overall_average_percentage);

    subjectsForChart = summary.subjects;
    subjectResults.replaceChildren();

    if (summary.subjects.length === 0) {
        graphEmpty.hidden = false;
        chartScroll.hidden = true;
        pageMessage.textContent = "Create a course to start tracking performance.";
        return;
    }

    const hasGrades = summary.graded_assessment_count > 0;
    graphEmpty.hidden = hasGrades;
    chartScroll.hidden = !hasGrades;

    if (!hasGrades) {
        graphEmpty.textContent =
            "Your courses are ready. Enter earned marks to see your graph.";
    } else {
        drawChart(summary.subjects);
    }

    summary.subjects.forEach((subject) => {
        subjectResults.append(createSubjectResult(subject));
    });

    pageMessage.textContent = "";
}

window.addEventListener("resize", () => {
    if (subjectsForChart.length > 0) {
        drawChart(subjectsForChart);
    }
});

function setChatOpen(isOpen) {
    chatPanel.hidden = !isOpen;
    chatOpenButton.setAttribute("aria-expanded", String(isOpen));
    if (isOpen) chatInput.focus();
}

function appendChatMessage(role, content, className = "") {
    const message = document.createElement("p");
    message.className = `ai-chat-message ${role}${className ? ` ${className}` : ""}`;
    message.textContent = content;
    chatMessages.append(message);
    chatMessages.scrollTop = chatMessages.scrollHeight;
    return message;
}

async function sendChatMessage(event) {
    event.preventDefault();
    const content = chatInput.value.trim();
    if (!content || chatSendButton.disabled) return;

    chatInput.value = "";
    const userMessage = appendChatMessage("user", content);
    if (conversation.length >= 20) {
        conversation.splice(0, 2);
    }
    conversation.push({ role: "user", content });

    const pendingMessage = appendChatMessage("assistant", "Thinking…", "pending");
    chatSendButton.disabled = true;
    chatInput.disabled = true;
    chatStatus.textContent = "The assistant is responding…";

    try {
        const response = await fetch(`${API_URL}/api/ai/chat`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                Authorization: `Bearer ${token}`,
            },
            body: JSON.stringify({ messages: conversation }),
        });

        if (response.status === 401) {
            goToLogin();
            throw new Error("Your login expired. Please log in again.");
        }

        const result = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(result.detail || "The AI assistant could not respond.");
        }

        pendingMessage.classList.remove("pending");
        pendingMessage.textContent = result.reply;
        conversation.push({ role: "assistant", content: result.reply });
        chatStatus.textContent =
            "Your courses, marks, and messages are sent to Groq to personalize replies. AI may be inaccurate.";
    } catch (error) {
        userMessage.remove();
        pendingMessage.remove();
        conversation.pop();
        chatInput.value = content;
        chatStatus.textContent = error.message || "The AI assistant could not respond.";
    } finally {
        chatSendButton.disabled = false;
        chatInput.disabled = false;
        chatInput.focus();
    }
}

chatOpenButton.addEventListener("click", () => setChatOpen(true));
chatCloseButton.addEventListener("click", () => {
    setChatOpen(false);
    chatOpenButton.focus();
});
chatForm.addEventListener("submit", sendChatMessage);

document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !chatPanel.hidden) {
        setChatOpen(false);
        chatOpenButton.focus();
    }
});

async function loadPerformancePage() {
    if (!token) {
        goToLogin();
        return;
    }

    try {
        await loadProfile();

        const response = await apiRequest("/api/performance/summary");

        if (!response.ok) {
            const result = await response.json().catch(() => ({}));
            throw new Error(result.detail || "Could not load performance data.");
        }

        renderPerformance(await response.json());
    } catch (error) {
        pageMessage.textContent = error.message;
    }
}

loadPerformancePage();