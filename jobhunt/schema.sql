CREATE TABLE IF NOT EXISTS catalog (
 id text PRIMARY KEY, board text NOT NULL, title text, company text, location text,
 url text, description text, posted text, hints jsonb, misses int NOT NULL DEFAULT 0,
 first_seen timestamptz DEFAULT now(), last_seen timestamptz DEFAULT now()
);
CREATE INDEX IF NOT EXISTS catalog_board ON catalog(board);
CREATE TABLE IF NOT EXISTS accounts (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, username text UNIQUE NOT NULL,
 password text NOT NULL, profile jsonb NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS sessions (
 digest text PRIMARY KEY, owner bigint REFERENCES accounts ON DELETE CASCADE,
 expires timestamptz DEFAULT now()+interval '14 days'
);
CREATE TABLE IF NOT EXISTS tracking (
 owner bigint REFERENCES accounts ON DELETE CASCADE, job text, status text NOT NULL,
 note text DEFAULT '', score real, reason text, legacy jsonb, updated timestamptz DEFAULT now(),
 PRIMARY KEY(owner,job)
);
CREATE TABLE IF NOT EXISTS history (
 owner bigint, job text, status text, changed timestamptz DEFAULT clock_timestamp(), note text,
 FOREIGN KEY(owner,job) REFERENCES tracking ON DELETE CASCADE,
 UNIQUE(owner,job,changed,status)
);
CREATE TABLE IF NOT EXISTS feedback (
 owner bigint REFERENCES accounts ON DELETE CASCADE, message text, created timestamptz DEFAULT now()
);
CREATE TABLE IF NOT EXISTS refresh (created timestamptz DEFAULT now(), boards jsonb);
CREATE TABLE IF NOT EXISTS limits (bucket text PRIMARY KEY, hits int, reset_at timestamptz);
ALTER TABLE catalog ADD COLUMN IF NOT EXISTS tokens text;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS google_id text UNIQUE;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS email text;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS alerts boolean DEFAULT false;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS last_digest timestamptz;
ALTER TABLE accounts ADD COLUMN IF NOT EXISTS recovery text;
