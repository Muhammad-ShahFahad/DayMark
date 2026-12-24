"use strict";

// The one date field, used instead of the browser's <input type="date">: that
// one accepts years such as 0002 and reports them while the student is still
// typing. Here a date can only be picked, from last year to five years ahead.

const DATE_YEARS_BACK = 1;
const DATE_YEARS_AHEAD = 5;

function dateToKey(date) {
    return [
        String(date.getFullYear()).padStart(4, "0"),
        String(date.getMonth() + 1).padStart(2, "0"),
        String(date.getDate()).padStart(2, "0"),
    ].join("-");
}

function keyToDate(key) {
    const [year, month, day] = key.split("-").map(Number);
    const date = new Date(year, month - 1, day);
    date.setFullYear(year); // new Date(2, …) would mean 1902.
    return date;
}

function dateText(key, options = { month: "short", day: "numeric", year: "numeric" }) {
    return new Intl.DateTimeFormat(undefined, options).format(keyToDate(key));
}

/* Returns { element, value, disabled }. Dates are "YYYY-MM-DD", or "" for none.
   onChange runs only when the student picks a different date or clears it. */
function uiDatePicker({
    id = "",
    label,
    value = "",
    placeholder = "Pick a date",
    clearable = false,
    onChange = null,
}) {
    let selected = value || "";
    let focusKey = "";

    const element = document.createElement("div");
    element.className = "date-picker";

    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "date-trigger";
    if (id) trigger.id = id;
    trigger.setAttribute("aria-haspopup", "dialog");
    const triggerText = document.createElement("span");
    trigger.append(uiIcon("calendar"), triggerText);

    // A popover sits above everything, so cards and dialogs cannot clip it,
    // and the browser closes it on Escape or a click elsewhere.
    const panel = document.createElement("div");
    panel.className = "date-panel";
    panel.popover = "auto";
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", `Choose date: ${label}`);
    trigger.popoverTargetElement = panel;

    const header = document.createElement("div");
    header.className = "date-header";
    const monthSelect = document.createElement("select");
    monthSelect.setAttribute("aria-label", "Month");
    for (let month = 0; month < 12; month += 1) {
        const name = new Intl.DateTimeFormat(undefined, { month: "long" }).format(new Date(2026, month, 1));
        monthSelect.append(new Option(name, String(month)));
    }
    const yearSelect = document.createElement("select");
    yearSelect.setAttribute("aria-label", "Year");
    const previous = panelButton("date-nav", "Previous month", () => moveMonth(-1));
    previous.append(uiIcon("left"));
    const next = panelButton("date-nav", "Next month", () => moveMonth(1));
    next.append(uiIcon("right"));
    header.append(previous, monthSelect, yearSelect, next);

    const weekdays = document.createElement("div");
    weekdays.className = "date-weekdays";
    weekdays.setAttribute("aria-hidden", "true");
    ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].forEach((day) => {
        const cell = document.createElement("span");
        cell.textContent = day;
        weekdays.append(cell);
    });

    const grid = document.createElement("div");
    grid.className = "date-grid";

    const footer = document.createElement("div");
    footer.className = "date-footer";
    const todayButton = panelButton("date-action", "", () => pick(dateToKey(new Date())));
    todayButton.textContent = "Today";
    footer.append(todayButton);
    const clearButton = panelButton("date-action", "", () => pick(""));
    clearButton.textContent = "Clear date";
    if (clearable) footer.append(clearButton);

    panel.append(header, weekdays, grid, footer);
    element.append(trigger, panel);

    function panelButton(className, name, handler) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = className;
        if (name) button.setAttribute("aria-label", name);
        button.addEventListener("click", handler);
        return button;
    }

    function firstKey() {
        return `${new Date().getFullYear() - DATE_YEARS_BACK}-01-01`;
    }

    function lastKey() {
        return `${new Date().getFullYear() + DATE_YEARS_AHEAD}-12-31`;
    }

    function inRange(key) {
        return key >= firstKey() && key <= lastKey();
    }

    function showValue() {
        const text = selected ? dateText(selected) : placeholder;
        triggerText.textContent = text;
        trigger.classList.toggle("empty", !selected);
        trigger.setAttribute("aria-label", `${label}: ${text}`);
    }

    function pick(key) {
        const changed = key !== selected;
        selected = key;
        showValue();
        panel.hidePopover();
        trigger.focus({ preventScroll: true });
        if (changed && onChange) onChange(key);
    }

    // Show the month of a day and make that day the keyboard position.
    function goTo(key, { focus = false } = {}) {
        focusKey = key < firstKey() ? firstKey() : key > lastKey() ? lastKey() : key;
        renderMonth();
        if (focus) grid.querySelector('[tabindex="0"]').focus({ preventScroll: true });
    }

    function moveMonth(step, options) {
        const date = keyToDate(focusKey);
        goToMonth(date.getFullYear(), date.getMonth() + step, options);
    }

    // Keeps the day of the month when it exists there (31 Jan → 28 Feb).
    function goToMonth(year, month, options) {
        const lastDay = new Date(year, month + 1, 0).getDate();
        const day = Math.min(keyToDate(focusKey).getDate(), lastDay);
        goTo(dateToKey(new Date(year, month, day)), options);
    }

    function renderMonth() {
        const shown = keyToDate(focusKey);
        const year = shown.getFullYear();
        const month = shown.getMonth();
        const thisYear = new Date().getFullYear();
        const todayKey = dateToKey(new Date());

        yearSelect.replaceChildren();
        for (let y = thisYear - DATE_YEARS_BACK; y <= thisYear + DATE_YEARS_AHEAD; y += 1) {
            yearSelect.append(new Option(String(y), String(y)));
        }
        yearSelect.value = String(year);
        monthSelect.value = String(month);
        previous.disabled = !inRange(dateToKey(new Date(year, month, 0)));
        next.disabled = !inRange(dateToKey(new Date(year, month + 1, 1)));
        clearButton.disabled = !selected;

        // Always six weeks, so the panel keeps its height between months.
        const offset = (new Date(year, month, 1).getDay() + 6) % 7;
        grid.replaceChildren();
        for (let index = 0; index < 42; index += 1) {
            const date = new Date(year, month, 1 - offset + index);
            const key = dateToKey(date);
            const day = document.createElement("button");
            day.type = "button";
            day.className = "date-day";
            day.dataset.date = key;
            day.textContent = String(date.getDate());
            day.tabIndex = key === focusKey ? 0 : -1;
            day.disabled = !inRange(key);
            day.classList.toggle("outside", date.getMonth() !== month);
            day.classList.toggle("selected", key === selected);
            day.setAttribute("aria-pressed", String(key === selected));
            if (key === todayKey) day.setAttribute("aria-current", "date");
            day.setAttribute("aria-label", dateText(key, {
                weekday: "long", month: "long", day: "numeric", year: "numeric",
            }));
            grid.append(day);
        }
    }

    // Below the field, or above it when there is no room below.
    function place() {
        const field = trigger.getBoundingClientRect();
        const gap = 6;
        const margin = 8;
        const { offsetWidth: width, offsetHeight: height } = panel;
        const fitsBelow = field.bottom + gap + height <= window.innerHeight - margin;
        const top = fitsBelow ? field.bottom + gap : field.top - gap - height;
        panel.style.top = `${Math.max(margin, Math.min(top, window.innerHeight - height - margin))}px`;
        panel.style.left = `${Math.max(margin, Math.min(field.left, window.innerWidth - width - margin))}px`;
    }

    function closeOnMove(event) {
        if (event.type === "scroll" && panel.contains(event.target)) return;
        panel.hidePopover();
    }

    monthSelect.addEventListener("change", () => {
        goToMonth(Number(yearSelect.value), Number(monthSelect.value));
    });
    yearSelect.addEventListener("change", () => {
        goToMonth(Number(yearSelect.value), Number(monthSelect.value));
    });

    grid.addEventListener("click", (event) => {
        const day = event.target.closest(".date-day");
        if (day) pick(day.dataset.date);
    });

    grid.addEventListener("keydown", (event) => {
        const steps = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
        if (steps[event.key]) {
            const date = keyToDate(focusKey);
            date.setDate(date.getDate() + steps[event.key]);
            goTo(dateToKey(date), { focus: true });
        } else if (event.key === "PageUp" || event.key === "PageDown") {
            moveMonth(event.key === "PageUp" ? -1 : 1, { focus: true });
        } else {
            return;
        }
        event.preventDefault();
    });

    panel.addEventListener("beforetoggle", (event) => {
        if (event.newState !== "open") return;
        panel.classList.remove("placed");
        // A date saved before with an impossible year opens on today instead.
        goTo(selected && inRange(selected) ? selected : dateToKey(new Date()));
    });
    panel.addEventListener("toggle", (event) => {
        if (event.newState === "open") {
            place();
            panel.classList.add("placed");
            grid.querySelector('[tabindex="0"]').focus({ preventScroll: true });
            window.addEventListener("scroll", closeOnMove, true);
            window.addEventListener("resize", closeOnMove);
        } else {
            window.removeEventListener("scroll", closeOnMove, true);
            window.removeEventListener("resize", closeOnMove);
        }
    });

    showValue();

    return {
        element,
        get value() { return selected; },
        set value(key) {
            selected = key || "";
            showValue();
        },
        get disabled() { return trigger.disabled; },
        set disabled(state) { trigger.disabled = state; },
    };
}
