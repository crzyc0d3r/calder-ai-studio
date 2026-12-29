-- One immutable snapshot per evidence revision or controller decision.
CREATE TABLE revenue_investigations (
    owner text NOT NULL,
    id text NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    recorded_at timestamptz NOT NULL,
    payload jsonb NOT NULL,
    PRIMARY KEY (owner, id, revision)
);

ALTER TABLE revenue_investigations ENABLE ROW LEVEL SECURITY;
ALTER TABLE revenue_investigations FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant ON revenue_investigations USING (
    current_setting('calder.service', true) = 'yes'
    OR owner = current_setting('calder.owner', true)
);
