#!/bin/bash
# Creates the read-only role used by the agent. Runs once, after schema and seed.
# The password comes from BDA_READER_PASSWORD (set in .env.admin), never from this file.
set -e

: "${BDA_READER_PASSWORD:?BDA_READER_PASSWORD must be set in .env.admin}"

psql -v ON_ERROR_STOP=1 \
     --username "$POSTGRES_USER" \
     --dbname "$POSTGRES_DB" \
     -v reader_password="$BDA_READER_PASSWORD" \
     -v db_name="$POSTGRES_DB" <<'EOSQL'
CREATE ROLE bda_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
    PASSWORD :'reader_password';

-- Nobody gets anything by default: no implicit CONNECT, TEMPORARY or CREATE.
REVOKE ALL ON DATABASE :"db_name" FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

-- The reader gets only what it needs to run SELECT queries.
GRANT CONNECT ON DATABASE :"db_name" TO bda_reader;
GRANT USAGE ON SCHEMA public TO bda_reader;
GRANT SELECT ON sales_reps, customers, products, orders, order_items TO bda_reader;

-- Second, independent layer: every transaction starts read-only, and queries are capped.
ALTER ROLE bda_reader SET default_transaction_read_only = on;
ALTER ROLE bda_reader SET statement_timeout = '5s';
EOSQL
