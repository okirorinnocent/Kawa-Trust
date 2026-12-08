"""
Vercel Python function: one endpoint, route chosen with ?r=<route>  e.g. /api/index?r=media
Every request needs the header X-Access-Code == APP_ACCESS_CODE (set it in Vercel > Settings > Environment Variables).
"""
import hmac
import json
import os
import sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _core as c  # noqa: E402
from _db import get_store  # noqa: E402

MAX_BODY = 4_400_000  # Vercel rejects request bodies above 4.5 MB


def _default(o):
    try:
        import numpy as np
        if isinstance(o, np.generic):
            return o.item()
    except Exception:
        pass
    return str(o)


# ---------------------------------------------------------------- routes (each returns a JSON-able dict)
def r_status(ctx):
    return {"backend": get_store().name, "gemini": bool(c.gemini_key()), "intents": c.INTENTS,
            "default_roles": c.DEFAULT_ROLE_CAP, "max_upload_mb": 4.4}


def r_media(ctx):
    name = ctx["q"].get("name", "file")
    ext = name.lower().rsplit(".", 1)[-1]
    if not ctx["raw"]:
        raise ValueError("No file received.")
    if ext in ("jpg", "jpeg", "png", "webp"):
        kind, res = "image", c.screen_image(ctx["raw"])
    elif ext in ("wav", "mp3", "m4a", "ogg", "flac"):
        kind, res = "audio", c.screen_audio(ctx["raw"], name)
    else:
        kind, res = "document", c.screen_document(ctx["raw"], name)
    res.update(kind=kind, file=name)
    c.audit("media", ctx["actor"], f"screen_{kind}", f"{name} score={res['score']}")
    return res


def r_privacy_sample(ctx):
    return {"data_csv": c.sample_customers_csv(150), "perms_csv": c.SAMPLE_PERMS_CSV}


def r_privacy_scan(ctx):
    j = ctx["json"]
    rows = c.parse_csv(j.get("data_csv", ""))
    if not rows:
        raise ValueError("The data file is empty or not a valid CSV with a header row.")
    findings = c.scan_rows(rows)
    perm_issues = None
    if j.get("perms_csv"):
        perm_issues = c.analyze_permissions(c.parse_csv(j["perms_csv"]), findings, j.get("role_cap") or None)
    html = c.privacy_report_html(j.get("filename", "dataset.csv"), len(rows), len(rows[0]), findings, perm_issues,
                                 j.get("org") or "Your Organisation")
    c.audit("privacy", ctx["actor"], "scan", f"{j.get('filename')}: {len(findings)} findings")
    return {"rows": len(rows), "columns": len(rows[0]), "findings": findings, "permission_issues": perm_issues, "report_html": html}


def r_agent_analyse(ctx):
    text = ctx["json"].get("text", "").strip()
    if not text:
        raise ValueError("Paste or upload an email first.")
    c.ensure_seed()
    ex, engine, cost = c.agent_read(text)
    import hashlib
    src = "email:" + hashlib.md5(text.encode()).hexdigest()[:8]
    ids = c.propose_actions(ex, src)
    c.audit("agent", ctx["actor"], "analysed", f"{src} intent={ex['intent']} engine={engine}")
    return {"extraction": ex, "engine": engine, "action_ids": ids}


def r_agent_actions(ctx):
    st = ctx["q"].get("status", "pending")
    return {"actions": get_store().select("actions", {"status": st}, order="id.desc" if st != "pending" else "id.asc")}


def r_agent_approve(ctx):
    j = ctx["json"]
    return {"message": c.exec_action(int(j["id"]), ctx["actor"], j.get("edits"))}


def r_agent_reject(ctx):
    return {"message": c.reject_action(int(ctx["json"]["id"]), ctx["actor"])}


def r_agent_rollback(ctx):
    return {"message": c.rollback_action(int(ctx["json"]["id"]), ctx["actor"])}


def r_agent_audit(ctx):
    rows = [r for r in get_store().select("audit_log", order="id.desc", limit=300) if r["module"] == "agent"]
    return {"log": rows}


def r_agent_systems(ctx):
    c.ensure_seed()
    s = get_store()
    return {"records": s.select("records"), "outbox": s.select("outbox", order="id.desc", limit=50),
            "tasks": s.select("tasks", order="id.desc", limit=50)}


def r_doc_index(ctx):
    pages = c.extract_pdf_pages(ctx["raw"])
    if not any(pages):
        raise ValueError("This PDF has no text layer (probably scanned). OCR it first, then upload.")
    if sum(len(p) for p in pages) > 1_500_000:
        raise ValueError("PDF text is too large for this demo (limit about 1.5 million characters).")
    row = get_store().insert("documents", {"ts": c.now_s(), "name": ctx["q"].get("name", "document.pdf"), "pages": pages})
    idx, _ = c.get_index(row["id"])
    c.audit("docassist", ctx["actor"], "index", f"{row.get('name')} pages={len(pages)}")
    return {"doc_id": row["id"], "pages": len(pages), "empty_pages": sum(1 for p in pages if not p), "passages": len(idx.passages)}


def r_doc_ask(ctx):
    j = ctx["json"]
    q = (j.get("question") or "").strip()
    if not q:
        raise ValueError("Type a question.")
    idx, _ = c.get_index(int(j["doc_id"]))
    mode = "gemini" if j.get("mode") == "gemini" and c.gemini_key() else "extractive"
    res = c.ask_document(idx, q, mode)
    version = "docassist-gemini-v1" if mode == "gemini" else "docassist-extractive-v1"
    res["log_id"] = c.log_eval("docassist", version, q, "", res["answer"], None, int(res["blocked_hallucination"]),
                               res.get("latency_ms", 0), res["cost"], int(res["answer"] == c.NOT_FOUND),
                               "blocked by citation check" if res["blocked_hallucination"] else "")
    return res


