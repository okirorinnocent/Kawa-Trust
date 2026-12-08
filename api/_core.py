"""
Digital Trust & Trustworthy AI Platform for Uganda: serverless core (no pandas / scipy).
Module 1 is a RISK ASSESSMENT. It never claims media is definitively real or fake.
"""
from __future__ import annotations

import base64
import csv
import datetime as dt
import hashlib
import io
import json
import math
import os
import random
import re
import time
import urllib.error
import urllib.request
import wave
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from html import escape

import numpy as np
from PIL import Image, ImageChops, ImageFilter
from PIL.ExifTags import TAGS

from _db import get_store

DISCLAIMER = ("This is an automated RISK ASSESSMENT based on heuristics. It is not proof that a file is real or fake. "
              "Combine it with human review and other checks (call-back, source verification, original-file request).")


def now_s() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def audit(module, actor, action, detail="", status="ok"):
    get_store().insert("audit_log", {"ts": now_s(), "module": module, "actor": actor, "action": action,
                                     "detail": str(detail)[:2000], "status": status})


def log_eval(module, model_version, question="", expected="", answer="", correct=None, hallucinated=0,
             latency_ms=0.0, cost_usd=0.0, failed=0, error_type=""):
    return get_store().insert("eval_logs", {
        "ts": now_s(), "module": module, "model_version": str(model_version), "question": str(question)[:1000],
        "expected": str(expected)[:1000], "answer": str(answer)[:2000], "correct": correct,
        "hallucinated": int(hallucinated), "latency_ms": float(latency_ms), "cost_usd": float(cost_usd),
        "failed": int(failed), "error_type": str(error_type)[:200]})["id"]


# ----------------------------------------------------------------------------
# Gemini (optional, REST, server-side key)
# ----------------------------------------------------------------------------
GEMINI_PRICE_IN, GEMINI_PRICE_OUT = 0.30, 2.50  # rough USD per 1M tokens, estimate only


def gemini_key() -> str:
    return os.environ.get("GEMINI_API_KEY", "")


def gemini_model() -> str:
    return os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")


