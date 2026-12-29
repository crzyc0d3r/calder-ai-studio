-- One override per browser identity or signed-in administrator. A reset keeps
-- its revision so that a second tab cannot silently restore an old destination.
CREATE TABLE lmstudio_settings (
    owner text PRIMARY KEY,
    revision bigint NOT NULL CHECK (revision > 0),
    host text,
    port integer CHECK (port BETWEEN 1 AND 65535),
    scheme text CHECK (scheme IN ('http', 'https')),
    network_embeddings boolean NOT NULL DEFAULT false,
    CHECK ((host IS NULL) = (port IS NULL) AND (host IS NULL) = (scheme IS NULL))
);

ALTER TABLE lmstudio_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE lmstudio_settings FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant ON lmstudio_settings USING (
    current_setting('calder.service', true) = 'yes'
    OR owner = current_setting('calder.owner', true)
);
