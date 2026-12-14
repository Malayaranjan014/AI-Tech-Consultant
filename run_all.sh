#!/usr/bin/env bash
# ONE COMMAND: ./run_all.sh        (add  test  to run all test suites first:  ./run_all.sh test)
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-python3}

setup_py () { # $1 = folder
  [ -d "$1/.venv" ] || $PY -m venv "$1/.venv"
  "$1/.venv/bin/pip" -q install -r "$1/requirements.txt"
}
setup_py task1_brain
setup_py task3_scope
(cd task2_inbox && npm install --silent)
[ -f .env ] && for d in task1_brain task2_inbox task3_scope; do cp -n .env "$d/.env" 2>/dev/null || true; done

if [ "${1:-}" = "test" ]; then
  (cd task1_brain && .venv/bin/python -m pytest -q)
  (cd task2_inbox && npx tsc --noEmit && npx vitest run)
  (cd task3_scope && .venv/bin/python -m pytest -q)
  exit 0
fi

[ -f task1_brain/brain.sqlite ] || (cd task1_brain && .venv/bin/python -m brain.seed)   # demo articles; real crawl: click "Check for changes" in the UI
set -a; [ -f .env ] && . ./.env; set +a
export BRAIN_URL=http://localhost:8001

(cd task1_brain && .venv/bin/uvicorn brain.api:app --port 8001) & P1=$!
(cd task2_inbox && PORT=8002 npx tsx src/server.ts) & P2=$!
(cd task3_scope && .venv/bin/uvicorn scope.main:app --port 8003) & P3=$!
trap 'kill $P1 $P2 $P3 2>/dev/null' EXIT INT TERM
echo
echo "  Knowledge Brain  http://localhost:8001   (API docs: /docs)"
echo "  Inbox Agent      http://localhost:8002"
echo "  Scope of Work    http://localhost:8003"
echo
wait
