"use strict";

const API_URL = window.APP_CONFIG.API_BASE_URL;
const token = sessionStorage.getItem("access_token");
const pageMessage = document.querySelector("#page-message");
const deleteAccountDialog = document.querySelector("#delete-account-dialog");
const deleteAccountButton = document.querySelector("#delete-account-button");
const confirmAccountDeleteButton = document.querySelector("#confirm-account-delete");
const cancelAccountDeleteButton = document.querySelector("#cancel-account-delete");
const accountDeleteCountdown = document.querySelector("#account-delete-countdown");

let accountDeleteTimer = null;
let finishAccountDeletePrompt = null;

function goToLogin() {
    sessionStorage.removeItem("access_token");
    window.location.replace("login.html");
}

async function apiRequest(path, options = {}) {
    const response = await fetch(`${API_URL}${path}`, {
        ...options,
        headers: {
            Authorization: `Bearer ${token}`,
            ...options.headers,
        },
    });

    if (response.status === 401) {
        goToLogin();
        throw new Error("Your login expired. Please log in again.");
    }

    return response;
}

async function getErrorMessage(response, fallback) {
    const result = await response.json().catch(() => ({}));
    return result.detail || fallback;
}

async function loadAccount() {
    if (!token) {
        goToLogin();
        return;
    }

    try {
        const response = await apiRequest("/api/auth/me");
        if (!response.ok) {
            throw new Error("Could not load your account details.");
        }

        const user = await response.json();
        document.querySelector("#account-name").textContent = user.full_name;
        document.querySelector("#account-email").textContent = user.email;
        document.querySelector("#user-initial").textContent =
            user.full_name.trim().charAt(0).toUpperCase();
        document.querySelector("#menu-user-name").textContent = user.full_name;
        pageMessage.textContent = "";
    } catch (error) {
        pageMessage.textContent = error.message || "Could not load your account details.";
    }
}

function finishAccountDeleteConfirmation(confirmed) {
    if (accountDeleteTimer !== null) {
        window.clearInterval(accountDeleteTimer);
        accountDeleteTimer = null;
    }

    if (deleteAccountDialog.open) {
        deleteAccountDialog.close();
    }

    const finish = finishAccountDeletePrompt;
    finishAccountDeletePrompt = null;
    if (finish) finish(confirmed);
}

function askToDeleteAccount() {
    return new Promise((resolve) => {
        finishAccountDeletePrompt = resolve;
        let secondsLeft = 10;
        accountDeleteCountdown.textContent = secondsLeft;
        deleteAccountDialog.showModal();

        accountDeleteTimer = window.setInterval(() => {
            secondsLeft -= 1;
            accountDeleteCountdown.textContent = secondsLeft;
            if (secondsLeft <= 0) {
                finishAccountDeleteConfirmation(false);
            }
        }, 1000);
    });
}

confirmAccountDeleteButton.addEventListener("click", () => {
    finishAccountDeleteConfirmation(true);
});

cancelAccountDeleteButton.addEventListener("click", () => {
    finishAccountDeleteConfirmation(false);
});

deleteAccountDialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    finishAccountDeleteConfirmation(false);
});

deleteAccountDialog.addEventListener("click", (event) => {
    if (event.target === deleteAccountDialog) {
        finishAccountDeleteConfirmation(false);
    }
});

deleteAccountButton.addEventListener("click", async () => {
    if (!await askToDeleteAccount()) {
        pageMessage.textContent = "Account deletion cancelled. No changes were made.";
        return;
    }

    deleteAccountButton.disabled = true;
    pageMessage.textContent = "Deleting your account…";

    try {
        const response = await apiRequest("/api/auth/me", { method: "DELETE" });
        if (!response.ok) {
            throw new Error(
                await getErrorMessage(response, "Could not delete your account."),
            );
        }

        sessionStorage.removeItem("access_token");
        window.location.replace("index.html");
    } catch (error) {
        deleteAccountButton.disabled = false;
        pageMessage.textContent = error.message || "Could not delete your account.";
    }
});

loadAccount();
