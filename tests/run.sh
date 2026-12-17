#!/usr/bin/env bash
# Run from Backend with uv run --locked bash tests/run.sh
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$(pg_config --bindir):$PATH"
for program in initdb pg_ctl psql redis-server redis-cli alembic; do
    command -v "$program" >/dev/null || { echo "Missing $program" >&2; exit 1; }
done
tmp="$(mktemp -d /tmp/slotlock-test.XXXXXXXX)"
cd "$tmp"
cleanup() {
    if [[ -n "${redis_pid:-}" ]]; then
        kill "$redis_pid" 2>/dev/null || true
        wait "$redis_pid" || true
    fi
    if [[ -e pg/postmaster.pid ]]; then
        pg_ctl -D pg -m immediate -w stop >/dev/null
    fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
initdb -D pg -U slotlock -A trust --no-locale --encoding=UTF8 >/dev/null
pg_ctl -D pg -o "-c listen_addresses='' -k $tmp -c timezone=Asia/Kolkata" -l "$tmp/postgres.log" -w start >/dev/null || { cat postgres.log; exit 1; }
redis-server --port 0 --unixsocket "$tmp/redis.sock" --unixsocketperm 700 --save '' --appendonly no >redis.log 2>&1 &
redis_pid=$!
for i in {1..100}; do
    if [[ -S redis.sock ]]; then break; fi
    sleep 0.05
done
redis-cli -s "$tmp/redis.sock" ping | grep -q PONG || { cat redis.log; exit 1; }

# Discard inherited app settings. Running outside the repo also isolates .env.
env -i PATH="$PATH" HOME="$tmp" PYTHONPATH="$root/src:$root" \
    SLOTLOCK_TEST_DIR="$tmp" DATABASE_URI="postgresql+psycopg://slotlock@/postgres?host=$tmp" \
    REDIS_URL="unix://$tmp/redis.sock" REDIS_TIMEOUT_SECONDS=1 \
    ACCESS_TOKEN_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')" \
    REFRESH_TOKEN_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')" \
    METRICS_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')" \
    ACCESS_TOKEN_EXPIRE_MINUTES=15 REFRESH_TOKEN_EXPIRE_DAYS=30 SINGLE_DEVICE_LOGIN=false \
    COOKIE_SECURE=true AUTH_REQUESTS_PER_MINUTE=1000 CORS_ORIGINS=https://test.local \
    APP_URL=http://localhost:5173 SMTP_HOST=127.0.0.1 SMTP_STARTTLS=false SMTP_FROM=reset@example.org \
    bash -es -- "$root" "$@" <<'RUN'
set -euo pipefail
root="$1"
shift
alembic -c "$root/alembic.ini" upgrade head
alembic -c "$root/alembic.ini" check
python -m unittest discover -vb -s "$root/tests" -t "$root" "$@"
python -m app.worker

# Repeat the receipt migration against the rows created by the flows.
alembic -c "$root/alembic.ini" downgrade 81b5742f73c6
alembic -c "$root/alembic.ini" upgrade head
psql -XAt -h "$SLOTLOCK_TEST_DIR" -U slotlock -d postgres -v ON_ERROR_STOP=1 -c "
    SELECT count(*) FROM hold_receipts h JOIN users u ON u.id = h.user_id
    WHERE h.is_personal IS DISTINCT FROM (u.role = 'user')
" | grep -qx 0

alembic -c "$root/alembic.ini" downgrade base
alembic -c "$root/alembic.ini" upgrade head
RUN
