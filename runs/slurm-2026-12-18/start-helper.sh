#!/bin/bash
# start the test helper on the login node, in the background
R=/nfs/khan/trainees/akhan488/apps/browserlink/runs/slurm-2026-12-18
export PATH=$R/bin:/nfs/khan/trainees/akhan488/apps/browserlink/.venv/bin:$PATH
export FAKE_APP_SLEEP=${FAKE_APP_SLEEP:-20}
setsid nohup browserlink serve --adapter snakemake --config $R/serve.yaml --socket \
  >> $R/helper.log 2>&1 < /dev/null &
echo $!
