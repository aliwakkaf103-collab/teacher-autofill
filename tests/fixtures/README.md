# Test fixtures (offline end-to-end harness)

These fixtures let both form lanes (Google Forms, KoboToolbox/Enketo) verify
the full path `fetch -> parse -> plan -> answer -> submit` with **zero real
network traffic**. Nothing here ever contacts a real form.

## Files

- `competition_form.html` — real captured public Google Form (lead's fixture).
- `google_form.html` — synthetic public Google Form page: `fbzx` hidden input,
  `entry.<id>` inputs, and `FB_PUBLIC_LOAD_DATA_` in the same shape
  `gforms.parse_form` reads (`data[1][1]` items, `data[3]` title).
- `kobo_form.xml` — synthetic ODK XForm (Arabic + English itext, string /
  date / select1 / multi-select / textarea, `%%SUBMISSION_URL%%` placeholder
  the server replaces at serve time).
- `server.py` — `FixtureServer`, a loopback-only HTTP server.

## FixtureServer routes

| Route | Mimics |
| --- | --- |
| `GET /google/forms/d/e/<id>/viewform` | public Google Form page |
| `POST /google/forms/d/e/<id>/formResponse` | Google submit (records fields, returns the confirmation page) |
| `GET /kobo/<user>/formList` | OpenRosa formList (points at form.xml) |
| `GET /kobo/<user>/forms/1/form.xml` | XForm download |
| `GET /x/<id>` | Enketo webform JS shell |
| `POST /transform/xform/<id>` | Enketo form load (returns `{form, model}` JSON) |
| `POST /submission/<id>` | Enketo OpenRosa submission (records `xml_submission_file`, returns 201) |
| `HEAD/POST /kobo/submission` | OpenRosa submission (records `xml_submission_file`, returns 201) |
| `GET /__records` / `/__reset` | test introspection |

Every POST is appended to `server.records` (`kind`, `path`, `data`) so tests
assert exactly what would have been sent.

```python
from tests.fixtures.server import FixtureServer

with FixtureServer() as srv:
    ...  # srv.google_url, srv.kobo_formlist_url, srv.records
```

Rule: tests must never pass `allow_real=True` to `kobo.submit`, and must never
point the fixture server at a non-loopback address.
