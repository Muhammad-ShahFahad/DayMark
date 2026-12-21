"use strict";

const API_URL = window.APP_CONFIG.API_BASE_URL;
const loginForm = document.querySelector("#login-form");
const messageBox = document.querySelector("#form-message");
const passwordInput = document.querySelector("#password");
const showPasswordButton = document.querySelector(".show-password");

function showMessage(message, type = "info") {
    messageBox.textContent = message;
    messageBox.className = `form-message visible ${type}`;
}

showPasswordButton.addEventListener("click", () => {
    const shouldShow = passwordInput.type === "password";

    passwordInput.type = shouldShow ? "text" : "password";
    showPasswordButton.textContent = shouldShow ? "Hide" : "Show";
    showPasswordButton.setAttribute(
        "aria-label",
        `${shouldShow ? "Hide" : "Show"} password`,
    );
});

loginForm.addEventListener("submit", async (event) => {
    event.preventDefault();

    const email = loginForm.elements.email.value.trim();
    const password = passwordInput.value;
    const submitButton = loginForm.querySelector(".submit-button");

    submitButton.disabled = true;
    submitButton.textContent = "Logging in…";

    try {
        // The API sets the login cookie and answers with the profile.
        const response = await fetch(`${API_URL}/api/auth/login`, {
            method: "POST",
            credentials: "include",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email, password }),
        });

        const result = await response.json();

        if (!response.ok) {
            showMessage(result.detail || "Could not log in.", "error");
            return;
        }

        localStorage.setItem("signed_in", "1");
        sessionStorage.setItem("welcome_name", result.full_name);

        window.location.href = "welcome.html";
    } catch (error) {
        showMessage(
            "Could not reach the API. Make sure the backend is running, then try again.",
            "error",
        );
    } finally {
        submitButton.disabled = false;
        submitButton.innerHTML = 'Log in <span aria-hidden="true">↗</span>';
    }
});