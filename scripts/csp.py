"""The frontend's Content-Security-Policy, kept in one place.

GitHub Pages cannot send response headers, so every page carries the policy
in a <meta> tag. Pages that load Google sign-in get Google's additions; the
signed-in pages do not. nginx (Docker) also sends a header: the looser
sign-in policy plus frame-ancestors, which browsers ignore in a meta tag.
A page must pass both, so the signed-in pages stay strict under nginx too.

    python scripts/csp.py           write the policy into the pages and nginx.conf
    python scripts/csp.py --check   fail if any of them is out of date (CI)
"""

import re
import sys
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

API_ORIGINS = [
    "https://student-deadline-tracker-nroz.onrender.com",
    # Local development (see config.js).
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]

DIRECTIVES = {
    "default-src": ["'self'"],
    "script-src": ["'self'"],
    "style-src": ["'self'", "https://fonts.googleapis.com"],
    "font-src": ["https://fonts.gstatic.com"],
    # Profile pictures and previews are fetched and shown as blob: URLs.
    "img-src": ["'self'", "data:", "blob:"],
    "connect-src": ["'self'", *API_ORIGINS],
    # PDF previews open a blob: URL in an iframe.
    "frame-src": ["blob:"],
    # The blob: PDF preview inherits this policy, and Chrome's PDF viewer
    # counts as a plugin, so 'none' would blank it. Only blob: is allowed.
    "object-src": ["blob:"],
    "base-uri": ["'self'"],
    "form-action": ["'self'"],
}

# Google Identity Services, on the pages that load it. Its script also adds
# inline <style> elements and style attributes, so those pages need
# 'unsafe-inline' for styles (never for scripts).
GOOGLE_SCRIPT = "https://accounts.google.com/gsi/client"
GOOGLE_ADDITIONS = {
    "script-src": [GOOGLE_SCRIPT],
    "style-src": ["'unsafe-inline'", "https://accounts.google.com/gsi/style"],
    "connect-src": ["https://accounts.google.com/gsi/"],
    "frame-src": ["https://accounts.google.com/gsi/"],
}
HEADER_ONLY = {"frame-ancestors": ["'none'"]}


def policy(*parts: dict[str, list[str]]) -> str:
    merged: dict[str, list[str]] = {}
    for part in parts:
        for name, values in part.items():
            merged.setdefault(name, []).extend(values)
    return "; ".join(f"{name} {' '.join(values)}" for name, values in merged.items())


META_PATTERN = re.compile(r'<meta http-equiv="Content-Security-Policy"[^>]*>')


def meta_tag(page_text: str) -> str:
    # Look past the policy tag itself, which names the Google script too.
    loads_google = GOOGLE_SCRIPT in META_PATTERN.sub("", page_text)
    parts = [DIRECTIVES, GOOGLE_ADDITIONS] if loads_google else [DIRECTIVES]
    return f'<meta http-equiv="Content-Security-Policy" content="{policy(*parts)}" />'


HEADER_POLICY = policy(DIRECTIVES, GOOGLE_ADDITIONS, HEADER_ONLY)
# The tag goes right after the charset, before anything the policy governs.
CHARSET_PATTERN = re.compile(r'(^[ \t]*)?<meta charset="UTF-8" />', re.MULTILINE)

HEADER_LINE = f'add_header Content-Security-Policy "{HEADER_POLICY}" always;'
HEADER_PATTERN = re.compile(r'add_header Content-Security-Policy "[^"]*" always;')


def updated_page(text: str) -> str:
    tag = meta_tag(text)
    if META_PATTERN.search(text):
        return META_PATTERN.sub(lambda _: tag, text, count=1)
    match = CHARSET_PATTERN.search(text)
    if match is None:
        raise ValueError('no <meta charset="UTF-8" /> to put the policy after')
    # On a line of its own when the charset tag has one, else inline beside it.
    newline = "\r\n" if "\r\n" in text else "\n"
    indent = match.group(1)
    separator = "" if indent is None else newline + indent
    return text[: match.end()] + separator + tag + text[match.end():]


def updated_nginx(text: str) -> str:
    if not HEADER_PATTERN.search(text):
        raise ValueError("no Content-Security-Policy add_header line")
    return HEADER_PATTERN.sub(HEADER_LINE, text, count=1)


def main() -> int:
    check = "--check" in sys.argv[1:]
    targets = [(path, updated_page) for path in sorted(FRONTEND.glob("*.html"))]
    targets.append((FRONTEND / "nginx.conf", updated_nginx))

    stale = []
    for path, update in targets:
        # newline="" keeps each file's own line endings.
        text = path.read_text(encoding="utf-8", newline="")
        try:
            new_text = update(text)
        except ValueError as error:
            print(f"{path.name}: {error}")
            return 1
        if new_text != text:
            stale.append(path.name)
            if not check:
                path.write_text(new_text, encoding="utf-8", newline="")

    if check and stale:
        print("Content-Security-Policy is out of date in: " + ", ".join(stale))
        print("Run: python scripts/csp.py")
        return 1
    print(f"{'Checked' if check else 'Wrote'} the policy in {len(targets)} files"
          + (f" ({len(stale)} changed)." if not check else "."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
