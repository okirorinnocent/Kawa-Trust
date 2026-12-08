"""
Storage layer. Production: Supabase (PostgREST over HTTPS, no database driver needed, ideal for Vercel).
Local development: SQLite file with the same interface.

Interface: select / insert / update / delete with simple equality filters.
"""
import json
import os
import sqlite3
import threading
import urllib.error
import urllib.parse
import urllib.request

TABLES = {
    "audit_log": ["ts", "module", "actor", "action", "detail", "status"],
    "records": ["ref", "name", "status", "notes"],
    "outbox": ["ts", "to_addr", "subject", "body", "status"],
    "tasks": ["ts", "title", "due", "status"],
    "actions": ["ts", "source", "type", "payload", "status", "undo", "decided_by", "decided_ts", "warning"],
    "corrections": ["ts", "text", "predicted", "label", "transcript_fix"],
    "eval_logs": ["ts", "module", "model_version", "question", "expected", "answer", "correct", "hallucinated",
                  "latency_ms", "cost_usd", "failed", "error_type"],
    "documents": ["ts", "name", "pages"],
}
JSON_COLS = {"pages"}
REAL_COLS = {"latency_ms", "cost_usd"}
INT_COLS = {"correct", "hallucinated", "failed"}


class SupabaseStore:
    name = "Supabase"

    def __init__(self, url: str, key: str):
        self.base = url.rstrip("/") + "/rest/v1/"
        self.headers = {"apikey": key, "Authorization": "Bearer " + key, "Content-Type": "application/json"}

    def _req(self, method, table, params=None, body=None, prefer=None):
        url = self.base + table + ("?" + urllib.parse.urlencode(params) if params else "")
        headers = dict(self.headers)
        if prefer:
            headers["Prefer"] = prefer
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"Supabase error {e.code}: {e.read().decode(errors='ignore')[:300]}")
        except urllib.error.URLError as e:
            raise RuntimeError(f"Cannot reach Supabase: {e.reason}")

    @staticmethod
    def _filters(where):
        return {k: "eq." + str(v) for k, v in (where or {}).items()}

    def select(self, table, where=None, order=None, limit=None):
        base = {"select": "*", **self._filters(where)}
        if order:
            base["order"] = order  # e.g. "id.desc"
        rows, offset, page = [], 0, 1000  # PostgREST returns at most 1000 rows per request
        while True:
            n = page if limit is None else min(page, limit - len(rows))
            if n <= 0:
                break
            chunk = self._req("GET", table, {**base, "limit": n, "offset": offset}) or []
            rows.extend(chunk)
            if len(chunk) < n:
                break
            offset += n
        return rows

    def insert(self, table, row):
        res = self._req("POST", table, body=row, prefer="return=representation")
        return res[0] if res else row

    def update(self, table, where, values):
        if not where:
            raise ValueError("update needs a filter")
        self._req("PATCH", table, params=self._filters(where), body=values)

    def delete(self, table, where):
        if not where:
            raise ValueError("delete needs a filter")
        self._req("DELETE", table, params=self._filters(where))


class SqliteStore:
    name = "SQLite (local dev only)"

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        with self._conn() as c:
            for t, cols in TABLES.items():
                defs = []
                for col in cols:
                    typ = "REAL" if col in REAL_COLS else ("INTEGER" if col in INT_COLS else "TEXT")
                    defs.append(f"{col} {typ}" + (" PRIMARY KEY" if (t == "records" and col == "ref") else ""))
                idcol = "" if t == "records" else "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                c.execute(f"CREATE TABLE IF NOT EXISTS {t}({idcol}{', '.join(defs)})")

    def _conn(self):
        c = sqlite3.connect(self.path, check_same_thread=False)
        c.row_factory = sqlite3.Row
        return c

    @staticmethod
    def _where(where):
        if not where:
            return "", []
        return " WHERE " + " AND ".join(f"{k}=?" for k in where), list(where.values())

    @staticmethod
    def _out(d):
        for k in JSON_COLS:
            if k in d and isinstance(d[k], str):
                d[k] = json.loads(d[k])
        return d

    def select(self, table, where=None, order=None, limit=None):
        w, p = self._where(where)
        sql = f"SELECT * FROM {table}{w}"
        if order:
            col, _, direction = order.partition(".")
            sql += f" ORDER BY {col} {'DESC' if direction == 'desc' else 'ASC'}"
        if limit:
            sql += f" LIMIT {int(limit)}"
        with self.lock, self._conn() as c:
            return [self._out(dict(r)) for r in c.execute(sql, p).fetchall()]

    def insert(self, table, row):
        row = {k: (json.dumps(v) if k in JSON_COLS else v) for k, v in row.items()}
        cols = list(row)
        with self.lock, self._conn() as c:
            cur = c.execute(f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})", list(row.values()))
            out = dict(row)
            if table != "records":
                out["id"] = cur.lastrowid
            return self._out(out)

    def update(self, table, where, values):
        if not where:
            raise ValueError("update needs a filter")
        w, p = self._where(where)
        with self.lock, self._conn() as c:
            c.execute(f"UPDATE {table} SET {', '.join(k + '=?' for k in values)}{w}", list(values.values()) + p)

    def delete(self, table, where):
        if not where:
            raise ValueError("delete needs a filter")
        w, p = self._where(where)
        with self.lock, self._conn() as c:
            c.execute(f"DELETE FROM {table}{w}", p)


_store = None


def get_store():
    global _store
    if _store is None:
        url, key = os.environ.get("SUPABASE_URL", ""), os.environ.get("SUPABASE_SERVICE_KEY", "")
        if url and key:
            _store = SupabaseStore(url, key)
        elif os.environ.get("VERCEL"):
            raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_KEY are not set in the Vercel project settings.")
        else:
            _store = SqliteStore(os.environ.get("DT_DB", "dt_local.db"))
    return _store
