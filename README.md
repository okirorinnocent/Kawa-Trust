# Kawa Trust

**Uganda Digital Trust Workspace**

A local Flask + SQLite demonstration with six modules. **Use synthetic data only. This is not production software, a forensic system, a compliance certification, or a verification API.** The default credentials are public, and the demo has no multi-tenant authorization, rate limiting, secure deployment, or production audit controls. Never deploy it publicly or upload customer data. Every report includes: “This is a risk assessment tool, not definitive proof. Human review required.”

## Run the Next.js front door

From the project root:

```bash
pnpm install
pnpm dev
```

Open `http://localhost:3000`. To connect the Next.js front door to the local Flask workspace, start Flask in another terminal and set `TRUST_PLATFORM_URL=http://127.0.0.1:5000` before starting Next.js:

```bash
# macOS/Linux
TRUST_PLATFORM_URL=http://127.0.0.1:5000 pnpm dev

# Windows PowerShell
$env:TRUST_PLATFORM_URL="http://127.0.0.1:5000"
pnpm dev
```

## Files

```
project/
├── server.py
├── requirements.txt
├── README.md
├── trust_modules/
│   ├── __init__.py
│   ├── screening.py
│   ├── privacy.py
│   ├── documents.py
│   └── language.py
├── templates/
│   ├── login.html
│   └── dashboard.html
├── static/
│   └── style.css
├── tests/
│   └── test_platform.py
└── instance/                Created on first run; local SQLite data (not committed)
```

The Next.js app is the Vercel front door. It proxies requests to the Flask workspace when `TRUST_PLATFORM_URL` is configured; without a connected backend, it shows the module guide and a clear connection status instead of a blank screen.

## Install and run on a laptop

1. Install Python 3.11 or newer. Download this project using the project menu or connect it to GitHub.
2. Open a terminal in the downloaded project folder.
3. Create a virtual environment: `python -m venv .venv`.
4. Activate it: macOS/Linux: `source .venv/bin/activate`; Windows PowerShell: `.venv\Scripts\Activate.ps1`.
5. Install dependencies: `pip install -r requirements.txt`.
6. Start: `python server.py`. Open `http://localhost:5000`. The development server binds to `127.0.0.1` and is intended for this laptop only.
7. Sign in with username `demo` and password `trust-demo-2026`. The session secret is randomly generated each run; restarting signs users out. To keep sessions across restarts, set your own long random `SECRET_KEY` in the environment. The credentials remain public demo credentials.

SQLite is initialized automatically under `instance/`. Stop the server with Ctrl+C. To reset all demo records, stop the server and delete `instance/trust_demo.sqlite3`. Changes are not backed up automatically.

Run the focused checks with `python -m unittest discover -s tests -v`.

## Vercel deployment

Vercel runs the Next.js front door, not this Flask server. To use the modules on a Vercel domain, deploy the Flask app separately on a private HTTPS-capable Python host, then set the Vercel environment variable `TRUST_PLATFORM_URL` to that backend's base URL and redeploy. Requests to the Vercel site will then be proxied to Flask. If this variable is missing, the Vercel page explains that the workspace is not connected and disables module links.

The included Flask server is for local demonstration only. Do not expose it publicly as-is: the credentials are shared demo credentials and it is not production hardened. Never use real customer data.

## Demonstration walkthrough

1. Open Overview. All evaluation figures are synthetic examples, not live bank metrics.
2. Media screening: upload a synthetic JPG, PNG, WEBP, WAV or PDF. Explain that the number is an unvalidated heuristic, **not a probability** or deepfake detector. Absence of EXIF is normal in many workflows. There is no voice clone detection, lighting/edge forensic detection, or digital-signature verification.
3. Privacy audit: create a UTF-8 CSV with columns `name,email,phone,password` and fictional values. The scanner returns column-level counts only. It does not connect to a database or discover permissions. Add a human-supplied access note; it is not verified.
4. Agent oversight: enter a fictional email title and body. Review the draft, approve it, and revert the approval. These are local status changes: no email is sent, no external document or record is modified, and rollback cannot reverse external effects. The draft is an exact copy, not an AI-generated action. Events appear in the audit trail.
5. Document assistant: create a text-based synthetic policy PDF, upload it and ask a question using its own terms. The demo returns a matching extract and page; it checks the quote exists in extracted page text. It does not understand meaning and cannot guarantee completeness. Scanned PDFs need OCR, which is not included. “Not found” means no extract matched, not that the policy is absent.
6. Language assistant: try `I need a loan, njagala okwewola`. The keyword classifier is illustrative, not a validated Luganda model. Submit a human correction; it is saved locally but does not retrain the classifier. Speech-to-text is not available in this offline demo.
7. AI evaluation: compare the two clearly labeled synthetic runs. Correctness and hallucination are provided labels; there is no automatic evaluator, live model connection or production telemetry.

## Suggested indicative pricing (UGX/month)

- **Pilot — UGX 1,500,000:** one team, up to 1,000 manually reviewed assessments/month, standard monthly report.
- **Growth — UGX 4,500,000:** up to three teams, 10,000 assessments/month, reviewer training and quarterly review.
- **Enterprise — from UGX 12,000,000:** custom deployment, usage, integrations and support, subject to a separate quotation.

These are proposed commercial prices, not a payment system or availability guarantee. Production service, integrations, security review, validation and hosting are not included in this demo. Taxes and bespoke implementation are excluded.

## One-page pitch for a Ugandan bank

### Make digital decisions with more confidence—and keep your people in control

Digital onboarding, service automation and AI assistants can improve customer experience, but they can also introduce new operational risks: manipulated media, exposed personal information, unsupported AI answers and actions taken without an appropriate review. Kawa Trust brings these questions into one practical review workspace built around human oversight.

The proposed platform helps a bank identify signals for manual review, map potential sensitive-data exposure in sample datasets, inspect proposed agent actions before approval, locate supporting passages in policy documents, triage mixed Luganda–English messages and compare AI evaluation results. Each assessment is accompanied by a clear reminder that it is a risk signal, not definitive proof.

Start with a controlled pilot using synthetic data. Together, we would define a small set of workflows, agree on measurable outcomes, assess false positives and missed cases, and determine where expert reviewers must remain involved. A production deployment would require additional work: validated models, privacy and security assessment, access controls, audit retention, bank-specific integrations, testing and contractual safeguards.

**Proposed next step:** a working session with the bank’s risk, operations, data protection and technology teams to select a pilot workflow and agree evaluation criteria.

**This is a risk assessment tool, not definitive proof. Human review required.**
