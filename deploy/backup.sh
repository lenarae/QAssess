#!/bin/sh
set -eu

backup() (
  set -eu
  stage=$(mktemp -d /tmp/qassess-backup.XXXXXX) || return 1
  encrypted=
  trap 'rm -f "$encrypted"; rm -rf "$stage"' EXIT
  encrypted=$(mktemp /backups/.qassess.XXXXXX) || return 1
  umask 077
  pg_dump --format=custom --no-owner --no-privileges --file="$stage/backup.dump" || return 1
  pg_restore --list "$stage/backup.dump" >"$stage/contents" || return 1
  test -s "$stage/contents" || return 1
  age --encrypt --recipient "$BACKUP_RECIPIENT" <"$stage/backup.dump" >"$encrypted" || return 1
  name="qassess-$(date -u +%Y%m%dT%H%M%SZ)-${encrypted##*.}.dump.age"
  mv "$encrypted" "/backups/$name" || return 1
  cd /backups || return 1
  sha256sum "$name" >"$name.sha256" || return 1
  sha256sum -c "$name.sha256" >/dev/null || return 1
  printf '%s\n' "$name" >.latest-success || return 1
  find . -maxdepth 1 -type f \( -name 'qassess-*.dump.age' -o -name 'qassess-*.dump.age.sha256' \) \
    -mtime "+${BACKUP_RETENTION_DAYS:-14}" -delete || return 1
  printf '{"event":"backup_verified","file":"%s"}\n' "$name"
)

case "${1:-watch}" in
  once) backup ;;
  watch)
    while true; do
      if backup; then
        sleep "${BACKUP_INTERVAL_SECONDS:-86400}"
      else
        printf '{"event":"backup_failed"}\n' >&2
        sleep 300
      fi
    done
    ;;
  *) exit 2 ;;
esac
