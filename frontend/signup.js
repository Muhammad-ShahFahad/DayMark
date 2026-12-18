"use strict";

const signupForm = document.querySelector("#signup-form");
const verificationForm = document.querySelector("#email-verification-form");
const messageBox = document.querySelector("#form-message");
const passwordInput = document.querySelector("#password");
const confirmPasswordInput = document.querySelector("#confirm-password");
const verificationCodeInput = document.querySelector("#verification-code");
const resendCodeButton = document.querySelector("#resend-code-button");
const authTitle = document.querySelector("#auth-title");
const authDescription = document.querySelector("#auth-description");
const API_URL = window.APP_CONFIG.API_BASE_URL;
let verificationEmail = "";
// Kept in memory only (never stored) because the server checks it at
// verification, after the sign-up form has been reset.
let verificationPassword = "";

function showMessage(message, type = "info") {
    messageBox.textContent = message;
    messageBox.className = `form-message visible ${type}`;
}

function clearMessage() {
    messageBox.textContent = "";
    messageBox.className = "form-message";
}

function showVerificationForm(email) {
    verificationEmail = email;
    signupForm.hidden = true;
    verificationForm.hidden = false;
    authTitle.textContent = "Verify your Gmail";
    authDescription.textContent = `Enter the six-digit code sent to ${email}.`;
    verificationCodeInput.value = "";
    verificationCodeInput.focus();
}

function getErrorMessage(result, fallback) {
    return Array.isArray(result.detail)
        ? result.detail.map((item) => item.msg).join(", ")
        : result.detail || fallback;
}

document.querySelectorAll(".show-password").forEach((button) => {
    button.addEventListener("click", () => {
        const input = document.getElementById(button.dataset.target);
        const shouldShow = input.type === "password";

        input.type = shouldShow ? "text" : "password";
        button.textContent = shouldShow ? "Hide" : "Show";
        button.setAttribute(
            "aria-label",
            `${shouldShow ? "Hide" : "Show"} ${input.id === "password" ? "password" : "confirm password"}`,
        );
    });
});

signupForm.addEventListener("input", clearMessage);
verificationForm.addEventListener("input", clearMessage);

verificationCodeInput.addEventListener("input", () => {
    verificationCodeInput.value = verificationCodeInput.value
        .replace(/\D/g, "")
        .slice(0, 6);
});

signupForm.addEventListener("submit", async (event) => {
    event.preventDefault();

    const fullName = signupForm.elements.fullName.value.trim();
    const email = signupForm.elements.email.value.trim();
    const password = passwordInput.value;
    const confirmPassword = confirmPasswordInput.value;

    if (!email.toLowerCase().endsWith("@gmail.com")) {
        showMessage("Please use a Gmail address ending in @gmail.com.", "error");
        signupForm.elements.email.focus();
        return;
    }

    if (password.length < 8) {
        showMessage("Use a password with at least 8 characters.", "error");
        passwordInput.focus();
        return;
    }

    if (password !== confirmPassword) {
        showMessage("The passwords don’t match. Please check them.", "error");
        confirmPasswordInput.focus();
        return;
    }

    const submitButton = signupForm.querySelector(".submit-button");
    submitButton.disabled = true;
    submitButton.textContent = "Creating your account…";

    try {
        const response = await fetch(`${API_URL}/api/auth/register`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
            },
            body: JSON.stringify({
                full_name: fullName,
                email,
                password,
            }),
        });

        const result = await response.json();

        if (!response.ok) {
            showMessage(
                getErrorMessage(result, "Could not create your account."),
                "error",
            );
            return;
        }

        verificationPassword = password;
        showVerificationForm(email.toLowerCase());
        showMessage(result.detail, "info");
        signupForm.reset();
    } catch (error) {
        showMessage(
            "Could not reach the API. Make sure the backend is running, then try again.",
            "error",
        );
    } finally {
        submitButton.disabled = false;
        submitButton.innerHTML = 'Create my account <span aria-hidden="true">↗</span>';
    }
});

verificationForm.addEventListener("submit", async (event) => {
    event.preventDefault();

    const submitButton = verificationForm.querySelector(".submit-button");
    submitButton.disabled = true;
    submitButton.textContent = "Verifying…";

    try {
        const response = await fetch(`${API_URL}/api/auth/verify-email`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                email: verificationEmail,
                code: verificationCodeInput.value,
                password: verificationPassword,
            }),
        });
        const result = await response.json();

        if (!response.ok) {
            showMessage(
                getErrorMessage(result, "Could not verify your email."),
                "error",
            );
            if (response.status === 409) {
                // A newer registration replaced this one: start sign-up over.
                verificationPassword = "";
                verificationForm.hidden = true;
                signupForm.hidden = false;
                authTitle.textContent = "Create your account";
                authDescription.textContent = "Deadlines and progress, in one place.";
            }
            return;
        }

        verificationPassword = "";
        verificationForm.hidden = true;
        authTitle.textContent = "Email verified";
        authDescription.textContent = "You can now log in to your account.";
        showMessage(result.detail, "info");
    } catch (error) {
        showMessage(
            "Could not reach the API. Make sure the backend is running, then try again.",
            "error",
        );
    } finally {
        submitButton.disabled = false;
        submitButton.innerHTML = 'Verify email <span aria-hidden="true">↗</span>';
    }
});

resendCodeButton.addEventListener("click", async () => {
    resendCodeButton.disabled = true;
    resendCodeButton.textContent = "Sending…";

    try {
        const response = await fetch(`${API_URL}/api/auth/resend-verification`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email: verificationEmail }),
        });
        const result = await response.json();

        if (!response.ok) {
            showMessage(
                getErrorMessage(result, "Could not resend the verification code."),
                "error",
            );
            return;
        }

        showMessage(result.detail, "info");
    } catch (error) {
        showMessage(
            "Could not reach the API. Make sure the backend is running, then try again.",
            "error",
        );
    } finally {
        resendCodeButton.disabled = false;
        resendCodeButton.textContent = "Resend code";
    }
});
