"""Local fixture server for offline end-to-end tests.

Mimics, on 127.0.0.1 only:
  * a PUBLIC Google Form:  GET  /google/forms/d/e/<id>/viewform
                           POST /google/forms/d/e/<id>/formResponse
  * a KoboToolbox/KoboCat form: GET  /kobo/<user>/formList        (OpenRosa formList)
                                GET  /kobo/<user>/forms/1/form.xml (XForm)
                                HEAD /kobo/submission             (OpenRosa probe)
                                POST /kobo/submission             (OpenRosa submit)
  * test introspection:    GET  /__records   (JSON list of recorded POSTs)
                           GET  /__reset

Everything submitted is recorded in server.records so tests can assert exactly
what would have left the bot. The server never talks to the real network.

Usage:
    with FixtureServer() as srv:
        form = gforms.parse_form(httpx.get(srv.google_url).text, srv.google_url)
        ...
"""
from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qsl

DATA = Path(__file__).parent


def _parse_multipart(body: bytes, content_type: str) -> dict:
    """Minimal multipart/form-data parser: {field_name: (filename, content_type, bytes)}."""
    m = re.search(r"boundary=([^;]+)", content_type)
    if not m:
        return {}
    boundary = m.group(1).strip().strip('"').encode()
    parts = {}
    for chunk in body.split(b"--" + boundary):
        chunk = chunk.strip(b"\r\n")
        if not chunk or chunk == b"--":
            continue
        head, _, payload = chunk.partition(b"\r\n\r\n")
        headers = head.decode("utf-8", "replace")
        name_m = re.search(r'name="([^"]+)"', headers)
        if not name_m:
            continue
        fname_m = re.search(r'filename="([^"]*)"', headers)
        ctype_m = re.search(r"Content-Type:\s*(\S+)", headers, re.I)
        parts[name_m.group(1)] = (
            fname_m.group(1) if fname_m else None,
            ctype_m.group(1) if ctype_m else None,
            payload.rstrip(b"\r\n").removesuffix(b"--").rstrip(b"\r\n"),
        )
    return parts


class _Handler(BaseHTTPRequestHandler):
    server_version = "FixtureServer/0.1"

    # -- helpers -------------------------------------------------------------
    def _send(self, status, body=b"", ctype="text/html; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    @property
    def base(self):
        return f"http://{self.headers.get('Host', '127.0.0.1')}"

    def _record(self, kind, parsed):
        self.server.fixtures.records.append({"kind": kind, "path": self.path, "data": parsed})

    def log_message(self, *a):  # keep test output clean
        pass

    # -- routes ----------------------------------------------------------------
    def do_HEAD(self):
        if self.path.startswith("/kobo/submission"):
            self._send(204, b"", extra={
                "X-OpenRosa-Version": "1.0",
                "X-OpenRosa-Accept-Content-Length": "10485760",
                "Location": self.base + "/kobo/submission",
            })
        else:
            self._send(404)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/__records":
            return self._send(200, json.dumps(self.server.fixtures.records, ensure_ascii=False),
                              "application/json; charset=utf-8")
        if u.path == "/__reset":
            self.server.fixtures.records.clear()
            return self._send(200, "[]", "application/json")
        if re.fullmatch(r"/google/forms/d/e/[\w-]+/viewform", u.path):
            return self._send(200, (DATA / "google_form.html").read_bytes())
        if re.fullmatch(r"/kobo/[\w-]+/formList", u.path):
            xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<xforms xmlns="http://openrosa.org/xforms/xformsList">'
                "<xform><formID>teacher_registration</formID>"
                "<name>استمارة تسجيل المعلمين</name>"
                f"<downloadUrl>{self.base}/kobo/demo/forms/1/form.xml</downloadUrl>"
                "</xform></xforms>"
            )
            return self._send(200, xml, "text/xml; charset=utf-8")
        if re.fullmatch(r"/kobo/[\w-]+/forms/\d+/form\.xml", u.path):
            xml = (DATA / "kobo_form.xml").read_text().replace(
                "%%SUBMISSION_URL%%", self.base + "/kobo/submission")
            return self._send(200, xml, "text/xml; charset=utf-8")
        if re.fullmatch(r"/x/[A-Za-z0-9]+", u.path):
            return self._send(200, '<!DOCTYPE html><html><head><title>Enketo Express for KoboToolbox</title></head>'
                                   '<body><div class="main-loader"></div>'
                                   '<script type="module" src="/x/js/build/enketo-webform.js"></script>'
                                   '</body></html>')
        return self._send(404, "fixture: not found", "text/plain; charset=utf-8")

    def do_POST(self):
        u = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        ctype = self.headers.get("Content-Type", "")
        if re.fullmatch(r"/google/forms/d/e/[\w-]+/formResponse", u.path):
            fields = dict(parse_qsl(body.decode("utf-8", "replace")))
            self._record("google", fields)
            page = ('<!DOCTYPE html><html dir="rtl"><body>'
                    '<div class="freebirdFormviewerViewResponseConfirmationMessage">'
                    "تم استلام ردك.</div></body></html>")
            return self._send(200, page)
        if u.path == "/kobo/submission":
            parts = _parse_multipart(body, ctype)
            rec = {}
            for name, (fname, pctype, payload) in parts.items():
                rec[name] = {"filename": fname, "content_type": pctype,
                             "text": payload.decode("utf-8", "replace")}
            self._record("kobo", rec)
            resp = ('<?xml version="1.0" encoding="UTF-8"?>'
                    '<OpenRosaResponse xmlns="http://openrosa.org/http/response">'
                    "<message>تم الاستلام</message></OpenRosaResponse>")
            return self._send(201, resp, "text/xml; charset=utf-8")
        if re.fullmatch(r"/transform/xform/[A-Za-z0-9]+", u.path):
            payload = {
                "form": (DATA / "enketo_form.html").read_text(),
                "model": (DATA / "enketo_model.xml").read_text(),
                "languageMap": {"Arabic (ar)": "ar", "English (en)": "en"},
                "transformerVersionMatchesCurrent": True,
            }
            return self._send(200, json.dumps(payload, ensure_ascii=False),
                              "application/json; charset=utf-8")
        if re.fullmatch(r"/submission/[A-Za-z0-9]+", u.path):
            parts = _parse_multipart(body, ctype)
            rec = {}
            for name, (fname, pctype, payload_) in parts.items():
                rec[name] = {"filename": fname, "content_type": pctype,
                             "text": payload_.decode("utf-8", "replace")}
            self._record("enketo", rec)
            resp = ('<?xml version="1.0" encoding="UTF-8"?>'
                    '<OpenRosaResponse xmlns="http://openrosa.org/http/response">'
                    "<message>تم الاستلام</message></OpenRosaResponse>")
            return self._send(201, resp, "text/xml; charset=utf-8")
        return self._send(404, "fixture: not found", "text/plain; charset=utf-8")


class FixtureServer:
    """Context manager: starts the server on an ephemeral loopback port."""

    def __init__(self):
        self.records: list[dict] = []
        self._httpd = None
        self._thread = None

    def __enter__(self) -> "FixtureServer":
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._httpd.fixtures = self
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self._httpd.server_address[1]}"

    @property
    def google_url(self) -> str:
        return f"{self.base}/google/forms/d/e/FIXTURE1/viewform"

    @property
    def kobo_formlist_url(self) -> str:
        return f"{self.base}/kobo/demo/formList"

    @property
    def enketo_url(self) -> str:
        return f"{self.base}/x/FxT3sT1d"

    def of_kind(self, kind: str) -> list[dict]:
        return [r for r in self.records if r["kind"] == kind]