def r_doc_feedback(ctx):
    j = ctx["json"]
    ok = 1 if j.get("correct") else 0
    vals = {"correct": ok}
    if not ok:
        vals["error_type"] = "user marked wrong"
    get_store().update("eval_logs", {"id": int(j["log_id"])}, vals)
    return {"message": "Logged."}


def r_lg_transcribe(ctx):
    text, cost = c.transcribe(ctx["raw"], ctx["q"].get("mime") or "audio/wav")
    c.log_eval("luganda", "stt-gemini", "audio:" + ctx["q"].get("name", ""), "", text, None, 0, 0, cost, 0, "")
    return {"text": text}


def r_lg_classify(ctx):
    text = ctx["json"].get("text", "").strip()
    if not text:
        raise ValueError("Type or transcribe a message first.")
    return c.classify_intent(text)


def r_lg_confirm(ctx):
    j = ctx["json"]
    c.log_eval("luganda", j.get("model_version", ""), j["text"], j["intent"], j["intent"], 1, 0, 0, 0, 0, "")
    return {"message": "Confirmed. Thank you."}


def r_lg_correct(ctx):
    j = ctx["json"]
    if j["label"] not in c.INTENTS:
        raise ValueError("Unknown intent.")
    text = (j.get("transcript_fix") or "").strip() or j["text"]
    get_store().insert("corrections", {"ts": c.now_s(), "text": text, "predicted": j.get("predicted", ""),
                                       "label": j["label"], "transcript_fix": (j.get("transcript_fix") or "")})
    c.audit("luganda", ctx["actor"], "correction", f"{j.get('predicted')} -> {j['label']}: {text[:150]}")
    c.log_eval("luganda", j.get("model_version", ""), j["text"], j["label"], j.get("predicted", ""),
               int(j["label"] == j.get("predicted")), 0, 0, 0, 0, "" if j["label"] == j.get("predicted") else f"{j.get('predicted')} -> {j['label']}")
    return {"message": "Correction saved. The classifier now uses it."}


def r_lg_corrections(ctx):
    return {"corrections": get_store().select("corrections", order="id.desc", limit=200)}


def r_eval_summary(ctx):
    return c.eval_summary(ctx["q"].get("module"))


def r_eval_import(ctx):
    j = ctx["json"]
    rows = j.get("rows") or []
    if len(rows) > 2000:
        raise ValueError("Import at most 2000 rows at a time.")
    return {"imported": c.import_eval_rows(rows, j.get("module") or "external")}


def r_eval_demo(ctx):
    c.seed_demo_eval()
    return {"message": "Demo data loaded."}


def r_eval_clear_demo(ctx):
    get_store().delete("eval_logs", {"module": "demo"})
    return {"message": "Demo data deleted."}


GET = {"status": r_status, "privacy/sample": r_privacy_sample, "agent/actions": r_agent_actions, "agent/audit": r_agent_audit,
       "agent/systems": r_agent_systems, "luganda/corrections": r_lg_corrections, "eval/summary": r_eval_summary}
POST = {"media": r_media, "privacy/scan": r_privacy_scan, "agent/analyse": r_agent_analyse, "agent/approve": r_agent_approve,
        "agent/reject": r_agent_reject, "agent/rollback": r_agent_rollback, "doc/index": r_doc_index, "doc/ask": r_doc_ask,
        "doc/feedback": r_doc_feedback, "luganda/transcribe": r_lg_transcribe, "luganda/classify": r_lg_classify,
        "luganda/confirm": r_lg_confirm, "luganda/correct": r_lg_correct, "eval/import": r_eval_import,
        "eval/demo": r_eval_demo, "eval/clear_demo": r_eval_clear_demo}


class handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj, default=_default).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _handle(self, method):
        try:
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            route = q.get("r", "").strip("/")
            table = GET if method == "GET" else POST
            fn = table.get(route)
            if fn is None:
                return self._send(404, {"error": f"Unknown route '{route}'."})
            expected = os.environ.get("APP_ACCESS_CODE", "")
            if not expected and os.environ.get("DT_ALLOW_OPEN") != "1":
                return self._send(503, {"error": "Server is not configured: set APP_ACCESS_CODE in Vercel environment variables."})
            if expected and not hmac.compare_digest(self.headers.get("X-Access-Code", ""), expected):
                return self._send(401, {"error": "Invalid access code."})
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._send(413, {"error": "File too large. The limit on this host is about 4.4 MB."})
            raw = self.rfile.read(length) if length else b""
            ctx = {"q": q, "raw": raw, "actor": (self.headers.get("X-Actor") or "officer")[:60], "json": {}}
            if method == "POST" and raw and "json" in (self.headers.get("Content-Type") or ""):
                ctx["json"] = json.loads(raw.decode("utf8"))
            self._send(200, fn(ctx))
        except (ValueError, KeyError) as e:
            self._send(400, {"error": str(e) if isinstance(e, ValueError) else f"Missing field: {e}"})
        except RuntimeError as e:
            self._send(502, {"error": str(e)})
        except Exception as e:  # never leak internals or secrets
            self._send(500, {"error": f"Server error: {type(e).__name__}"})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def log_message(self, *a):
        pass
