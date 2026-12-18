
import os, time
from pathlib import Path

BIDS = config["bids_dir"]
SUBJECTS = sorted(p.name for p in Path(BIDS).glob("sub-*"))

rule all:
    input: "summary.txt"

rule subject:
    output: "{sub}/result.txt"
    log: "logs/{sub}.log"
    run:
        time.sleep(float(os.environ.get("FAKE_APP_SLEEP", "0")))
        if wildcards.sub == os.environ.get("FAKE_APP_FAIL"):
            raise RuntimeError(f"boom in {wildcards.sub}")
        Path(output[0]).write_text(wildcards.sub)

rule summary:
    input: expand("{sub}/result.txt", sub=SUBJECTS)
    output: "summary.txt"
    shell: "cat {input} > {output}"
