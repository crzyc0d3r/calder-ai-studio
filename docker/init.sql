-- Executed by the database owner once, on a fresh volume.
\getenv app_password CALDER_DB_PASSWORD
CREATE EXTENSION IF NOT EXISTS vector;
CREATE ROLE calder_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
GRANT CONNECT, CREATE ON DATABASE calder TO calder_app;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
