# Digital Trust & Trustworthy AI Platform for Uganda (Vercel + Supabase)

Static frontend (`public/index.html`) + one Python serverless function (`api/index.py`) + Supabase for data.
Positioned everywhere as RISK ASSESSMENT, never "100% real or fake".

## Deploy
1. **Supabase**: SQL Editor > paste and run `supabase_schema.sql`.
   Project Settings > API: copy the **Project URL** and the **service_role** key (secret: server only, never put it in the frontend).
2. **GitHub**: push this folder to a repo.
3. **Vercel**: Add New Project > import the repo > Framework Preset **Other** (no build command) > add Environment Variables:
   | Name | Value |
   |---|---|
   | `SUPABASE_URL` | your Project URL |
   | `SUPABASE_SERVICE_KEY` | the service_role key |
   | `APP_ACCESS_CODE` | a strong code you choose (the app refuses to run without it) |
   | `GEMINI_API_KEY` | optional: Luganda speech-to-text + LLM modes |
   | `GEMINI_MODEL` | optional, default `gemini-2.5-flash` |
4. Deploy, open the URL, enter the access code.

## Run locally
```
pip install numpy pillow pypdf
python dev_server.py        # http://localhost:3000, SQLite storage, no access code
```
Tests: `pip install requests reportlab` then `python tests/test_api.py`.

## API (for B2B customers)
`POST /api/index?r=media&name=file.jpg` (raw file bytes), `r=privacy/scan`, `r=doc/index`, `r=doc/ask` ...
Send header `X-Access-Code`. All routes are listed at the bottom of `api/index.py`.

## Limits to know
- Vercel rejects request bodies over ~4.5 MB: uploads are capped at 4.4 MB (client-side check + server 413).
- Audio: PCM WAV only (no ffmpeg on Vercel). MP3/M4A: only file-tag checks run.
- Uploaded PDFs are stored as extracted text in the `documents` table (can contain personal data): clear it regularly.
- One shared access code = one tenant. Before selling to several customers add per-customer API keys and a tenant_id column.
- Image splice detection is weak; no heuristic catches modern face-swaps or voice clones. Pair with liveness checks and call-backs.
- Luganda seed phrases were AI-drafted: have a native speaker review `SEED` and `LUGANDA_WORDS` in `api/_core.py`.
