"use strict";

// The login cookie is HttpOnly; this flag only records that a login happened.
const signedIn = localStorage.getItem("signed_in") === "1";

if (!signedIn) {
    window.location.replace("login.html");
} else {
    window.setTimeout(() => {
        window.location.replace("app.html");
    }, 3200);
}