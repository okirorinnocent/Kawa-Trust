import csv
import functools
import hmac
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.exceptions import RequestEntityTooLarge
from trust_modules.screening import screen
from trust_modules.privacy import scan_csv
from trust_modules.documents import answer_pdf
from trust_modules.language import classify

BASE = Path(__file__).resolve().parent
app = Flask(__name__, instance_path=str(BASE / 'instance'))
app.config.update(
    SECRET_KEY=os.environ.get('SECRET_KEY') or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=8 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=os.environ.get('SESSION_COOKIE_SECURE', '').lower() in {'1', 'true', 'yes'},
)
Path(app.instance_path).mkdir(exist_ok=True)
DB = Path(app.instance_path) / 'trust_demo.sqlite3'
DISCLAIMER = 'This is a risk assessment tool, not definitive proof. Human review required.'
MODULES = {'overview': 'Overview', 'screening': 'Media screening', 'privacy': 'Privacy audit', 'agent': 'Agent oversight', 'documents': 'Document assistant', 'language': 'Language assistant', 'evaluation': 'AI evaluation'}

@contextmanager
def db():
    connection = sqlite3.connect(DB, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

def setup():
    with db() as con:
        con.executescript('''
        CREATE TABLE IF NOT EXISTS activity (id INTEGER PRIMARY KEY, event TEXT NOT NULL, module TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS actions (id INTEGER PRIMARY KEY, title TEXT NOT NULL, content TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS corrections (id INTEGER PRIMARY KEY, text TEXT NOT NULL, label TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS evaluations (id INTEGER PRIMARY KEY, model TEXT NOT NULL, correct INTEGER NOT NULL, hallucination INTEGER NOT NULL, latency_ms INTEGER NOT NULL, cost_ugx REAL NOT NULL, mistake TEXT NOT NULL);
        ''')
        if con.execute('SELECT COUNT(*) FROM evaluations').fetchone()[0] == 0:
            sample = [('Version 1', 1, 0, 840, 14, ''), ('Version 1', 0, 1, 1100, 18, 'Unsupported policy claim'), ('Version 1', 1, 0, 940, 16, ''), ('Version 1', 0, 0, 1200, 18, 'Missed intent'), ('Version 1', 1, 0, 920, 15, ''), ('Version 2', 1, 0, 610, 12, ''), ('Version 2', 1, 0, 700, 13, ''), ('Version 2', 1, 0, 680, 12, ''), ('Version 2', 0, 1, 760, 14, 'Unsupported policy claim'), ('Version 2', 1, 0, 650, 12, '')]
            con.executemany('INSERT INTO evaluations (model,correct,hallucination,latency_ms,cost_ugx,mistake) VALUES (?,?,?,?,?,?)', sample)

def now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')

def log(event, module):
    with db() as con:
        con.execute('INSERT INTO activity(event,module,created_at) VALUES(?,?,?)', (event, module, now()))

def login_required(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get('authenticated'):
            return redirect(url_for('login'))
        return fn(*args, **kwargs)
    return wrapper

@app.before_request
def protect_forms():
    if request.method == 'POST':
        token = request.form.get('csrf_token', '')
        expected = session.get('csrf', '')
        if not expected or not hmac.compare_digest(token, expected):
            abort(400, 'Invalid form token. Reload the page and try again.')

@app.after_request
def headers(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['Cache-Control'] = 'no-store'
    return response

@app.errorhandler(RequestEntityTooLarge)
def too_large(error):
    return 'File too large. The demo limit is 8 MB.', 413

@app.route('/login', methods=['GET', 'POST'])
def login():
    session.setdefault('csrf', secrets.token_urlsafe(32))
    if request.method == 'POST':
        username = request.form.get('username', '')
        password = request.form.get('password', '')
        if hmac.compare_digest(username.encode('utf-8'), b'demo') and hmac.compare_digest(password.encode('utf-8'), b'trust-demo-2026'):
            session.clear()
            session['authenticated'] = True
            session['csrf'] = secrets.token_urlsafe(32)
            log('Demo session started', 'Workspace')
            return redirect(url_for('home'))
        flash('Incorrect demo credentials.', 'error')
    return render_template('login.html')

@app.post('/logout')
@login_required
def logout():
    log('Demo session ended', 'Workspace')
    session.clear()
    return redirect(url_for('login'))

def upload():
    file = request.files.get('file')
    if not file or not file.filename:
        raise ValueError('Choose a file to continue.')
    data = file.read()
    if not data:
        raise ValueError('The selected file is empty.')
    return file.filename, data

def stats(con):
    results = []
    for row in con.execute('''SELECT model, COUNT(*) n, SUM(correct) correct, SUM(hallucination) hallucinations, AVG(latency_ms) latency, AVG(cost_ugx) cost, SUM(1-correct) failed FROM evaluations GROUP BY model ORDER BY model'''):
        results.append(dict(row))
    return results

@app.route('/')
@login_required
def home():
    return redirect(url_for('module', name='overview'))

@app.route('/<name>', methods=['GET', 'POST'])
@login_required
def module(name):
    if name not in MODULES:
        abort(404)
    result = None
    if request.method == 'POST':
        try:
            operation = request.form.get('operation', '')
            if name == 'screening':
                filename, data = upload()
                result = screen(filename, data)
                log('Media screening completed', MODULES[name])
            elif name == 'privacy':
                filename, data = upload()
                if not filename.lower().endswith('.csv'):
                    raise ValueError('Upload a UTF-8 CSV sample.')
                result = scan_csv(data)
                result['permissions'] = request.form.get('permissions', '').strip()[:1000]
                log('CSV privacy scan completed', MODULES[name])
            elif name == 'agent' and operation == 'create':
                title = request.form.get('title', '').strip()[:120]
                content = request.form.get('content', '').strip()[:5000]
                if not title or not content:
                    raise ValueError('Enter a title and source text.')
                with db() as con:
                    con.execute('INSERT INTO actions(title,content,status,created_at) VALUES(?,?,?,?)', (title, content, 'Pending approval', now()))
                log('Draft prepared; awaiting human approval', MODULES[name])
                flash('Draft created. No message was sent and no external data was changed.')
                return redirect(url_for('module', name=name))
            elif name == 'agent' and operation in {'approve', 'reject', 'rollback'}:
                action_id = request.form.get('action_id', type=int)
                with db() as con:
                    current = con.execute('SELECT status FROM actions WHERE id=?', (action_id,)).fetchone()
                    transitions = {'approve': ('Pending approval', 'Approved'), 'reject': ('Pending approval', 'Rejected'), 'rollback': ('Approved', 'Approval reverted')}
                    before, after = transitions[operation]
                    if not current or current['status'] != before:
                        raise ValueError('This action cannot transition from its current state.')
                    con.execute('UPDATE actions SET status=? WHERE id=? AND status=?', (after, action_id, before))
                log('Draft ' + after.lower(), MODULES[name])
                flash('Status updated. No external action was performed.')
                return redirect(url_for('module', name=name))
            elif name == 'documents':
                filename, data = upload()
                if not filename.lower().endswith('.pdf'):
                    raise ValueError('Upload a text-based PDF document.')
                question = request.form.get('question', '').strip()[:500]
                if not question:
                    raise ValueError('Enter a question.')
                result = answer_pdf(data, question)
                result['question'] = question
                log('Document question reviewed', MODULES[name])
            elif name == 'language' and operation == 'classify':
                text = request.form.get('text', '').strip()[:5000]
                if not text:
                    raise ValueError('Enter a text sample. Audio transcription is not available in this offline demo.')
                label, explanation = classify(text)
                result = {'text': text, 'label': label, 'explanation': explanation}
                log('Language sample classified', MODULES[name])
            elif name == 'language' and operation == 'correct':
                text = request.form.get('text', '').strip()[:5000]
                label = request.form.get('label', '')
                if not text or label not in {'Loan inquiry', 'Complaint', 'Payment issue', 'Needs human review'}:
                    raise ValueError('Select a valid correction.')
                with db() as con:
                    con.execute('INSERT INTO corrections(text,label,created_at) VALUES(?,?,?)', (text, label, now()))
                log('Human language correction saved', MODULES[name])
                flash('Correction saved locally for review. It does not automatically retrain the classifier.')
                return redirect(url_for('module', name=name))
            else:
                raise ValueError('Unsupported operation.')
        except (ValueError, UnicodeError, OSError, EOFError, csv.Error) as error:
            app.logger.warning('Request could not be processed: %s', type(error).__name__)
            flash(str(error) if isinstance(error, (ValueError, UnicodeError)) else 'Could not process that file. Check its format and try again.', 'error')
    with db() as con:
        activities = con.execute('SELECT * FROM activity ORDER BY id DESC LIMIT 8').fetchall()
        actions = con.execute('SELECT * FROM actions ORDER BY id DESC LIMIT 20').fetchall()
        evaluations = stats(con)
        mistakes = con.execute("SELECT mistake, COUNT(*) n FROM evaluations WHERE mistake != '' GROUP BY mistake ORDER BY n DESC").fetchall()
        counts = {'actions': con.execute("SELECT COUNT(*) FROM actions WHERE status='Pending approval'").fetchone()[0], 'events': con.execute('SELECT COUNT(*) FROM activity').fetchone()[0], 'corrections': con.execute('SELECT COUNT(*) FROM corrections').fetchone()[0]}
    return render_template('dashboard.html', name=name, modules=MODULES, result=result, activities=activities, actions=actions, evaluations=evaluations, mistakes=mistakes, counts=counts, disclaimer=DISCLAIMER)

setup()

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=int(os.environ.get('PORT', 5000)), debug=False)
