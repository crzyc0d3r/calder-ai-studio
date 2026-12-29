-- One project may use several embedding models with different dimensions.
-- Keep the indexed lookups scoped to that project and model. Exact and
-- multi-probe searches both rerank the permitted passages with pgvector.
CREATE INDEX IF NOT EXISTS library_chunks_vector
    ON library_chunks(owner, project, key, id, rev, start);
CREATE INDEX IF NOT EXISTS library_lsh_keys
    ON library_lsh(owner, project, model, key) WHERE bucket < 256;
CREATE INDEX library_docs_heads
    ON library_docs(owner, project, id, rev DESC);
CREATE INDEX designer_vectors_by_model
    ON designer_vectors(owner, project, model, id);
CREATE INDEX designer_feedback_recent
    ON designer_feedback(owner, project, created DESC);
CREATE INDEX IF NOT EXISTS calder_memory_recent
    ON calder_memory_journal(owner, project, seq DESC);

-- Retirements append a version. Both accidental updates and direct deletion
-- must fail, even when the caller bypasses the Memory API.
CREATE FUNCTION protect_memory_journal() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Memory journal is append-only' USING ERRCODE = '23514';
END;
$$;
CREATE TRIGGER calder_memory_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON calder_memory_journal
    FOR EACH STATEMENT EXECUTE FUNCTION protect_memory_journal();
