-- Browser-defined profiles reference named credentials. Secrets stay on the server.
CREATE TABLE calder_model_catalog (
    owner text PRIMARY KEY,
    discover boolean,
    profiles jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(profiles)='object')
);

ALTER TABLE calder_model_catalog ENABLE ROW LEVEL SECURITY;
ALTER TABLE calder_model_catalog FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant ON calder_model_catalog USING (
    current_setting('calder.service', true) = 'yes'
    OR owner = current_setting('calder.owner', true)
);
