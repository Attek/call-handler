CREATE TABLE IF NOT EXISTS tenants (
    id text PRIMARY KEY,
    phone_number text NOT NULL UNIQUE,
    config jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS calls (
    call_id text PRIMARY KEY,
    tenant_id text NOT NULL,
    from_number text,
    started_at timestamptz NOT NULL DEFAULT now(),
    ended_at timestamptz,
    end_reason text
);

CREATE TABLE IF NOT EXISTS call_events (
    id bigserial PRIMARY KEY,
    call_id text NOT NULL REFERENCES calls(call_id) ON DELETE CASCADE,
    kind text NOT NULL,
    data jsonb NOT NULL,
    at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS call_events_call_id_idx ON call_events(call_id);
CREATE INDEX IF NOT EXISTS calls_started_at_idx ON calls(started_at);
