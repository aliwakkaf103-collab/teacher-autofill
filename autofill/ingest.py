"""Decode an admin-uploaded file of a gated form: .html, .mhtml/.mht (Chrome Android offline page), or a PDF print."""
import email, email.policy, shutil, subprocess, tempfile


def kind_of(name: str, data: bytes) -> str:
    n = (name or "").lower()
    if data[:5] == b"%PDF-" or n.endswith(".pdf"):
        return "pdf"
    head = data[:2000].lower()
    if n.endswith((".mhtml", ".mht")) or b"mime-version" in head and b"multipart/related" in head:
        return "mhtml"
    return "html"


def mhtml_to_html(data: bytes) -> str:
    msg = email.message_from_bytes(data, policy=email.policy.default)
    best = ""
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            try:
                txt = part.get_content()
            except Exception:
                txt = part.get_payload(decode=True).decode("utf-8", "replace")
            if "FB_PUBLIC_LOAD_DATA_" in txt:
                return txt
            if len(txt) > len(best):
                best = txt
    return best


def pdf_to_labels(data: bytes) -> list:
    """Question labels from a PDF print (text only; no entry ids). Needs pdftotext (poppler)."""
    if not shutil.which("pdftotext"):
        raise RuntimeError("pdftotext not installed")
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(data); f.flush()
        out = subprocess.run(["pdftotext", "-layout", f.name, "-"], capture_output=True, timeout=30).stdout.decode("utf-8", "replace")
    labels, seen = [], set()
    for line in out.splitlines():
        s = line.strip().rstrip("*").strip()
        if 3 <= len(s) <= 200 and s not in seen and not s.lower().startswith(("page ", "http", "sign in", "switch account")):
            seen.add(s); labels.append(s)
    return labels


def form_url_in(html: str) -> str:
    """A Google Form URL naming the form inside a saved page (canonical/og:url/action), else ''."""
    import re
    m = re.search(r"https://docs\.google\.com/forms/d/e/[A-Za-z0-9_-]+", html)
    return m.group(0) if m else ""
