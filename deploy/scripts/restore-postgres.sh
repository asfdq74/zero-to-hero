#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

usage() {
    cat >&2 <<'EOF'
Usage:
  TEXT_LAB_RESTORE_DATABASE_URL=postgresql://... \
    restore-postgres.sh --yes [--allow-non-restore-db] <backup.dump>

The target database must end with _restore, _test, or _staging unless
--allow-non-restore-db is supplied. The postgres maintenance database is always
rejected. Prefer an empty, dedicated restore database.
EOF
}

confirmed=0
allow_non_restore=0
dump_file=""

while (($# > 0)); do
    case "$1" in
        --yes)
            confirmed=1
            ;;
        --allow-non-restore-db)
            allow_non_restore=1
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        -*)
            echo "unknown option: $1" >&2
            usage
            exit 2
            ;;
        *)
            if [[ -n "$dump_file" ]]; then
                echo "only one dump file may be specified" >&2
                exit 2
            fi
            dump_file="$1"
            ;;
    esac
    shift
done

if (( confirmed != 1 )) || [[ -z "$dump_file" ]]; then
    usage
    exit 2
fi

: "${TEXT_LAB_RESTORE_DATABASE_URL:?set TEXT_LAB_RESTORE_DATABASE_URL to the dedicated target database}"

if [[ ! -f "$dump_file" ]]; then
    echo "dump file not found: $dump_file" >&2
    exit 2
fi

checksum_file="$dump_file.sha256"
if [[ -f "$checksum_file" ]]; then
    expected="$(awk 'NR == 1 {print $1}' "$checksum_file")"
    if [[ ! "$expected" =~ ^[0-9a-fA-F]{64}$ ]]; then
        echo "invalid checksum file: $checksum_file" >&2
        exit 2
    fi
    actual="$(sha256sum "$dump_file" | awk '{print $1}')"
    if [[ "$actual" != "$expected" ]]; then
        echo "checksum mismatch for $dump_file" >&2
        exit 1
    fi
else
    echo "warning: $checksum_file not found; archive validation continues" >&2
fi

pg_restore --list "$dump_file" >/dev/null

target_db="$(
    psql "$TEXT_LAB_RESTORE_DATABASE_URL" \
        -X -v ON_ERROR_STOP=1 -Atqc 'SELECT current_database()'
)"
if [[ "$target_db" == "postgres" ]]; then
    echo "refusing to restore into the postgres maintenance database" >&2
    exit 2
fi
if [[ "$allow_non_restore" != 1 && ! "$target_db" =~ (_restore|_test|_staging)$ ]]; then
    echo "refusing target database '$target_db': name must end with _restore, _test, or _staging" >&2
    echo "pass --allow-non-restore-db only after verifying the target and backup" >&2
    exit 2
fi

pg_restore \
    --dbname="$TEXT_LAB_RESTORE_DATABASE_URL" \
    --clean \
    --if-exists \
    --no-owner \
    --no-acl \
    --exit-on-error \
    "$dump_file"

table_exists() {
    [[ "$(psql "$TEXT_LAB_RESTORE_DATABASE_URL" -X -Atqc "SELECT to_regclass('public.$1') IS NOT NULL")" == "t" ]]
}

if table_exists sessions && table_exists analysis_jobs && table_exists analysis_items && table_exists model_versions; then
    psql "$TEXT_LAB_RESTORE_DATABASE_URL" -X -v ON_ERROR_STOP=1 -At -F '|' -c "
        SELECT 'sessions', count(*) FROM sessions
        UNION ALL
        SELECT 'analysis_jobs', count(*) FROM analysis_jobs
        UNION ALL
        SELECT 'analysis_items', count(*) FROM analysis_items
        UNION ALL
        SELECT 'model_versions', count(*) FROM model_versions;
    "
    psql "$TEXT_LAB_RESTORE_DATABASE_URL" -X -v ON_ERROR_STOP=1 -At -F '|' -c "
        SELECT 'active_model', version, backend
        FROM model_versions
        WHERE active = true;
    "
elif table_exists history; then
    psql "$TEXT_LAB_RESTORE_DATABASE_URL" -X -v ON_ERROR_STOP=1 -At -F '|' -c "
        SELECT 'legacy_history', count(*) FROM history;
    "
else
    echo "restore completed, but no known TextLab tables were found" >&2
    exit 1
fi
echo "restore_ok database=$target_db dump=$dump_file"
