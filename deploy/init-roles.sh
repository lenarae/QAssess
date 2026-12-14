#!/bin/sh
(
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv application_password QASSESS_DB_APP_PASSWORD
\getenv migration_password QASSESS_DB_MIGRATION_PASSWORD
\getenv backup_password QASSESS_DB_BACKUP_PASSWORD
CREATE ROLE qassess_migrator LOGIN PASSWORD :'migration_password';
CREATE ROLE qassess_app LOGIN PASSWORD :'application_password';
CREATE ROLE qassess_backup LOGIN PASSWORD :'backup_password';
REVOKE CONNECT ON DATABASE qassess FROM PUBLIC;
GRANT CONNECT ON DATABASE qassess TO qassess_migrator, qassess_app, qassess_backup;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO qassess_migrator;
GRANT USAGE ON SCHEMA public TO qassess_app, qassess_backup;
ALTER DEFAULT PRIVILEGES FOR ROLE qassess_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO qassess_app;
ALTER DEFAULT PRIVILEGES FOR ROLE qassess_migrator IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO qassess_app;
ALTER DEFAULT PRIVILEGES FOR ROLE qassess_migrator IN SCHEMA public
  GRANT SELECT ON TABLES TO qassess_backup;
ALTER DEFAULT PRIVILEGES FOR ROLE qassess_migrator IN SCHEMA public
  GRANT SELECT ON SEQUENCES TO qassess_backup;
SQL
)