def gemini(prompt, audio=None, mime=None, json_mode=False, timeout=50):
    key = gemini_key()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not configured on the server.")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{gemini_model()}:generateContent"
    parts = [{"text": prompt}]
    if audio is not None:
        parts.append({"inline_data": {"mime_type": mime or "audio/wav", "data": base64.b64encode(audio).decode()}})
    cfg = {"temperature": 0}
    if json_mode:
        cfg["responseMimeType"] = "application/json"
    req = urllib.request.Request(url, data=json.dumps({"contents": [{"parts": parts}], "generationConfig": cfg}).encode(),
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            resp = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Gemini HTTP {e.code}: {e.read().decode(errors='ignore')[:200]}")
    except Exception as e:
        raise RuntimeError(f"Gemini request failed: {e}")
    try:
        text = "".join(p.get("text", "") for p in resp["candidates"][0]["content"]["parts"])
    except Exception:
        raise RuntimeError("Unexpected Gemini response.")
    u = resp.get("usageMetadata", {})
    cost = (u.get("promptTokenCount", 0) * GEMINI_PRICE_IN + u.get("candidatesTokenCount", 0) * GEMINI_PRICE_OUT) / 1e6
    return text, cost


def parse_json_loose(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, flags=re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                pass
    return None


# ----------------------------------------------------------------------------
# Shared PII helpers
# ----------------------------------------------------------------------------
RE_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
RE_UG_PHONE = re.compile(r"(?<!\d)(?:\+?256|0)[37]\d{8}(?!\d)")
RE_NIN = re.compile(r"(?<![A-Za-z0-9])(?:CM|CF)[0-9A-Z]{12}(?![A-Za-z0-9])", re.I)
RE_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")


def luhn_ok(num):
    d = [int(x) for x in re.sub(r"\D", "", num)]
    if not 13 <= len(d) <= 19:
        return False
    t = 0
    for i, v in enumerate(reversed(d)):
        if i % 2:
            v *= 2
            v -= 9 if v > 9 else 0
        t += v
    return t % 10 == 0


def norm_phone_text(s):
    return re.sub(r"(?<=\d)[ \-.()](?=\d)", "", s)


def redact_pii(text):
    text = RE_NIN.sub("[NIN]", RE_EMAIL.sub("[EMAIL]", text))
    return RE_UG_PHONE.sub("[PHONE]", norm_phone_text(text))


def mask(s):
    s = str(s)
    return "*" * len(s) if len(s) <= 4 else s[:2] + "*" * (len(s) - 4) + s[-2:]


def risk_label(score):
    if score >= 60:
        return "High Risk"
    if score >= 30:
        return "Review Manually"
    return "Low Risk (no strong indicators found; this is not proof of authenticity)"


def _finish(points, details, extra=None):
    points = [p for p in points if p[1]]
    score = int(max(0, min(100, sum(p[0] for p in points))))
    reasons = [t for _, t in sorted(points, key=lambda x: -x[0])] or [
        "No strong suspicious indicators were found by the automated checks."]
    out = {"score": score, "label": risk_label(score), "reasons": reasons, "details": details, "disclaimer": DISCLAIMER}
    out.update(extra or {})
    return out


# ----------------------------------------------------------------------------
# MODULE 1 - Suspicious media screening
# ----------------------------------------------------------------------------
EDIT_TOOLS = ["photoshop", "gimp", "canva", "snapseed", "picsart", "pixlr", "lightroom", "affinity", "paint.net",
              "facetune", "remini", "faceapp", "capcut", "inshot"]
AI_MARKERS = ["stable diffusion", "midjourney", "comfyui", "dall-e", "dall·e", "firefly", "automatic1111", "invokeai",
              "novelai", "leonardo.ai", "sdxl", "negative prompt"]
PDF_EDIT_TOOLS = ["photoshop", "illustrator", "gimp", "inkscape", "canva", "ilovepdf", "smallpdf", "sejda", "pdfescape",
                  "pdf-xchange", "nitro", "foxit phantom", "pdffiller", "pdfsam", "pdf24", "online2pdf", "lightpdf"]
TTS_MARKERS = [b"elevenlabs", b"wavenet", b"polly", b"coqui", b"tacotron", b"vall-e", b"resemble.ai", b"murf",
               b"play.ht", b"speechify", b"voice.ai", b"so-vits"]


def _blocks(a, b=32):
    h, w = a.shape
    hh, ww = h // b * b, w // b * b
    return a[:hh, :ww].reshape(hh // b, b, ww // b, b)


def _largest_cluster(mask2d):
    h, w = mask2d.shape
    seen = np.zeros_like(mask2d, bool)
    best = 0
    for y in range(h):
        for x in range(w):
            if mask2d[y, x] and not seen[y, x]:
                stack, n = [(y, x)], 0
                seen[y, x] = True
                while stack:
                    cy, cx = stack.pop()
                    n += 1
                    for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                        if 0 <= ny < h and 0 <= nx < w and mask2d[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            stack.append((ny, nx))
                best = max(best, n)
    return best


def screen_image(data: bytes) -> dict:
    pts, det = [], {"sha256": hashlib.sha256(data).hexdigest()}
    try:
        img0 = Image.open(io.BytesIO(data))
        img0.load()
    except Exception as e:
        raise ValueError(f"Could not open image: {e}")
    w0, h0 = img0.size
    det.update(format=img0.format, size=f"{w0}x{h0}")
    exif = {}
    try:
        raw = img0.getexif()
        for k, v in raw.items():
            exif[TAGS.get(k, str(k))] = v
        try:
            for k, v in raw.get_ifd(0x8769).items():
                exif[TAGS.get(k, str(k))] = v
        except Exception:
            pass
    except Exception:
        pass
    info_txt = " ".join(str(v) for v in img0.info.values() if isinstance(v, (str, bytes))).lower()
    exif_txt = " ".join(str(v) for v in exif.values()).lower()
    det["exif_fields"] = len(exif)
    det["camera"] = f"{exif.get('Make', '')} {exif.get('Model', '')}".strip() or None
    det["software"] = str(exif.get("Software")) if exif.get("Software") else None
    if any(m in info_txt or m in exif_txt for m in AI_MARKERS):
        pts.append((40, "Metadata contains text typical of AI image generators (prompt or generator name)."))
    soft = str(exif.get("Software", "")).lower()
    if any(t in soft for t in EDIT_TOOLS):
        pts.append((15, f"Image was processed with an editing app ({exif.get('Software')}). Edited is not the same as fake, but the original may differ."))
    if not exif:
        pts.append((8, "No camera metadata (EXIF). Common for screenshots, social-media forwards and AI images; also common for innocent images."))
    elif not (exif.get("Make") or exif.get("Model")):
        pts.append((5, "EXIF exists but has no camera make/model."))
    try:
        d1, d2 = exif.get("DateTimeOriginal"), exif.get("DateTime")
        if d1 and d2:
            f = "%Y:%m:%d %H:%M:%S"
            if abs((dt.datetime.strptime(str(d2), f) - dt.datetime.strptime(str(d1), f)).total_seconds()) > 86400:
                pts.append((8, f"Capture time ({d1}) and last-modified time ({d2}) are over a day apart: the file was re-saved later."))
    except Exception:
        pass
    if b"c2pa" in data[:200000].lower() or b"jumbf" in data[:200000].lower():
        det["content_credentials"] = "present (verify with a C2PA validator)"
    if w0 == h0 and w0 in (512, 768, 1024, 1536, 2048):
        pts.append((10, f"Square {w0}x{h0} size is a common AI-generator output size."))
    elif w0 % 64 == 0 and h0 % 64 == 0 and not exif:
        pts.append((4, "Both dimensions are multiples of 64 with no camera data (typical of generated or resized images)."))

    img = img0.convert("RGB")
    if max(img.size) > 1600:
        s = 1600 / max(img.size)
        img = img.resize((int(img.size[0] * s), int(img.size[1] * s)), Image.LANCZOS)
    ela_url = None
    if min(img.size) >= 96:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=75)
        buf.seek(0)
        diff = ImageChops.difference(img, Image.open(buf).convert("RGB"))
        ela = np.asarray(diff).astype(np.float32).mean(axis=2)
        bm = _blocks(ela).mean(axis=(1, 3))
        gimg = img.convert("L").filter(ImageFilter.GaussianBlur(1.0))
        gy0, gx0 = np.gradient(np.asarray(gimg).astype(np.float32))
        tex = _blocks(np.hypot(gx0, gy0)).mean(axis=(1, 3))
        lr = np.log((bm + 0.05) / (tex + 1.0))
        med = float(np.median(lr))
        mad = float(np.median(np.abs(lr - med)) * 1.4826) + 0.08
        hi = np.abs(lr - med) / mad > 3.5
        frac = float(hi.mean())
        det["ela_anomalous_block_fraction"] = round(frac, 4)
        if _largest_cluster(hi) >= 4 and frac < 0.25:
            pts.append((18, "A region has a different compression error level than the rest (possible pasted or edited area). See the error-level map."))
        amp = np.clip(ela * (255.0 / max(float(np.percentile(ela, 99.5)), 0.5)), 0, 255).astype(np.uint8)
        e = Image.fromarray(amp)
        e.thumbnail((640, 640))
        b2 = io.BytesIO()
        e.save(b2, "PNG")
        ela_url = "data:image/png;base64," + base64.b64encode(b2.getvalue()).decode()

        gray = img.convert("L")
        g = np.asarray(gray).astype(np.float32)
        resid = g - np.asarray(gray.filter(ImageFilter.GaussianBlur(1.5))).astype(np.float32)
        rb = _blocks(resid).std(axis=(1, 3))
        nm, ncv = float(rb.mean()), float(rb.std() / (rb.mean() + 1e-6))
        det.update(noise_level=round(nm, 2), noise_variation=round(ncv, 2))
        if ncv > 0.9 and nm > 0.8:
            pts.append((12, "Noise pattern is uneven across the image: different parts may come from different sources."))
        if nm < 1.0:
            pts.append((10, "Image is unusually smooth/noise-free for a photo (typical of AI generation or heavy beautify filters)."))
        eb = _blocks(np.hypot(*np.gradient(np.asarray(gray.filter(ImageFilter.GaussianBlur(1.0))).astype(np.float32)))).mean(axis=(1, 3)).ravel()
        t = eb[eb > np.median(eb)]
        if t.size > 8:
            ecv = float(t.std() / (t.mean() + 1e-6))
            det["edge_variation"] = round(ecv, 2)
            if ecv > 1.6:
                pts.append((4, "Edge sharpness varies strongly between regions (possible compositing)."))
        small = np.asarray(gray.resize((8, 8), Image.BOX)).astype(np.float32)
        vecs = []
        for ys, xs in ((0, 0), (0, 4), (4, 0), (4, 4)):
            qy, qx = np.gradient(small[ys:ys + 4, xs:xs + 4])
            vx, vy = float(qx.mean()), float(qy.mean())
            m = math.hypot(vx, vy)
            if m > 1.5:
                vecs.append((vx / m, vy / m))
        if len(vecs) >= 3:
            R = math.hypot(sum(v[0] for v in vecs), sum(v[1] for v in vecs)) / len(vecs)
            det["lighting_agreement"] = round(R, 2)
            if R < 0.25:
                pts.append((5, "Light direction looks different in different parts of the image (weak signal)."))
    res = _finish(pts, det, {"ela_image": ela_url})
    res["limits"] = ("Heuristic checks only (metadata, compression, noise, edges, lighting). They cannot reliably detect modern "
                     "face-swaps or AI faces; use as a triage step.")
    return res


def _read_wav(data):
    try:
        with wave.open(io.BytesIO(data)) as w:
            ch, sw, sr = w.getnchannels(), w.getsampwidth(), w.getframerate()
            frames = w.readframes(min(w.getnframes(), sr * 60))
    except Exception:
        return None, "Only PCM WAV can be decoded on this server. Convert MP3/M4A to WAV and upload again."
    if sw == 1:
        x = (np.frombuffer(frames, np.uint8).astype(np.float32) - 128) / 128
    elif sw == 2:
        x = np.frombuffer(frames, np.int16).astype(np.float32) / 32768
    elif sw == 3:
        b = np.frombuffer(frames[: len(frames) // 3 * 3], np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = np.where(v >= 1 << 23, v - (1 << 24), v).astype(np.float32) / 8388608
    elif sw == 4:
        x = np.frombuffer(frames, np.int32).astype(np.float32) / 2147483648
    else:
        return None, "Unsupported WAV sample width."
    if ch > 1:
        x = x[: len(x) // ch * ch].reshape(-1, ch).mean(axis=1)
    return x, sr


def _welch(x, sr, n=2048):
    if len(x) < n:
        n = 1 << int(math.log2(max(len(x), 64)))
    w = np.hanning(n)
    segs = [x[i:i + n] * w for i in range(0, len(x) - n + 1, n // 2)]
    p = np.mean([np.abs(np.fft.rfft(s)) ** 2 for s in segs], axis=0)
    return np.fft.rfftfreq(n, 1 / sr), p


def screen_audio(data: bytes, filename="audio.wav") -> dict:
    pts, det = [], {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    low = data[:400000].lower()
    hits = [m.decode() for m in TTS_MARKERS if m in low]
    if hits:
        pts.append((40, f"File contains tags of voice-synthesis tools ({', '.join(hits)})."))
    x, sr = _read_wav(data)
    if x is None:
        pts.append((0, sr))
        det["decoded"] = False
        return _finish(pts, det, {"limits": "Only file-tag checks could run."})
    dur = len(x) / sr
    det.update(decoded=True, sample_rate=sr, duration_s=round(dur, 1))
    if dur < 1.5:
        pts.append((0, "Audio is shorter than 1.5 seconds; signal checks are unreliable."))
        return _finish(pts, det)
    hop, win = int(sr * 0.010), int(sr * 0.025)
    nfr = max(1, (len(x) - win) // hop)
    frames = x[np.arange(win)[None, :] + hop * np.arange(nfr)[:, None]]
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-9)
    floor = float(np.percentile(db, 5))
    zero_frac = float((np.abs(frames).max(axis=1) < 1e-5).mean())
    det.update(noise_floor_db=round(floor, 1), digital_silence_fraction=round(zero_frac, 3))
    if zero_frac > 0.04:
        pts.append((12, "Pauses are perfectly silent (digital zeros). Real recordings almost always contain room or line noise."))
    elif floor < -75:
        pts.append((10, "Background noise during pauses is unnaturally low for a real microphone recording."))
    f, p = _welch(x, sr)
    cum = np.cumsum(p) / (p.sum() + 1e-20)
    roll = float(f[min(np.searchsorted(cum, 0.999), len(f) - 1)])
    det["spectral_rolloff_hz"] = round(roll)
    if sr >= 32000 and roll < 5500:
        pts.append((10, "No content above ~5 kHz inside a high-quality file (possible low-quality synthetic source upsampled)."))
    elif roll < 3800:
        pts.append((4, "Narrow bandwidth (phone-call quality). Normal for calls, but limits the checks."))
    f0s, L, step = [], int(sr * 0.04), int(sr * 0.02)
    lo, hi = int(sr / 400), int(sr / 70)
    for s in range(0, len(x) - L, step):
        seg = x[s:s + L]
        if np.sqrt((seg ** 2).mean()) < 0.02:
            continue
        seg = seg - seg.mean()
        ac = np.fft.irfft(np.abs(np.fft.rfft(seg, 2 * L)) ** 2)[:L]
        if ac[0] <= 0 or hi >= len(ac):
            continue
        ac = ac / ac[0]
        k = lo + int(np.argmax(ac[lo:hi]))
        if ac[k] > 0.5:
            f0s.append(sr / k)
    det["voiced_frames"] = len(f0s)
    if len(f0s) > 100:
        sd = float(np.std(12 * np.log2(np.array(f0s))))
        det["pitch_std_semitones"] = round(sd, 2)
        if sd < 1.3:
            pts.append((12, "Pitch is almost flat (monotone), which is typical of some synthetic voices."))
    env = rms[: len(rms) // 50 * 50].reshape(-1, 50).mean(axis=1) if len(rms) >= 50 else np.array([])
    if env.size > 6 and env.std() / (env.mean() + 1e-9) < 0.12 and dur > 5:
        pts.append((6, "Loudness is extremely constant over time (little natural speech dynamics)."))
    res = _finish(pts, det)
    res["limits"] = ("Signal heuristics only. Modern voice clones can pass them. For payments or onboarding use call-back and "
                     "liveness (random phrase) challenges.")
    return res


def _pdf_date(s):
    m = re.search(r"(\d{4})(\d{2})(\d{2})(\d{2})?(\d{2})?(\d{2})?", str(s or ""))
    if not m:
        return None
    try:
        g = [int(v) if v else 0 for v in m.groups()]
        return dt.datetime(g[0], g[1] or 1, g[2] or 1, g[3], g[4], g[5])
    except Exception:
        return None


def screen_document(data: bytes, filename="doc.pdf") -> dict:
    name = filename.lower()
    pts, det = [], {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    if name.endswith((".jpg", ".jpeg", ".png", ".webp")):
        r = screen_image(data)
        r["reasons"].insert(0, "Document was supplied as an image: pixel-level image checks were applied.")
        return r
    if name.endswith(".docx"):
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
            core = ET.fromstring(z.read("docProps/core.xml")) if "docProps/core.xml" in z.namelist() else None
            ns = {"dc": "http://purl.org/dc/elements/1.1/", "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties/",
                  "dcterms": "http://purl.org/dc/terms/"}

            def g(tag):
                e = core.find(tag, ns) if core is not None else None
                return e.text if e is not None else None
            creator, last, created, modified = g("dc:creator"), g("cp:lastModifiedBy"), g("dcterms:created"), g("dcterms:modified")
            det.update(creator=creator, last_modified_by=last, created=created, modified=modified, revision=g("cp:revision"))
            xml = z.read("word/document.xml").decode("utf8", "ignore") if "word/document.xml" in z.namelist() else ""
            if xml.count("<w:ins ") + xml.count("<w:del ") > 0:
                pts.append((10, "Document contains tracked insertions/deletions."))
            if "<w:vanish" in xml:
                pts.append((10, "Document contains hidden text."))
            if any("vbaProject" in n for n in z.namelist()):
                pts.append((12, "Document contains macros."))
            if creator and last and creator != last:
                pts.append((6, f"Created by '{creator}' but last modified by a different user '{last}'."))
            try:
                if created and modified and (dt.datetime.fromisoformat(modified.replace("Z", "")) - dt.datetime.fromisoformat(created.replace("Z", ""))).total_seconds() > 86400:
                    pts.append((5, "Modified more than a day after it was created."))
            except Exception:
                pass
            if core is None:
                pts.append((6, "No document metadata (possibly stripped)."))
        except Exception as e:
            raise ValueError(f"Could not read DOCX: {e}")
        return _finish(pts, det, {"limits": "Metadata checks only."})
    if not name.endswith(".pdf") and data[:5] != b"%PDF-":
        raise ValueError("Unsupported document type. Use PDF, DOCX, JPG or PNG.")
    from pypdf import PdfReader
    try:
        rd = PdfReader(io.BytesIO(data))
    except Exception as e:
        raise ValueError(f"Could not read PDF: {e}")
    md = rd.metadata or {}
    prod, creator = str(md.get("/Producer", "") or ""), str(md.get("/Creator", "") or "")
    cd, mdt = _pdf_date(md.get("/CreationDate")), _pdf_date(md.get("/ModDate"))
    det.update(producer=prod or None, creator=creator or None, created=str(cd) if cd else None,
               modified=str(mdt) if mdt else None, pages=len(rd.pages))
    tools = (prod + " " + creator).lower()
    hit = [t for t in PDF_EDIT_TOOLS if t in tools]
    if hit:
        pts.append((15, f"PDF was produced or edited with a document/image editing tool ({', '.join(hit)})."))
    if re.search(r"microsoft.{0,10}word|print to pdf|google docs|libreoffice|wps", tools):
        pts.append((5, "PDF was made with a general word processor. Official statements/certificates normally come from a system (weak signal)."))
    if cd and mdt and (mdt - cd).total_seconds() > 3600:
        gap = (mdt - cd).total_seconds()
        pts.append((14 if gap > 30 * 86400 else 10, f"File was modified {gap / 86400:.1f} days after it was created."))
    if not md:
        pts.append((6, "No PDF metadata (may have been stripped)."))
    eof = data.count(b"%%EOF")
    det["incremental_saves"] = max(0, eof - 1)
    if eof > 1:
        pts.append((12, f"PDF was saved {eof} times incrementally: content was changed after first creation."))
    fonts, sizes, n_img, n_text = set(), set(), 0, 0
    for pg in rd.pages:
        try:
            sizes.add((round(float(pg.mediabox.width)), round(float(pg.mediabox.height))))
            res = pg.get("/Resources") or {}
            res = res.get_object() if hasattr(res, "get_object") else res
            fd = res.get("/Font")
            if fd:
                fd = fd.get_object()
                for k in fd:
                    bf = str(fd[k].get_object().get("/BaseFont", ""))
                    fonts.add(re.sub(r"^[A-Z]{6}\+", "", bf).split("-")[0].lstrip("/"))
            xo = res.get("/XObject")
            if xo:
                xo = xo.get_object()
                n_img += sum(1 for k in xo if str(xo[k].get_object().get("/Subtype")) == "/Image")
            if (pg.extract_text() or "").strip():
                n_text += 1
        except Exception:
            continue
    det.update(distinct_fonts=len(fonts), images=n_img, text_pages=n_text)
    if len(fonts) > 5:
        pts.append((8, f"{len(fonts)} different font families are used; edited text often introduces mismatched fonts."))
    if len(sizes) > 1:
        pts.append((5, "Pages have different sizes (pages may come from different sources)."))
    if n_text == 0 and n_img > 0:
        pts.append((0, "Scanned document (no text layer). Edits are visible only at pixel level: check the page images separately."))
    if b"/Sig" in data and b"/ByteRange" in data:
        det["digital_signature"] = "present (validate it with a PKI/PDF signature validator; this tool does not)"
    res = _finish(pts, det)
    res["limits"] = "Metadata and structure checks. Pixel-level forgery in scanned pages is not covered."
    return res


# ----------------------------------------------------------------------------
# MODULE 2 - Privacy audit
# ----------------------------------------------------------------------------
LEVELS = {"Critical": 3, "High": 2, "Medium": 1}
INV = {v: k for k, v in LEVELS.items()}
COLUMN_HINTS = [
    (r"pass(word|wd)?(_?hash)?$|^pwd|secret|token|api[_ ]?key|(^|[_ ])pin$", "Password / secret", "Critical"),
    (r"(^|[_ ])nin($|[_ ])|national[_ ]?id|(^|[_ ])nid($|[_ ])", "National ID (NIN)", "Critical"),
    (r"passport", "Passport", "Critical"),
    (r"(card|cvv|cvc)", "Payment card", "Critical"),
    (r"diagnos|(^|[_ ])hiv|health|medical|disease|prescription|disab", "Health data", "Critical"),
    (r"biometric|fingerprint|photo|selfie|face", "Biometric / photo", "Critical"),
    (r"phone|mobile|msisdn|(^|[_ ])tel(ephone)?($|[_ ])|contact", "Phone number", "High"),
    (r"e[_ ]?-?mail", "Email address", "High"),
    (r"account|iban|momo|mobile[_ ]?money|wallet", "Financial account", "High"),
    (r"salary|income|loan|balance|debt", "Financial information", "High"),
    (r"gender|(^|[_ ])sex($|[_ ])|tribe|religion|ethnic|marital|political", "Sensitive demographic", "High"),
    (r"(^|[_ ])(full|first|last|sur|given|middle)?[_ ]?name($|[_ ])|^name|fullname|surname", "Person name", "Medium"),
    (r"dob|birth|(^|[_ ])age$", "Date of birth / age", "Medium"),
    (r"address|village|parish|district|location|gps|(^|[_ ])(lat|lon|lng)", "Location / address", "Medium"),
]
HASH_PATS = [
    (re.compile(r"^\$2[aby]\$\d{2}\$.{53}$"), "bcrypt (strong hash)", "High"),
    (re.compile(r"^\$argon2"), "argon2 (strong hash)", "High"),
    (re.compile(r"^[a-f0-9]{32}$", re.I), "MD5 hash (weak, crackable)", "Critical"),
    (re.compile(r"^[a-f0-9]{40}$", re.I), "SHA-1 hash (weak, crackable)", "Critical"),
    (re.compile(r"^[a-f0-9]{64}$", re.I), "unsalted SHA-256 hash (weak for passwords)", "Critical"),
]
DEFAULT_ROLE_CAP = {"dpo": 3, "security": 3, "compliance": 3, "loan_officer": 2, "customer_service": 2, "teller": 2,
                    "hr": 2, "admin": 2, "analyst": 1, "developer": 1, "intern": 0}
GENERIC_USERS = {"admin", "root", "test", "guest", "shared", "user", "user1", "temp", "default", "sa"}


def parse_csv(text: str, max_rows=50000):
    rd = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    rows = []
    for i, r in enumerate(rd):
        if i >= max_rows:
            break
        rows.append({(k or "").strip(): (v or "") for k, v in r.items()})
    return rows


def scan_rows(rows):
    if not rows:
        return []
    n = len(rows)
    out = []
    for col in rows[0].keys():
        vals = [str(r.get(col, "")).strip() for r in rows]
        vals = [v for v in vals if v]
        if not vals:
            continue
        cname, found = col.lower().strip(), {}

        def add(cat, lvl, how, cnt, ex):
            cur = found.get(cat)
            if cur is None or cnt > cur["matches"]:
                found[cat] = {"column": col, "category": cat, "level": lvl, "detection": how, "matches": cnt,
                              "pct": round(100 * cnt / n, 1), "example": mask(ex) if ex else ""}
        em = [v for v in vals if RE_EMAIL.search(v)]
        if em:
            add("Email address", "High", "values", len(em), em[0])
        ph = [v for v in vals if RE_UG_PHONE.search(norm_phone_text(v))]
        if ph:
            add("Phone number", "High", "values", len(ph), ph[0])
        nn = [v for v in vals if RE_NIN.search(v)]
        if nn:
            add("National ID (NIN)", "Critical", "values", len(nn), nn[0])
        cards = [v for v in vals if RE_CARD.search(v) and any(luhn_ok(m.group(0)) for m in RE_CARD.finditer(v))]
        if cards:
            add("Payment card number", "Critical", "values (Luhn-valid)", len(cards), cards[0])
        for pat, cat, lvl in COLUMN_HINTS:
            if re.search(pat, cname):
                if cat == "Password / secret":
                    sample = vals[:500]
                    kind, hashed = None, 0
                    for rx, label, lv in HASH_PATS:
                        k_ = sum(1 for v in sample if rx.match(v))
                        if k_ and k_ >= hashed:
                            kind, hashed = (label, lv), k_
                    plain = len(sample) - sum(1 for v in sample if any(rx.match(v) for rx, _, _ in HASH_PATS))
                    if kind:
                        add(f"Password column: {kind[0]}", kind[1], "column name + value format", len(vals), vals[0])
                    if plain / len(sample) > 0.05:
                        ex = next(v for v in sample if not any(rx.match(v) for rx, _, _ in HASH_PATS))
                        add("Password column stored in PLAIN TEXT", "Critical", "column name + value format",
                            round(len(vals) * plain / len(sample)), ex)
                elif cat not in found:
                    add(cat, lvl, "column name (verify)", len(vals), vals[0])
                break
        out.extend(found.values())
    out.sort(key=lambda r: (-LEVELS[r["level"]], -r["matches"]))
    return out


def analyze_permissions(perm_rows, findings, role_cap=None):
    role_cap = {k.lower(): int(v) for k, v in (role_cap or DEFAULT_ROLE_CAP).items()}
    if not perm_rows:
        return []
    norm = []
    for r in perm_rows:
        d = {k.strip().lower(): v for k, v in r.items()}
        for src, dst in (("column", "resource"), ("table", "resource"), ("access", "permission"), ("privilege", "permission"),
                         ("username", "user"), ("account", "user")):
            if src in d and dst not in d:
                d[dst] = d[src]
        norm.append(d)
    for need in ("user", "role", "resource", "permission"):
        if need not in norm[0]:
            raise ValueError(f"Permissions file needs columns: user, role, resource (column), permission. Missing '{need}'.")
    lvl_of = {}
    for f in findings:
        k = f["column"].lower()
        lvl_of[k] = max(lvl_of.get(k, 0), LEVELS[f["level"]])
    today, issues = dt.datetime.now(), []
    for r in norm:
        user, role = str(r["user"]), str(r["role"]).lower().strip()
        res, perm = str(r["resource"]).strip(), str(r["permission"]).lower().strip()
        cap = role_cap.get(role, 1)
        wild = res in ("*", "all")
        targets = list(lvl_of) if wild else [res.split(".")[-1].lower()]
        if wild and lvl_of:
            over = [t for t in targets if lvl_of[t] > cap]
            issues.append((user, role, res, perm, "Wildcard access to ALL columns incl. sensitive data" +
                           (f"; role '{role}' should not need: {', '.join(over)}" if over else ""), max(lvl_of.values()),
                           "Replace wildcard with column-level grants."))
            targets = []
        for t in targets:
            lv = lvl_of.get(t)
            if not lv:
                continue
            if lv > cap:
                issues.append((user, role, t, perm, f"Role '{role}' should not need {INV[lv]} data ({t})", lv,
                               f"Remove access or mask the column for role '{role}'."))
            if perm in ("write", "delete", "all", "export", "admin", "update") and lv >= 2 and role not in ("dpo", "security"):
                issues.append((user, role, t, perm, f"'{perm}' permission on {INV[lv]} data", lv,
                               "Limit write/export to a small approved group; log every export."))
        if user.lower() in GENERIC_USERS or re.fullmatch(r"(user|test|temp)\d*", user.lower()):
            issues.append((user, role, res, perm, "Shared / generic account has data access", 2,
                           "Use named accounts so every access can be attributed."))
        la = r.get("last_access")
        if la:
            try:
                if (today - dt.datetime.fromisoformat(str(la)[:19])).days > 90:
                    issues.append((user, role, res, perm, "Dormant account (no access for 90+ days) still has access", 2,
                                   "Disable dormant accounts."))
            except Exception:
                pass
    seen, out = set(), []
    for u, ro, re_, pe, iss, sev, rec in sorted(issues, key=lambda x: -x[5]):
        key = (u, ro, re_, pe, iss)
        if key not in seen:
            seen.add(key)
            out.append({"user": u, "role": ro, "resource": re_, "permission": pe, "issue": iss, "severity": INV[sev], "recommendation": rec})
    return out


RECOMMEND = {
    "Password": "Never store plain-text passwords. Use bcrypt/argon2 with salt; force a reset for exposed accounts.",
    "National ID": "Minimise NIN collection; encrypt at rest; restrict to verification staff; do not keep it in spreadsheets or email.",
    "Payment card": "Remove card numbers from this dataset (PCI-DSS). Keep tokens only.",
    "Health": "Health data is special personal data: encrypt, restrict, document the lawful basis.",
    "Phone": "Mask in non-operational views; limit export; keep consent records for marketing.",
    "Email": "Mask in non-operational views; restrict bulk export.",
}


def _table(rows, cols):
    if not rows:
        return ""
    head = "".join(f"<th>{escape(c)}</th>" for c in cols)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(r.get(c, '')))}</td>" for c in cols) + "</tr>" for r in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def privacy_report_html(filename, n_rows, n_cols, findings, perm_issues, org="Your Organisation"):
    cnt = Counter(f["level"] for f in findings)
    overall = "HIGH" if cnt["Critical"] else ("MEDIUM" if cnt["High"] else ("LOW" if cnt["Medium"] else "MINIMAL"))
    recs = []
    for cat in dict.fromkeys(f["category"] for f in findings):
        txt = next((t for k, t in RECOMMEND.items() if k.lower() in cat.lower()),
                   "Apply data minimisation: keep only what you need, restrict by role, and log access.")
        recs.append(f"<li><b>{escape(cat)}:</b> {escape(txt)}</li>")
    f_html = _table(findings, ["column", "category", "level", "detection", "matches", "pct", "example"]) or "<p>No personal data detected.</p>"
    if perm_issues is None:
        p_html = "<p>No permissions file supplied: access review not performed.</p>"
    else:
        p_html = _table(perm_issues, ["user", "role", "resource", "permission", "issue", "severity", "recommendation"]) or \
            "<p>No permission issues found against the supplied role policy.</p>"
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Privacy Report</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;max-width:960px;margin:30px auto;color:#222}}table{{border-collapse:collapse;width:100%;font-size:13px}}
th,td{{border:1px solid #ddd;padding:6px;text-align:left}}th{{background:#0b3d2e;color:#fff}}.box{{background:#f3f7f5;padding:12px;border-radius:8px}}</style></head><body>
<h1>Privacy Audit Report</h1><p><b>Organisation:</b> {escape(org)}<br><b>Dataset:</b> {escape(filename)} ({n_rows:,} rows, {n_cols} columns)<br><b>Generated:</b> {now_s()}</p>
<div class="box"><b>Overall exposure: {overall}</b> &nbsp; Critical: {cnt['Critical']} &nbsp; High: {cnt['High']} &nbsp; Medium: {cnt['Medium']}</div>
<h2>1. Where personal data exists</h2>{f_html}<h2>2. Who has excessive access</h2>{p_html}
<h2>3. Recommended actions</h2><ul>{''.join(recs) or '<li>No action required.</li>'}</ul>
<h2>4. Notes</h2><p>Detection uses column names and value patterns (Uganda phone formats, NIN-like format, e-mail, Luhn card numbers, password storage format).
NIN detection checks FORMAT only. Review results against the Data Protection and Privacy Act, 2019 (Uganda) and guidance from the Personal Data Protection Office.
This report is a technical screening, not legal advice.</p></body></html>"""


def sample_customers_csv(n=150):
    r = random.Random(7)
    first = ["Grace", "Peter", "Sarah", "Brian", "Joan", "Moses", "Esther", "David", "Ruth", "Samuel"]
    last = ["Nakato", "Okello", "Atim", "Mugisha", "Namukasa", "Kato", "Akello", "Tumwine", "Nabirye", "Ochieng"]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["customer_id", "full_name", "phone", "email", "nin", "password", "district", "loan_balance"])
    for i in range(n):
        pw = hashlib.md5(f"pw{i}".encode()).hexdigest() if i % 3 else f"pass{i}word"
        w.writerow([f"C{1000 + i}", f"{r.choice(first)} {r.choice(last)}", f"07{r.randint(0, 9)}{r.randint(10000000, 99999999)}",
                    f"user{i}@example.co.ug", f"CM{r.randint(10000000, 99999999)}{r.choice(['ABCD', 'WXYZ', 'KLMN'])}", pw,
                    r.choice(["Mbarara", "Kampala", "Gulu", "Mbale"]), r.randint(100000, 5000000)])
    return out.getvalue()


SAMPLE_PERMS_CSV = """user,role,resource,permission,last_access
jnakato,loan_officer,phone,read,2026-11-20
jnakato,loan_officer,nin,read,2026-11-20
intern1,intern,full_name,read,2026-08-01
admin,admin,*,all,2026-12-01
tokello,analyst,password,read,2026-12-02
sarah_dpo,dpo,nin,read,2026-12-05
dev_ben,developer,email,export,2026-12-01
old_hr,hr,phone,read,2026-02-10
"""


# ----------------------------------------------------------------------------
# MODULE 3 - Reliable agent (human approval, audit, rollback)
# ----------------------------------------------------------------------------
INTENT_KW = {
    "Loan Inquiry": ["loan", "borrow", "credit", "interest rate", "repayment", "disburse", "lend"],
    "Payment Issue": ["payment", "paid", "deposit", "transaction", "refund", "mobile money", "receipt", "transfer"],
    "Complaint": ["complain", "unhappy", "poor service", "delay", "not satisfied", "disappointed", "unacceptable"],
    "Account Request": ["account", "statement", "transcript", "certificate", "letter", "update my", "records"],
}
FRAUD_PATTERNS = [
    r"change (?:of )?(?:my |our |the )?(?:bank )?account (?:number|details)", r"new (?:bank )?account details",
    r"urgent(?:ly)? (?:transfer|payment|send)", r"gift ?cards?", r"(?:send|share|give) (?:me )?(?:your |the )?(?:otp|pin|password)",
    r"do not (?:tell|inform|call)", r"keep this (?:confidential|secret)", r"verify your account.*link",
]
STATUS_FOR = {"Loan Inquiry": "Follow-up required", "Payment Issue": "Payment under verification",
              "Complaint": "Complaint logged", "Account Request": "Request pending"}
ALLOWED_FIELDS = {"status", "notes"}
MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
SEED_RECORDS = [("LN-1001", "Nakato Grace", "Under review"), ("LN-1002", "Okello Peter", "Approved"),
                ("LN-1003", "Mugisha Brian", "Awaiting documents"), ("PAY-2001", "Atim Sarah", "Payment pending")]


def ensure_seed():
    s = get_store()
    if not s.select("records", limit=1):
        for ref, name, st in SEED_RECORDS:
            s.insert("records", {"ref": ref, "name": name, "status": st, "notes": ""})


def extract_email(text):
    t = text.strip()
    subj = re.search(r"^\s*subject:\s*(.+)$", t, flags=re.I | re.M)
    frm = re.search(r"^\s*from:\s*(.+)$", t, flags=re.I | re.M)
    sender, sender_name = "", ""
    if frm:
        m = RE_EMAIL.search(frm.group(1))
        sender = m.group(0) if m else ""
        sender_name = re.sub(r"[<>\"]|" + re.escape(sender), "", frm.group(1)).strip()
    if not sender:
        m = RE_EMAIL.search(t)
        sender = m.group(0) if m else ""
    body = re.sub(r"^\s*(from|to|cc|date|subject):.*$", "", t, flags=re.I | re.M).strip()
    low = t.lower()
    scores = {k: sum(low.count(w) for w in v) for k, v in INTENT_KW.items()}
    best = max(scores, key=scores.get)
    sents = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", body))
    return {"subject": subj.group(1).strip() if subj else "(no subject)", "sender": sender, "sender_name": sender_name,
            "intent": best if scores[best] > 0 else "Other", "refs": sorted(set(re.findall(r"\b[A-Z]{2,4}-\d{3,8}\b", t))),
            "amounts": re.findall(r"(?:UGX|USh|Shs\.?)\s?[\d,]+(?:\.\d+)?|\b[\d,]{4,}\s?(?:UGX|shillings)\b", t, flags=re.I),
            "dates": [d.strip() for d in re.findall(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{MONTHS})[a-z]*\.?\s*\d{{0,4}}\b|\b\d{{4}}-\d{{2}}-\d{{2}}\b", t, flags=re.I)],
            "has_phone": bool(RE_UG_PHONE.search(norm_phone_text(t))), "has_nin": bool(RE_NIN.search(t)),
            "fraud_flags": [p for p in FRAUD_PATTERNS if re.search(p, low)], "urgent": bool(re.search(r"urgent|asap|immediately", low)),
            "summary": " ".join(sents[:2])[:400]}


def draft_reply(ex):
    name = ex["sender_name"].split()[0] if ex["sender_name"] else "Sir/Madam"
    ref = f" (ref {ex['refs'][0]})" if ex["refs"] else ""
    core = {
        "Loan Inquiry": "Thank you for your loan inquiry. A loan officer will review your request and contact you within 2 working days with the requirements.",
        "Payment Issue": "Thank you for reporting your payment issue. We are verifying the transaction and will confirm the outcome within 2 working days.",
        "Complaint": "We are sorry for the inconvenience. Your complaint has been logged and a supervisor will respond within 2 working days.",
        "Account Request": "Thank you for your request. We have received it and will process it after verifying your identity.",
    }.get(ex["intent"], "Thank you for your message. A team member will review it and respond shortly.")
    return f"Dear {name},\n\n{core}{ref}\n\nFor your security, we will never ask you for your PIN or password.\n\nKind regards,\nCustomer Service"


def agent_read(text):
    ex, engine, cost = extract_email(text), "rules", 0.0
    if gemini_key():
        try:
            prompt = ('Extract information from this email. Reply with JSON only: {"intent": one of ["Loan Inquiry","Payment Issue",'
                      '"Complaint","Account Request","Other"], "summary": "max 2 sentences", "reply_draft": "polite short reply, '
                      'no personal data repeated, never promise outcomes"}.\n\nEMAIL:\n' + redact_pii(text)[:6000])
            out, cost = gemini(prompt, json_mode=True)
            j = parse_json_loose(out) or {}
            if j.get("intent") in list(INTENT_KW) + ["Other"]:
                ex["intent"] = j["intent"]
            if isinstance(j.get("summary"), str):
                ex["summary"] = j["summary"][:400]
            if isinstance(j.get("reply_draft"), str) and j["reply_draft"].strip():
                ex["llm_reply"] = j["reply_draft"].strip()
            engine = "rules + " + gemini_model()
        except RuntimeError as e:
            engine = "rules (LLM unavailable: " + str(e)[:80] + ")"
    return ex, engine, cost


def propose_actions(ex, source):
    """Creates PENDING actions only. Nothing is executed here."""
    s, ids = get_store(), []
    warn = ""
    if ex["fraud_flags"]:
        warn = "Possible fraud / business-email-compromise pattern. Verify the sender by phone before any action."
    if ex.get("has_nin") or ex.get("has_phone"):
        warn += " Email contains personal identifiers: they were NOT copied into the draft."
    warn = warn.strip()

    def add(typ, payload):
        ids.append(s.insert("actions", {"ts": now_s(), "source": source, "type": typ, "payload": json.dumps(payload),
                                        "status": "pending", "warning": warn})["id"])
    if ex["sender"]:
        add("reply_email", {"to": ex["sender"], "subject": "Re: " + ex["subject"], "body": redact_pii(ex.get("llm_reply") or draft_reply(ex))})
    status = STATUS_FOR.get(ex["intent"])
    if status:
        for ref in ex["refs"]:
            if s.select("records", {"ref": ref}, limit=1):
                add("update_record", {"ref": ref, "field": "status", "value": status})
    add("create_task", {"title": f"Review {ex['intent']} from {ex['sender'] or 'unknown'}" + (f" ({', '.join(ex['refs'])})" if ex["refs"] else ""),
                        "due": (dt.date.today() + dt.timedelta(days=2)).isoformat()})
    for i in ids:
        audit("agent", "agent", "proposed", f"action #{i} proposed from {source}", "pending")
    return ids


def _get_action(aid):
    rows = get_store().select("actions", {"id": aid}, limit=1)
    return rows[0] if rows else None


def exec_action(aid, approver, override=None):
    if not str(approver).strip():
        raise ValueError("Approver name is required.")
    s, a = get_store(), _get_action(aid)
    if not a:
        raise ValueError("Action not found.")
    if a["status"] != "pending":
        raise ValueError(f"Action is already {a['status']}.")
    payload = json.loads(a["payload"])
    if override:
        payload.update({k: v for k, v in override.items() if k in payload})
    if a["type"] == "reply_email":
        undo = {"outbox_id": s.insert("outbox", {"ts": now_s(), "to_addr": payload["to"], "subject": payload["subject"],
                                                 "body": payload["body"], "status": "sent (simulated)"})["id"]}
    elif a["type"] == "update_record":
        if payload["field"] not in ALLOWED_FIELDS:
            raise ValueError("Field not allowed.")
        old = s.select("records", {"ref": payload["ref"]}, limit=1)
        if not old:
            raise ValueError("Record not found.")
        s.update("records", {"ref": payload["ref"]}, {payload["field"]: payload["value"]})
        undo = {"ref": payload["ref"], "field": payload["field"], "old": old[0][payload["field"]], "new": payload["value"]}
    elif a["type"] == "create_task":
        undo = {"task_id": s.insert("tasks", {"ts": now_s(), "title": payload["title"], "due": payload["due"], "status": "open"})["id"]}
    else:
        raise ValueError("Unknown action type.")
    s.update("actions", {"id": aid}, {"status": "executed", "payload": json.dumps(payload), "undo": json.dumps(undo),
                                      "decided_by": approver, "decided_ts": now_s()})
    audit("agent", approver, "approved+executed", f"#{aid} {a['type']} {json.dumps(payload)[:300]}")
    return "Executed."


def reject_action(aid, approver):
    if not str(approver).strip():
        raise ValueError("Approver name is required.")
    a = _get_action(aid)
    if not a or a["status"] != "pending":
        raise ValueError("Action is not pending.")
    get_store().update("actions", {"id": aid}, {"status": "rejected", "decided_by": approver, "decided_ts": now_s()})
    audit("agent", approver, "rejected", f"#{aid}")
    return "Rejected."


def rollback_action(aid, who):
    if not str(who).strip():
        raise ValueError("Your name is required.")
    s, a = get_store(), _get_action(aid)
    if not a or a["status"] != "executed":
        raise ValueError("Only executed actions can be rolled back.")
    u, msg = json.loads(a["undo"] or "{}"), "Rolled back."
    if a["type"] == "reply_email":
        s.update("outbox", {"id": u["outbox_id"]}, {"status": "recalled (simulated)"})
        msg = "Marked as recalled. NOTE: a real e-mail that was already delivered cannot be un-sent."
    elif a["type"] == "update_record":
        cur = s.select("records", {"ref": u["ref"]}, limit=1)
        s.update("records", {"ref": u["ref"]}, {u["field"]: u["old"]})
        if cur and cur[0][u["field"]] != u["new"]:
            msg = "Rolled back (note: the record had been changed again since this action)."
    elif a["type"] == "create_task":
        s.update("tasks", {"id": u["task_id"]}, {"status": "cancelled"})
    s.update("actions", {"id": aid}, {"status": "rolled_back"})
    audit("agent", who, "rolled_back", f"#{aid} {a['type']}")
    return msg


# ----------------------------------------------------------------------------
# MODULE 4 - Hallucination-free document assistant
# ----------------------------------------------------------------------------
STOP = set("a an the of to in on for and or is are was were be been being by with as at from that this it its if then than which "
           "who whom what when where how do does did can could should would may might shall will not no any all each per into about "
           "under over between within i me my we our you your there their they them also such tell say required require needed need "
           "much many please".split())
NOT_FOUND = "Not found in document"
COVERAGE_MIN = 0.6


def _stem(w):
    if w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    else:
        for suf in ("ing", "edly", "ed", "ly", "es", "s"):
            if w.endswith(suf) and len(w) - len(suf) >= 3:
                w = w[: -len(suf)]
                break
    return w[:6]


def _terms(text):
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


def norm_text(s):
    s = re.sub(r"(\w)-\n(\w)", r"\1\2", s)
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", s).strip()


def extract_pdf_pages(data):
    from pypdf import PdfReader
    try:
        rd = PdfReader(io.BytesIO(data))
        return [norm_text(p.extract_text() or "") for p in rd.pages]
    except Exception as e:
        raise ValueError(f"Could not read PDF: {e}")


class DocIndex:
    def __init__(self, pages):
        self.pages, self.passages = pages, []
        for pi, txt in enumerate(pages, start=1):
            sents = [x for x in re.split(r"(?<=[.!?;:])\s+(?=[A-Z0-9(\"'])", txt) if len(x.strip()) > 15]
            for i in range(len(sents)):
                for span in (1, 2, 3):
                    if i + span <= len(sents):
                        chunk = " ".join(sents[i:i + span])
                        if len(chunk) <= 700 and chunk in txt:
                            self.passages.append({"page": pi, "text": chunk, "terms": Counter(_terms(chunk))})
        self.N = max(1, len(self.passages))
        self.df = Counter()
        for p in self.passages:
            self.df.update(p["terms"].keys())
        self.avgdl = sum(sum(p["terms"].values()) for p in self.passages) / self.N or 1

    def idf(self, t):
        d = self.df.get(t, 0)
        return math.log(1 + (self.N - d + 0.5) / (d + 0.5))

    def score(self, qt, p):
        dl, s = sum(p["terms"].values()), 0.0
        for t in set(qt):
            f = p["terms"].get(t, 0)
            if f:
                s += self.idf(t) * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * dl / self.avgdl))
        return s

    def coverage(self, qt, p):
        uq = set(qt)
        tot = sum(self.idf(t) for t in uq)
        return sum(self.idf(t) for t in uq if t in p["terms"]) / tot if tot else 0.0

    def search(self, question, k=5):
        qt = _terms(question)
        if not qt:
            return []
        scored = []
        for p in self.passages:
            cov = self.coverage(qt, p)
            if cov > 0:
                scored.append((self.score(qt, p) * (0.4 + cov), cov, p))
        scored.sort(key=lambda x: -x[0])
        out, seen = [], set()
        for sc, cov, p in scored:
            key = (p["page"], p["text"][:60])
            if key in seen:
                continue
            seen.add(key)
            out.append({"page": p["page"], "quote": p["text"], "score": round(sc, 2), "coverage": round(cov, 2)})
            if len(out) >= k:
                break
        return out


def verify_citation(quote, page, pages):
    if not quote or not isinstance(page, int) or not 1 <= page <= len(pages):
        return False
    return norm_text(quote).lower() in pages[page - 1].lower()


_index_cache = {}


def get_index(doc_id):
    if doc_id in _index_cache:
        return _index_cache[doc_id]
    rows = get_store().select("documents", {"id": doc_id}, limit=1)
    if not rows:
        raise ValueError("Document not found. Upload it again.")
    _index_cache[doc_id] = (DocIndex(rows[0]["pages"]), rows[0]["name"])
    if len(_index_cache) > 5:
        _index_cache.pop(next(iter(_index_cache)))
    return _index_cache[doc_id]


def ask_document(index, question, mode="extractive"):
    t0 = time.time()
    cands = index.search(question, k=5)
    res = {"question": question, "answer": NOT_FOUND, "citations": [], "citation_check": "n/a", "mode": mode, "cost": 0.0,
           "blocked_hallucination": False}
    if not cands or cands[0]["coverage"] < COVERAGE_MIN:
        res["latency_ms"] = (time.time() - t0) * 1000
        return res
    if mode == "gemini" and gemini_key():
        ctx = "\n\n".join(f"[PAGE {c['page']}] {c['quote']}" for c in cands)
        prompt = ('Answer the QUESTION using ONLY the CONTEXT. Reply JSON only: {"found": true/false, "answer": "short answer", '
                  '"page": <int>, "quote": "an EXACT verbatim sentence copied from the context that supports the answer"}. '
                  'If the context does not answer the question, return {"found": false}.\n\n'
                  f"QUESTION: {question}\n\nCONTEXT:\n{ctx}")
        try:
            out, cost = gemini(prompt, json_mode=True)
            res["cost"] = cost
            j = parse_json_loose(out) or {}
            if j.get("found"):
                page, quote, ans = j.get("page"), j.get("quote", ""), str(j.get("answer", ""))
                if verify_citation(quote, page, index.pages) and all(n in quote for n in re.findall(r"\d[\d,.]*", ans)):
                    res.update(answer=ans, citations=[{"page": page, "quote": quote}], citation_check="PASS")
                else:
                    res.update(answer=NOT_FOUND, blocked_hallucination=True,
                               citation_check="FAIL (answer blocked: quote not found verbatim on cited page)")
            res["latency_ms"] = (time.time() - t0) * 1000
            return res
        except RuntimeError as e:
            res["error"] = str(e)
    best = cands[0]
    cites = [{"page": best["page"], "quote": best["quote"]}]
    for c in cands[1:]:
        if c["coverage"] >= COVERAGE_MIN and c["page"] != best["page"] and len(cites) < 3:
            cites.append({"page": c["page"], "quote": c["quote"]})
    if all(verify_citation(c["quote"], c["page"], index.pages) for c in cites):
        res.update(answer="The document says: " + best["quote"], citations=cites, citation_check="PASS")
    else:
        res.update(answer=NOT_FOUND, citation_check="FAIL", blocked_hallucination=True)
    res["latency_ms"] = (time.time() - t0) * 1000
    return res


# ----------------------------------------------------------------------------
# MODULE 5 - Luganda assistant
# ----------------------------------------------------------------------------
INTENTS = ["Loan Inquiry", "Payment Issue", "Complaint", "Account Inquiry", "Savings & Deposits", "Fraud Report", "Other"]
# Starter phrases drafted by an AI assistant: a native Luganda speaker MUST review them.
SEED = [
    ("njagala okusaba looni", "Loan Inquiry"), ("nsaba okuwola ssente", "Loan Inquiry"),
    ("looni eno amagoba gaayo ga mmeka", "Loan Inquiry"), ("I want to apply for a loan nga nnina business", "Loan Inquiry"),
    ("nneetaaga looni ya ssente", "Loan Inquiry"), ("what is the interest rate ku looni", "Loan Inquiry"),
    ("nasasudde ssente naye tezirabika", "Payment Issue"), ("nsasudde mobile money naye sifunye risiiti", "Payment Issue"),
    ("my payment tegenze nga nasasudde jjo", "Payment Issue"), ("ssente zange zaggwa mu transaction naye tezaalaga", "Payment Issue"),
    ("okusasula tekikola", "Payment Issue"), ("I paid but sinnafuna confirmation", "Payment Issue"),
    ("nneemulugunya ku buweereza obubi", "Complaint"), ("ekizibu kino tekirongooseddwa", "Complaint"),
    ("I am not happy nnyo n'obuweereza bwammwe", "Complaint"), ("mwatwala ebbanga ddene nnyo tekisaana", "Complaint"),
    ("complaint yange tebagisobola obuzibu bwakyaliwo", "Complaint"), ("omukozi wammwe yali mukambwe", "Complaint"),
    ("njagala okumanya ssente ze nnina ku akawunti", "Account Inquiry"), ("what is my account balance nnyamba", "Account Inquiry"),
    ("nsaba statement y'akawunti yange", "Account Inquiry"), ("njagala okuggulawo akawunti empya", "Account Inquiry"),
    ("nnyamba okumanya balance yange", "Account Inquiry"),
    ("njagala okutereka ssente", "Savings & Deposits"), ("nsaba okuteeka ssente ku akawunti yange", "Savings & Deposits"),
    ("I want to save buli mwezi nga nteeka ssente", "Savings & Deposits"), ("amagoba ga savings gali mmeka", "Savings & Deposits"),
    ("omuntu yabba ssente zange ku mobile money", "Fraud Report"), ("someone called me nga asaba PIN yange", "Fraud Report"),
    ("simu yange yabbibwa n'akawunti yange", "Fraud Report"), ("ssente zaggyibwako awatali nze kuzikkiriza", "Fraud Report"),
    ("this looks like fraud ssente zange zibbiddwa", "Fraud Report"),
    ("oli otya", "Other"), ("webale nnyo", "Other"), ("good morning nsaba obuyambi", "Other"), ("ssaawa mmeka muggulawo", "Other"),
]
LUGANDA_WORDS = set("""ssente okusasula nasasudde nsasudde okuwola ebbanja nnyamba nsaba webale osobola nneetaaga akawunti
okwemulugunya nneemulugunya tekikola ekizibu obuzibu nkyali tebinnaba leero jjo nkya omukozi omuwendo amagoba okutereka
okuggyayo okuteeka kiki lwaki nnina sirina zange yange wange gwange nga naye nnyo oli otya njagala okusaba looni mwezi
buli mu ku era oba tezirabika tegenze sifunye sinnafuna risiiti obuweereza bwammwe mwatwala ebbanga ddene
okumanya ssimu yabba yabbibwa zaggyibwako awatali kuzikkiriza ssaawa muggulawo empya okuggulawo ne n'obuweereza obubi
tekirongooseddwa bwakyaliwo mukambwe wammwe buyambi obuyambi""".split())
EN_WORDS = set("""i want to the a an loan interest rate payment paid but not happy account balance my is what how can you please
help me save money statement apply for business transaction confirmation complaint someone called asking pin phone
fraud looks like this that and of in on morning good thank thanks""".split())


def tok(text):
    return re.findall(r"[a-zA-Z']+", text.lower().replace("’", "'"))


def language_mix(text):
    t = tok(text)
    lg = sum(1 for w in t if w in LUGANDA_WORDS or w.strip("'") in LUGANDA_WORDS)
    en = sum(1 for w in t if w in EN_WORDS)
    kind = "Code-switched (Luganda + English)" if lg and en else ("Luganda" if lg else ("English" if en else "Unknown"))
    return {"luganda_words": lg, "english_words": en, "language": kind}


def classify_intent(text):
    corr = get_store().select("corrections")
    data = list(SEED)
    for c in corr:
        data.extend([(c["text"], c["label"])] * 3)  # human corrections weigh more
    counts, priors, vocab = {k: Counter() for k in INTENTS}, Counter(), set()
    for t, lab in data:
        if lab in counts:
            priors[lab] += 1
            for w in tok(t):
                counts[lab][w] += 1
                vocab.add(w)
    V, total, words, logp = len(vocab) + 1, sum(priors.values()), tok(text), {}
    for k in INTENTS:
        nk = sum(counts[k].values())
        lp = math.log((priors[k] + 1) / (total + len(INTENTS)))
        for w in words:
            lp += math.log((counts[k][w] + 0.5) / (nk + 0.5 * V))
        logp[k] = lp
    m = max(logp.values())
    ex = {k: math.exp(v - m) for k, v in logp.items()}
    z = sum(ex.values())
    probs = sorted(((k, v / z) for k, v in ex.items()), key=lambda x: -x[1])
    known = sum(1 for w in words if w in vocab)
    conf = probs[0][1] * (0.5 + 0.5 * min(1, known / max(1, len(words))))
    n = len(corr)
    return {"intent": probs[0][0], "confidence": round(conf, 2), "top3": [[k, round(p, 2)] for k, p in probs[:3]],
            "needs_review": conf < 0.5, "language": language_mix(text),
            "model_version": "intent-v1 (seed)" if n == 0 else f"intent-v2 (seed + {n} corrections)"}


def transcribe(audio, mime):
    text, cost = gemini("Transcribe this audio exactly as spoken. The speaker may use Luganda, English, or mix both (code-switching). "
                        "Keep the words in the language spoken; do not translate. Output only the transcript.", audio=audio, mime=mime)
    return text.strip(), cost


# ----------------------------------------------------------------------------
# MODULE 6 - Evaluation
# ----------------------------------------------------------------------------
def _f1(a, b):
    ta, tb = Counter(re.findall(r"\w+", str(a).lower())), Counter(re.findall(r"\w+", str(b).lower()))
    common = sum((ta & tb).values())
    if not common:
        return 0.0
    p, r = common / sum(ta.values()), common / sum(tb.values())
    return 2 * p * r / (p + r)


def support_ratio(answer, context):
    a = [w for w in re.findall(r"\w+", str(answer).lower()) if w not in STOP]
    c = set(re.findall(r"\w+", str(context).lower()))
    return sum(1 for w in a if w in c) / len(a) if a else 1.0


def _num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def import_eval_rows(rows, module="external", default_version="model-v1"):
    n = 0
    for r in rows:
        d = {str(k).strip().lower(): v for k, v in r.items()}
        ans, exp = str(d.get("answer", "") or ""), str(d.get("expected", "") or "")
        cv = str(d.get("correct", "")).strip().lower()
        if cv in ("0", "1", "true", "false"):
            correct = 1 if cv in ("1", "true") else 0
        else:
            correct = int(_f1(ans, exp) >= 0.6) if exp.strip() else None
        hv = str(d.get("hallucinated", "")).strip().lower()
        if hv in ("0", "1", "true", "false"):
            hall = 1 if hv in ("1", "true") else 0
        else:
            ctx = d.get("context")
            hall = int(bool(ctx) and bool(ans.strip()) and support_ratio(ans, ctx) < 0.5)
        fv = str(d.get("failed", "")).strip().lower()
        failed = (1 if fv in ("1", "true") else 0) if fv in ("0", "1", "true", "false") else int(not ans.strip())
        err = str(d.get("error_type", "") or "")
        if not err and correct == 0:
            err = "hallucination" if hall else ("no answer" if failed else "wrong answer")
        log_eval(module, d.get("model_version") or default_version, d.get("question", ""), exp, ans, correct, hall,
                 _num(d.get("latency_ms")), _num(d.get("cost_usd")), failed, err)
        n += 1
    return n


def _pct(vals, p):
    if not vals:
        return 0
    v = sorted(vals)
    return v[min(len(v) - 1, int(math.ceil(p * len(v))) - 1)]


def eval_summary(module=None):
    where = {"module": module} if module and module != "All" else None
    rows = get_store().select("eval_logs", where, order="id.asc")
    by = defaultdict(list)
    for r in rows:
        by[r["model_version"]].append(r)
    k = []
    for mv, g in sorted(by.items()):
        graded = [r for r in g if r["correct"] is not None]
        n = len(g)
        lat = [r["latency_ms"] or 0 for r in g]
        k.append({"model_version": mv, "queries": n,
                  "accuracy_%": round(100 * sum(r["correct"] for r in graded) / len(graded), 1) if graded else None,
                  "hallucination_rate_%": round(100 * sum(r["hallucinated"] or 0 for r in g) / n, 1),
                  "failed_%": round(100 * sum(r["failed"] or 0 for r in g) / n, 1),
                  "avg_latency_ms": round(sum(lat) / n), "p95_latency_ms": round(_pct(lat, 0.95)),
                  "total_cost_usd": round(sum(r["cost_usd"] or 0 for r in g), 4),
                  "cost_per_query_usd": round(sum(r["cost_usd"] or 0 for r in g) / n, 5)})
    bad = [r for r in rows if r["correct"] == 0 or r["failed"] == 1 or r["hallucinated"] == 1]
    mist = Counter((r["model_version"], r["error_type"] or "unclassified") for r in bad)
    qs = Counter((r["model_version"], r["question"]) for r in bad if (r["question"] or "").strip())
    graded_all = [r for r in rows if r["correct"] is not None]
    return {
        "modules": sorted({r["module"] for r in get_store().select("eval_logs")}) if not where else None,
        "kpis": k,
        "totals": {"queries": len(rows),
                   "accuracy": round(100 * sum(r["correct"] for r in graded_all) / len(graded_all), 1) if graded_all else None,
                   "hallucination": round(100 * sum(r["hallucinated"] or 0 for r in rows) / len(rows), 1) if rows else 0,
                   "latency": round(sum(r["latency_ms"] or 0 for r in rows) / len(rows)) if rows else 0,
                   "cost": round(sum(r["cost_usd"] or 0 for r in rows), 4)},
        "mistakes": [{"model_version": a, "error_type": b, "count": c} for (a, b), c in mist.most_common(10)],
        "failing_questions": [{"model_version": a, "question": b, "times_failed": c} for (a, b), c in qs.most_common(15)],
        "latest_failed": [{k2: r[k2] for k2 in ("ts", "model_version", "question", "answer", "error_type")} for r in bad[-20:]],
    }


def seed_demo_eval():
    rng = random.Random(42)
    qs = ["What is the late fee?", "How do I reset my PIN?", "Loan eligibility?", "Branch hours?", "Refund policy?",
          "Mobile money limits?", "Account closure steps?", "Interest on savings?", "Report fraud?", "Update my NIN?"]
    for mv, acc, hal, lat, cost in (("support-bot-v1", 0.68, 0.14, 1400, 0.0021), ("support-bot-v2", 0.84, 0.05, 1050, 0.0017)):
        for i in range(60):
            ok = rng.random() < acc
            h = (not ok) and rng.random() < hal / (1 - acc)
            err = "" if ok else rng.choices(["hallucination", "wrong answer", "no answer", "outdated info"], [0.35, 0.3, 0.2, 0.15])[0]
            log_eval("demo", mv, qs[i % len(qs)], "", "", int(ok), int(h), max(200, rng.gauss(lat, 250)),
                     max(0, rng.gauss(cost, 0.0004)), int((not ok) and err == "no answer"), err)
