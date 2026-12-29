-- Saved searches, reviews and learned weights belong to one visible document
-- set. A second request from the same owner can have a different document ACL.
-- Protect that narrower scope even when a statement forgets its WHERE clause.
DO $$
DECLARE
    target text;
BEGIN
    FOREACH target IN ARRAY ARRAY[
        'library_queries', 'library_reviews', 'library_model', 'library_lsh_ready'
    ]
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', target);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', target);
        EXECUTE format(
            'CREATE POLICY library_access ON %I USING (
                current_setting(''calder.service'', true) = ''yes'' OR (
                    current_setting(''calder.owner'', true) = current_setting(''calder.library_owner'', true)
                    AND scope = current_setting(''calder.library_scope'', true)
                )
            )', target);
    END LOOP;
END
$$;
