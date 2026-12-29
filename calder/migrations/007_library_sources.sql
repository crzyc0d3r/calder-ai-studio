-- Track ownership of live source text independently from immutable revisions.
-- A missing row means the document predates automatic synchronization.
CREATE TABLE library_sources (
    owner text NOT NULL,
    project text NOT NULL,
    id text NOT NULL,
    managed boolean NOT NULL,
    active boolean NOT NULL,
    epoch bigint NOT NULL,
    model text NOT NULL,
    PRIMARY KEY (owner, project, id),
    CHECK (managed OR active)
);

ALTER TABLE library_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE library_sources FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant ON library_sources USING (
    current_setting('calder.service', true) = 'yes'
    OR owner = current_setting('calder.owner', true)
);
