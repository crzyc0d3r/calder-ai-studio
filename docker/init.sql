-- Executed by the database owner once, on a fresh volume.
\getenv app_password CALDER_DB_PASSWORD
CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS vectorscale;
CREATE EXTENSION IF NOT EXISTS pg_buffercache;
CREATE ROLE calder_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
GRANT CONNECT, CREATE ON DATABASE calder TO calder_app;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

-- Benchmarks can inspect only their own disposable relations, never raw cache pages.
CREATE FUNCTION public.calder_benchmark_bytes(target regclass)
RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT count(*) * current_setting('block_size')::bigint
    FROM public.pg_buffercache b
    JOIN pg_database d ON d.oid = b.reldatabase
    JOIN pg_class c ON c.oid = target
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE d.datname = current_database() AND n.nspname ~ '^test_[0-9a-f]{32}$'
      AND c.relowner = 'calder_app'::regrole AND c.relkind IN ('r','i','t')
      AND b.relfilenode = pg_relation_filenode(c.oid)
      AND b.reltablespace = COALESCE(NULLIF(c.reltablespace,0), d.dattablespace);
$$;
REVOKE ALL ON FUNCTION public.calder_benchmark_bytes(regclass) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.calder_benchmark_bytes(regclass) TO calder_app;
