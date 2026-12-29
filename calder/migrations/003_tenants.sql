-- Enforce the request scope even when a query omits its WHERE predicate.
-- Background workers need cross-owner access to fenced jobs and scheduled runs.
DO $$
DECLARE
    item record;
BEGIN
    FOR item IN
        SELECT table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = current_schema() AND column_name IN ('owner', 'user')
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', item.table_name);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', item.table_name);
        EXECUTE format(
            'CREATE POLICY tenant ON %I USING (
                current_setting(''calder.service'', true) = ''yes'' OR
                %I = current_setting(''calder.owner'', true)
            )', item.table_name, item.column_name);
    END LOOP;
END
$$;
