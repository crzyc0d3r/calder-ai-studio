-- Existing timestamps are ISO strings. Interpret any unzoned legacy rows
-- as UTC. Migration runs under the per-workspace lock in one transaction.
SET LOCAL TIME ZONE 'UTC';
SELECT set_config('calder.service', 'yes', true);
LOCK TABLE calder_activity, calder_usage IN ACCESS EXCLUSIVE MODE;

-- Timescale requires each unique index to include the partition column.
-- Keep the original cross-chunk identities separately so replaying an ID
-- with a different timestamp still fails, even for simultaneous inserts.
CREATE TABLE activity_identity AS SELECT owner, id FROM calder_activity;
ALTER TABLE activity_identity ADD PRIMARY KEY (id);
CREATE TABLE usage_identity AS
    SELECT owner, project, engine, run, ordinal FROM calder_usage;
ALTER TABLE usage_identity ADD PRIMARY KEY (owner, project, engine, run, ordinal);

DO $$
DECLARE
    target text;
BEGIN
    FOREACH target IN ARRAY ARRAY['activity_identity', 'usage_identity']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', target);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', target);
        EXECUTE format(
            'CREATE POLICY tenant ON %I USING (
                current_setting(''calder.service'', true) = ''yes'' OR
                owner = current_setting(''calder.owner'', true)
            )', target);
    END LOOP;
END
$$;

ALTER TABLE calder_activity
    DROP CONSTRAINT calder_activity_pkey,
    ALTER COLUMN created TYPE timestamptz USING created::timestamptz,
    ALTER COLUMN created SET NOT NULL;
ALTER TABLE calder_usage
    DROP CONSTRAINT calder_usage_pkey,
    ALTER COLUMN created TYPE timestamptz USING created::timestamptz,
    ALTER COLUMN created SET NOT NULL;
ALTER TABLE calder_activity ADD PRIMARY KEY (id, created);
ALTER TABLE calder_usage ADD PRIMARY KEY (owner, project, engine, run, ordinal, created);
CREATE INDEX usage_owner ON calder_usage (owner, project, created DESC);

-- The Timescale data mover uses COPY internally. Allow the schema owner
-- to move rows while the DDL holds an exclusive lock; keep RLS enabled
-- for other roles and restore FORCE before releasing either table.
ALTER TABLE calder_activity NO FORCE ROW LEVEL SECURITY;
ALTER TABLE calder_usage NO FORCE ROW LEVEL SECURITY;
SELECT create_hypertable('calder_activity', by_range('created', INTERVAL '7 days'),
                         migrate_data => true, create_default_indexes => false);
SELECT create_hypertable('calder_usage', by_range('created', INTERVAL '7 days'),
                         migrate_data => true, create_default_indexes => false);
ALTER TABLE calder_activity FORCE ROW LEVEL SECURITY;
ALTER TABLE calder_usage FORCE ROW LEVEL SECURITY;

-- Activate guards only after existing rows have moved to their chunks.
-- Retention removes the corresponding identity in the same transaction.
CREATE FUNCTION keep_activity_identity() RETURNS trigger LANGUAGE plpgsql
SET search_path FROM CURRENT AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        DELETE FROM activity_identity WHERE id = OLD.id;
    END IF;
    IF TG_OP <> 'DELETE' THEN
        INSERT INTO activity_identity (owner, id) VALUES (NEW.owner, NEW.id);
    END IF;
    RETURN NULL;
END
$$;

CREATE FUNCTION keep_usage_identity() RETURNS trigger LANGUAGE plpgsql
SET search_path FROM CURRENT AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        DELETE FROM usage_identity
        WHERE (owner, project, engine, run, ordinal) =
              (OLD.owner, OLD.project, OLD.engine, OLD.run, OLD.ordinal);
    END IF;
    IF TG_OP <> 'DELETE' THEN
        INSERT INTO usage_identity (owner, project, engine, run, ordinal)
        VALUES (NEW.owner, NEW.project, NEW.engine, NEW.run, NEW.ordinal);
    END IF;
    RETURN NULL;
END
$$;

CREATE TRIGGER activity_key AFTER INSERT OR DELETE OR UPDATE OF owner, id
    ON calder_activity FOR EACH ROW EXECUTE FUNCTION keep_activity_identity();
CREATE TRIGGER usage_key AFTER INSERT OR DELETE OR UPDATE OF owner, project, engine, run, ordinal
    ON calder_usage FOR EACH ROW EXECUTE FUNCTION keep_usage_identity();
