#!/bin/bash
# Per-invocation cost map. Isolated HOME/XDG per command (bench.py / func.sh); never exported.
set -u
B=/home/ubuntu/.hermes/cache/scratch/session-research/boundary
V=/home/ubuntu/.hermes/cache/scratch/sessionprobe/.venv/bin
P=$B/proj50
N=${N:-9}
rm -rf "$P"; mkdir -p "$P/jobs"
printf 'root = true\njobs_directories = ["jobs"]\n' > "$P/.functualize.toml"
for m in $(seq 0 9); do
  f="$P/jobs/mod$m.py"; : > "$f"
  if [ "$m" = 9 ]; then printf 'import asyncio, email.mime.multipart, http.client, json, sqlite3, xml.etree.ElementTree, decimal, unittest, argparse, logging.handlers\n' >> "$f"; fi
  for j in $(seq 0 4); do printf 'def job_%s_%s(n: int = 1) -> str:\n    """Job %s.%s."""\n    import sys\n    return "heavy=%%s" %% ("sqlite3" in sys.modules)\n\n' $m $j $m $j >> "$f"; done
done
cat > "$B/single.py" <<'EOF'
from functualize import job
@job
def hello() -> str:
    return "hi"
if __name__ == "__main__":
    from functualize.app import FunctualizeApp
    FunctualizeApp().run()
EOF
cat > "$B/inproc.py" <<'EOF'
import time, json, statistics, sys
t0=time.perf_counter()
from functualize.app import FunctualizeApp
from functualize.types import RunRequest, RunSurface
t1=time.perf_counter()
app=FunctualizeApp()
t2=time.perf_counter()
xs=[]
for i in range(30):
    a=time.perf_counter(); r=app.execute(RunRequest(job_name="job_0_0", surface=RunSurface.LIBRARY if hasattr(RunSurface,"LIBRARY") else list(RunSurface)[0])); xs.append((time.perf_counter()-a)*1000)
print(json.dumps({"import_ms":round((t1-t0)*1000,1),"boot_ms":round((t2-t1)*1000,1),"first_execute_ms":round(xs[0],1),"warm_execute_median_ms":round(statistics.median(xs[1:]),2),"status":str(getattr(r,"status",r))}))
EOF
cd "$B"
b(){ BENCH_CWD="${CWD:-$B}" $V/python bench.py $N -- "$@" 2>/dev/null; }
echo '## interpreter and import'
b $V/python -c pass
b $V/python -c 'import functualize'
b $V/python -c 'import functualize.app'
b $V/python -c 'import functualize._cli.main'
echo '## importtime top (cumulative us)'
$V/python -X importtime -c 'import functualize._cli.main' 2>&1 | sort -t'|' -k2 -n -r | head -14
echo '## func front-end, no project'
b $V/func --version
CWD=$P b $V/func --help
echo '## proj50 cold (cache deleted each run) vs warm'
cold(){ rm -rf "$P/.functualize" "$B/home/.cache/functualize"; }
for i in 1; do :; done
TIMES=(); for i in $(seq $N); do cold; s=$(date +%s%N); (cd $P && $B/func.sh job_0_0 >/dev/null 2>&1); e=$(date +%s%N); TIMES+=($(( (e-s)/1000000 ))); done; printf '{"cmd":"func job_0_0 COLD","all_ms":"%s"}\n' "${TIMES[*]}"
(cd $P && $B/func.sh job_0_0 >/dev/null 2>&1)
CWD=$P b $B/func.sh job_0_0
CWD=$P b $B/func.sh --help
CWD=$P b $B/func.sh builtin info jobs --json
CWD=$P b $B/func.sh builtin info schema --kind job
CWD=$P b $B/func.sh builtin version
CWD=$P b $B/func.sh builtin cache show
CWD=$P b $B/func.sh builtin shell-init zsh
echo '## lazy materialisation: does running a mod0 job import mod9 heavy deps?'
(cd $P && $B/func.sh job_0_0); echo
echo '## perf report (warm)'
(cd $P && $B/func.sh --perf-report json job_0_0 2>&1 >/dev/null | head -c 3000); echo
echo '## direct python single-file'
b $V/python single.py hello
b $V/func single.py hello
echo '## in-process library floor'
(cd $P && env HOME=$B/home XDG_CACHE_HOME=$B/home/.cache XDG_CONFIG_HOME=$B/home/.config XDG_DATA_HOME=$B/home/.data XDG_STATE_HOME=$B/home/.state $V/python $B/inproc.py)
echo '## nproc/load'; nproc; uptime
