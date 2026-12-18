#!/usr/bin/env bash
# scripts/run-evals.sh <commit sha> <collection>
#
# Runs one bible-study eval collection natively (no Docker): a throwaway Postgres, the platform
# evals service, and this app at <commit>, on a COPY of data/bible_study.db. Never writes to data/.
#
# Needs: PostgreSQL 11 in /usr/lib/postgresql/11, python3.11, and ports 5544, 4012 and 8123 free.
#
#   PLATFORM_DIR  a pagehub-io/platform checkout with evals/fixtures/on-demand/bible.json
#   EVAL_TMP      scratch directory (default: a new one under $TMPDIR)
#   BIBLE_REPO    checkout holding .venv, web/node_modules and data/ (default: the main worktree)
set -euo pipefail
SHA=$1; COL=$2
case $COL in bible-study-import|bible-study-admin-reimport-and-build) ;;
  *) echo "refusing $COL: only the collections that never call Claude run here" >&2; exit 64;; esac
HERE=$(cd "$(dirname "$0")/.." && pwd)
M=${BIBLE_REPO:-$(dirname "$(git -C "$HERE" rev-parse --path-format=absolute --git-common-dir)")}
E=${PLATFORM_DIR:-$HOME/github/pagehub-io/platform}
[ -f "$E/evals/fixtures/on-demand/bible.json" ] || { echo "no on-demand/bible.json in $E; set PLATFORM_DIR" >&2; exit 66; }
EVAL_TMP=${EVAL_TMP:-$(mktemp -d)}; mkdir -p "$EVAL_TMP"
T=$(mktemp -d "$EVAL_TMP/run.XXXXXX"); PG=/usr/lib/postgresql/11/bin
V=$EVAL_TMP/evals-venv; PP=5544; EP=4012; BP=8123
cleanup(){ kill ${EPID:-} ${BPID:-} 2>/dev/null || true; $PG/pg_ctl -D $T/pg -m immediate stop >/dev/null 2>&1 || true; }
trap cleanup EXIT
[ -x $V/bin/uvicorn ] || { python3.11 -m venv $V; $V/bin/pip -q install $E/shared; (cd $E/evals && $V/bin/pip -q install fastapi 'opentelemetry-api<1.46' 'uvicorn[standard]' pydantic pydantic-settings asyncpg cryptography httpx); }
$PG/initdb -D $T/pg -A trust -U evals >/dev/null; $PG/pg_ctl -w -D $T/pg -o "-p $PP -k $T -c listen_addresses=127.0.0.1" -l $T/pg.log start >/dev/null
/usr/lib/postgresql/11/bin/createdb -h 127.0.0.1 -p $PP -U evals evals
KEY=$($V/bin/python -c 'from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())')
(cd $E/evals; DATABASE_URL=postgresql://evals@127.0.0.1:$PP/evals ENCRYPTION_KEY=$KEY exec $V/bin/uvicorn app.main:app --port $EP) >$T/evals.log 2>&1 & EPID=$!
mkdir $T/app $T/app/data; git -C $M archive $SHA | tar -x -C $T/app; cp $M/data/bible_study.db $T/app/data/
ln -s $M/web/node_modules $T/app/web/node_modules
(cd $T/app; env DATABASE_PATH=$T/app/data/bible_study.db $M/.venv/bin/python -m alembic -c api/migrations/alembic.ini upgrade head >$T/mig.log 2>&1
  # The copy may hold loaded readings, and the plain importer refuses while it does. The suite's
  # precondition is a database with none, so clear them on the copy (rankings of readings first).
  $M/.venv/bin/python - $T/app/data/bible_study.db >>$T/mig.log 2>&1 <<'CLEAR'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
cols = lambda t: {r[1] for r in c.execute(f"PRAGMA table_info({t})")}
if "reading_id" in cols("ranking_entries"):
    c.execute("DELETE FROM ranking_entries WHERE reading_id IS NOT NULL")
if "winner_reading_id" in cols("tie_break_decisions"):
    c.execute("DELETE FROM tie_break_decisions WHERE winner_reading_id IS NOT NULL")
for t in ("hidden_recipes", "readings", "recipes"):
    if t in have:
        c.execute(f"DELETE FROM {t}")
c.commit()
CLEAR
  # The suite's precondition is `make import`: migrate, then import the commit's own fixtures.
  DATABASE_PATH=$T/app/data/bible_study.db $M/.venv/bin/python -m scripts.import_fixtures >>$T/mig.log 2>&1 || { echo "import failed"; exit 1; }
  DATABASE_PATH=$T/app/data/bible_study.db exec $M/.venv/bin/python -m uvicorn api.main:app --host 127.0.0.1 --port $BP) >$T/bible.log 2>&1 & BPID=$!
for u in http://127.0.0.1:$EP/health http://127.0.0.1:$BP/api/v1/health; do for i in $(seq 60); do curl -sf $u >/dev/null && break; sleep 0.5; [ $i = 60 ] && { echo "not up: $u"; tail -n 20 $T/evals.log $T/bible.log $T/mig.log; exit 70; }; done; done
$V/bin/python $E/evals/tools/import_fixtures.py --help | grep -q -- --evals-url
$V/bin/python $E/evals/tools/import_fixtures.py --evals-url http://127.0.0.1:$EP $E/evals/fixtures/on-demand/bible.json | tail -3
COL=$COL EP=$EP BP=$BP SHA=$SHA $V/bin/python - <<'P'
import httpx,os,sys
c=httpx.Client(base_url=f"http://127.0.0.1:{os.environ['EP']}/v1",timeout=600)
e=c.post('/environments',json={'name':'default','variables':[{'key':'bible_study_url','value':f"http://127.0.0.1:{os.environ['BP']}",'kind':'plain'}]});e.raise_for_status()
d=c.get('/collections',params={'limit':100}).json();L=next(v for v in d.values() if isinstance(v,list))
cid=next(x['id'] for x in L if x['name']==os.environ['COL'])
r=c.post('/runs',json={'collection_id':cid,'factory_key':'bible_study','environment_id':e.json()['id']});r.raise_for_status();r=r.json()
rows=r['results'];ok=[x for x in rows if x['status']=='passed']
names={q['id']:q['name'] for q in next(v for v in c.get('/requests',params={'limit':500}).json().values() if isinstance(v,list))}
for x in rows:
    print('PASS' if x['status']=='passed' else 'FAIL',names.get(x['request_id']),'' if x['status']=='passed' else str({k:v for k,v in x.items() if k in('error_message','condition_results','response_status')})[:700])
print(f"{os.environ['COL']} @ {os.environ['SHA'][:8]}: {len(ok)}/{len(rows)} passed");sys.exit(0 if rows and len(ok)==len(rows) else 1)
P
