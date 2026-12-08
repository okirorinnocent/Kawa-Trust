-- Digital Trust Platform: run ONCE in Supabase > SQL Editor

CREATE TABLE IF NOT EXISTS audit_log (
  id BIGSERIAL PRIMARY KEY,
  ts TEXT,
  module TEXT,
  actor TEXT,
  action TEXT,
  detail TEXT,
  status TEXT
);

CREATE TABLE IF NOT EXISTS records (
  ref TEXT PRIMARY KEY,
  name TEXT,
  status TEXT,
  notes TEXT
);

CREATE TABLE IF NOT EXISTS outbox (
  id BIGSERIAL PRIMARY KEY,
  ts TEXT,
  to_addr TEXT,
  subject TEXT,
  body TEXT,
  status TEXT
);

CREATE TABLE IF NOT EXISTS tasks (
  id BIGSERIAL PRIMARY KEY,
  ts TEXT,
  title TEXT,
  due TEXT,
  status TEXT
);

CREATE TABLE IF NOT EXISTS actions (
  id BIGSERIAL PRIMARY KEY,
  ts TEXT,
  source TEXT,
  type TEXT,
  payload TEXT,
  status TEXT,
  undo TEXT,
  decided_by TEXT,
  decided_ts TEXT,
  warning TEXT
);

CREATE TABLE IF NOT EXISTS corrections (
  id BIGSERIAL PRIMARY KEY,
  ts TEXT,
  text TEXT,
  predicted TEXT,
  label TEXT,
  transcript_fix TEXT
);

CREATE TABLE IF NOT EXISTS eval_logs (
  id BIGSERIAL PRIMARY KEY,
  ts TEXT,
  module TEXT,
  model_version TEXT,
  question TEXT,
  expected TEXT,
  answer TEXT,
  correct INTEGER,
  hallucinated INTEGER,
  latency_ms DOUBLE PRECISION,
  cost_usd DOUBLE PRECISION,
  failed INTEGER,
  error_type TEXT
);

CREATE TABLE IF NOT EXISTS documents (
  id BIGSERIAL PRIMARY KEY,
  ts TEXT,
  name TEXT,
  pages JSONB
);

-- Row-level security ON with NO policies: the public anon key can read/write nothing.
-- The Vercel function uses the service_role key, which bypasses RLS.
ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE records ENABLE ROW LEVEL SECURITY;
ALTER TABLE outbox ENABLE ROW LEVEL SECURITY;
ALTER TABLE tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE actions ENABLE ROW LEVEL SECURITY;
ALTER TABLE corrections ENABLE ROW LEVEL SECURITY;
ALTER TABLE eval_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
