CREATE TABLE calder_model_preferences (
    owner text NOT NULL,
    identity_key text NOT NULL,
    settings jsonb NOT NULL,
    PRIMARY KEY (owner, identity_key)
);

ALTER TABLE calder_model_preferences ENABLE ROW LEVEL SECURITY;
ALTER TABLE calder_model_preferences FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant ON calder_model_preferences USING (
    current_setting('calder.service', true) = 'yes'
    OR owner = current_setting('calder.owner', true)
);
