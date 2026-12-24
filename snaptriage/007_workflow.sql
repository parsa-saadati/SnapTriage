ALTER TABLE tickets
    ADD COLUMN assignee text,
    ADD COLUMN resolved_at timestamptz,
    ADD COLUMN revision integer NOT NULL DEFAULT 0,
    ADD CONSTRAINT resolved_has_owner CHECK (resolved_at IS NULL OR assignee IS NOT NULL);

CREATE TABLE ticket_actions (
    ticket_id uuid NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    revision integer NOT NULL,
    actor text NOT NULL,
    action text NOT NULL CHECK (action IN ('claim', 'release', 'resolve', 'reopen')),
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (ticket_id, revision)
);
CREATE INDEX tickets_open_owner ON tickets(environment, assignee, created_at DESC)
    WHERE resolved_at IS NULL;
