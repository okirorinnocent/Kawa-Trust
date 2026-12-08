import os, sys, io, json, threading, wave, time
os.environ.update(DT_ALLOW_OPEN="1", DT_DB="/tmp/dtv_test.db"); os.environ.pop("APP_ACCESS_CODE",None)
if os.path.exists("/tmp/dtv_test.db"): os.remove("/tmp/dtv_test.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
from http.server import HTTPServer
import index, requests, numpy as np
from PIL import Image
srv = HTTPServer(("127.0.0.1", 8123), index.handler); threading.Thread(target=srv.serve_forever, daemon=True).start()
B = "http://127.0.0.1:8123/api/index"
def get(r, **p): x = requests.get(B, params={"r": r, **p}); return x.status_code, x.json()
def post(r, js=None, raw=None, **p):
    if js is not None: x = requests.post(B, params={"r": r, **p}, json=js, headers={"X-Actor": "tester"})
    else: x = requests.post(B, params={"r": r, **p}, data=raw, headers={"X-Actor": "tester"})
    return x.status_code, x.json()
ok = lambda name, cond, extra="": print(("PASS " if cond else "FAIL ") + name, extra if not cond else "")

s, j = get("status"); ok("status", s == 200 and "SQLite" in j["backend"])
# media: image / wav / pdf
rng = np.random.default_rng(0); b = io.BytesIO(); Image.fromarray(rng.integers(0, 255, (300, 400, 3), dtype="uint8")).save(b, "JPEG")
s, j = post("media", raw=b.getvalue(), name="a.jpg"); ok("media image", s == 200 and "ela_image" in j and j["score"] >= 0, j)
sr = 16000; t = np.arange(sr * 6) / sr; x = (0.3 * np.sin(2 * np.pi * 150 * t) * (np.sin(2 * np.pi * .5 * t) > 0))
bw = io.BytesIO(); w = wave.open(bw, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes((x * 32767).astype(np.int16).tobytes()); w.close()
s, j = post("media", raw=bw.getvalue(), name="v.wav"); ok("media audio", s == 200 and j["score"] >= 20, j)
s, j = post("media", raw=b"notapdf", name="x.pdf"); ok("media bad pdf 400", s == 400, j)
# privacy
s, j = get("privacy/sample"); s, r = post("privacy/scan", {"data_csv": j["data_csv"], "perms_csv": j["perms_csv"], "filename": "s.csv"})
ok("privacy", s == 200 and any("PLAIN TEXT" in f["category"] for f in r["findings"]) and len(r["permission_issues"]) > 5 and "<html" in r["report_html"], r.get("error"))
# agent
email = "From: Grace Nakato <grace@example.com>\nSubject: Payment not showing LN-1001\nI paid UGX 250,000 via mobile money for LN-1001. Urgent. My phone 0772123456."
s, a = post("agent/analyse", {"text": email}); ok("agent analyse", s == 200 and len(a["action_ids"]) == 3, a)
s, p = get("agent/actions", status="pending"); ok("pending 3", len(p["actions"]) == 3)
ok("nothing executed yet", get("agent/systems")[1]["outbox"] == [])
upd = [x for x in p["actions"] if x["type"] == "update_record"][0]
s, r = post("agent/approve", {"id": upd["id"]}); ok("approve", s == 200 and r["message"] == "Executed.", r)
ok("record changed", [x for x in get("agent/systems")[1]["records"] if x["ref"] == "LN-1001"][0]["status"] == "Payment under verification")
s, r = post("agent/rollback", {"id": upd["id"]}); ok("rollback", s == 200)
ok("record restored", [x for x in get("agent/systems")[1]["records"] if x["ref"] == "LN-1001"][0]["status"] == "Under review")
s, r = post("agent/approve", {"id": upd["id"]}); ok("double approve blocked", s == 400)
rep = [x for x in p["actions"] if x["type"] == "reply_email"][0]
ok("reply has no phone", "0772" not in rep["payload"])
s, r = post("agent/reject", {"id": rep["id"]}); ok("reject", s == 200)
ok("audit entries", len(get("agent/audit")[1]["log"]) >= 6)
# doc
from reportlab.pdfgen import canvas
bp = io.BytesIO(); cv = canvas.Canvas(bp)
for txt in ["Section 1 Attendance.\nStudents must attend at least 75 percent of all lectures in a semester.", "Section 2 Fees.\nA late payment fee of UGX 50,000 applies after the deadline."]:
    y = 800
    for l in txt.split("\n"): cv.drawString(60, y, l); y -= 16
    cv.showPage()
cv.save()
s, d = post("doc/index", raw=bp.getvalue(), name="policy.pdf"); ok("doc index", s == 200 and d["pages"] == 2, d)
s, r = post("doc/ask", {"doc_id": d["doc_id"], "question": "How much is the late payment fee?"}); ok("doc answer", r["citations"][0]["page"] == 2 and r["citation_check"] == "PASS", r)
s, r2 = post("doc/ask", {"doc_id": d["doc_id"], "question": "Who is the Vice Chancellor?"}); ok("doc not found", r2["answer"] == "Not found in document")
post("doc/feedback", {"log_id": r["log_id"], "correct": True})
# luganda
s, r = post("luganda/classify", {"text": "nasasudde ssente zange naye tezirabika"}); ok("luganda", r["intent"] == "Payment Issue", r)
post("luganda/correct", {"text": "qwerty ssente", "predicted": "Other", "label": "Complaint", "model_version": r["model_version"]})
ok("model v2 after correction", "v2" in post("luganda/classify", {"text": "hello"})[1]["model_version"])
s, r = post("luganda/transcribe", raw=b"abc", mime="audio/wav"); ok("transcribe w/o key -> 502 clean error", s == 502 and "GEMINI" in r["error"], r)
# eval
post("eval/demo"); s, e = get("eval/summary"); ok("eval", s == 200 and any(k["model_version"] == "support-bot-v2" for k in e["kpis"]), e)
ok("v2 better acc", [k for k in e["kpis"] if k["model_version"] == "support-bot-v2"][0]["accuracy_%"] > [k for k in e["kpis"] if k["model_version"] == "support-bot-v1"][0]["accuracy_%"])
s, r = post("eval/import", {"rows": [{"model_version": "m1", "question": "a", "expected": "kampala", "answer": "Kampala city", "latency_ms": "100"}]}); ok("import", r["imported"] == 1)
post("eval/clear_demo"); ok("clear demo", not any(k["model_version"].startswith("support-bot") for k in get("eval/summary")[1]["kpis"]))
# security
os.environ.pop("DT_ALLOW_OPEN"); s, r = get("status"); ok("closed without APP_ACCESS_CODE (503)", s == 503)
os.environ["APP_ACCESS_CODE"] = "s3cret"; s, r = get("status"); ok("401 without code", s == 401)
x = requests.get(B, params={"r": "status"}, headers={"X-Access-Code": "s3cret"}); ok("200 with code", x.status_code == 200)
big = requests.post(B, params={"r": "media"}, data=b"x" * 4_500_000, headers={"X-Access-Code": "s3cret"}); ok("413 oversize", big.status_code == 413)
