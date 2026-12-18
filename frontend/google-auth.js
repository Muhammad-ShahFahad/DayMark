"use strict";

const googleAuth = document.querySelector("#google-auth");
const googleButton = document.querySelector("#google-signin-button");
const googleMessageBox = document.querySelector("#form-message");
const GOOGLE_API_URL = window.APP_CONFIG.API_BASE_URL;

function showGoogleMessage(message, type = "error") {
    googleMessageBox.textContent = message;
    googleMessageBox.className = `form-message visible ${type}`;
}

const GOOGLE_LIBRARY_TIMEOUT_MS = 15000;

// The page starts downloading Google's library itself (see the <script> in
// the page head); this waits for it, or adds the tag if a page lacks it.
function waitForGoogleLibrary() {
    if (window.google?.accounts?.id) {
        return Promise.resolve();
    }

    return new Promise((resolve, reject) => {
        let script = document.querySelector("#google-identity-script");
        if (!script) {
            script = document.createElement("script");
            script.id = "google-identity-script";
            script.src = "https://accounts.google.com/gsi/client";
            script.async = true;
            document.head.append(script);
        }

        const timer = window.setTimeout(
            () => reject(new Error("Google sign-in took too long to load.")),
            GOOGLE_LIBRARY_TIMEOUT_MS,
        );
        script.addEventListener("load", () => {
            window.clearTimeout(timer);
            resolve();
        });
        script.addEventListener("error", () => {
            window.clearTimeout(timer);
            reject(new Error("Google sign-in could not be loaded."));
        });
    });
}

// The client ID is public and normally set in config.js, so the button does
// not wait for the API (which can take a while to wake up). The API is only
// asked when config.js does not provide it.
async function getGoogleClientId() {
    if (window.APP_CONFIG.GOOGLE_CLIENT_ID) {
        return window.APP_CONFIG.GOOGLE_CLIENT_ID;
    }

    const configResponse = await fetch(`${GOOGLE_API_URL}/api/auth/google/config`);
    if (!configResponse.ok) {
        throw new Error("Could not load Google sign-in configuration.");
    }
    const config = await configResponse.json();
    return config.client_id;
}

function finishGoogleButtonLoading() {
    googleButton.classList.remove("is-loading");
    googleButton.removeAttribute("aria-busy");
}

async function handleGoogleCredential(googleResponse) {
    if (!googleResponse.credential) {
        showGoogleMessage("Google did not return a sign-in credential. Please try again.");
        return;
    }

    googleAuth.setAttribute("aria-busy", "true");

    try {
        const response = await fetch(`${GOOGLE_API_URL}/api/auth/google`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ credential: googleResponse.credential }),
        });
        const result = await response.json();

        if (!response.ok) {
            showGoogleMessage(result.detail || "Could not continue with Google.");
            return;
        }

        sessionStorage.setItem("access_token", result.access_token);

        const profileResponse = await fetch(`${GOOGLE_API_URL}/api/auth/me`, {
            headers: { Authorization: `Bearer ${result.access_token}` },
        });

        if (!profileResponse.ok) {
            sessionStorage.removeItem("access_token");
            showGoogleMessage("Google authentication succeeded, but we couldn’t load your profile. Try again.");
            return;
        }

        const profile = await profileResponse.json();
        sessionStorage.setItem("welcome_name", profile.full_name);
        window.location.href = "welcome.html";
    } catch (error) {
        showGoogleMessage("Could not complete Google sign-in. Check your connection and try again.");
    } finally {
        googleAuth.removeAttribute("aria-busy");
    }
}

async function initializeGoogleSignIn() {
    try {
        // Fetch the client ID and the Google library at the same time.
        const [clientId] = await Promise.all([
            getGoogleClientId(),
            waitForGoogleLibrary(),
        ]);
        if (!clientId) {
            googleAuth.hidden = true;
            return;
        }

        window.google.accounts.id.initialize({
            client_id: clientId,
            callback: handleGoogleCredential,
        });

        finishGoogleButtonLoading();
        window.google.accounts.id.renderButton(googleButton, {
            theme: "outline",
            size: "large",
            text: "continue_with",
            shape: "rectangular",
            logo_alignment: "center",
            width: Math.min(400, googleButton.clientWidth),
        });
    } catch (error) {
        finishGoogleButtonLoading();
        googleButton.textContent = "Google sign-in is currently unavailable.";
        googleButton.classList.add("google-auth-unavailable");
    }
}

initializeGoogleSignIn();
