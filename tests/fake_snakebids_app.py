"""A stand-in snakebids app: ``app BIDS_DIR OUTPUT_DIR LEVEL [snakemake args]``.

Runs a small workflow (one job per ``sub-*`` folder of BIDS_DIR, then a summary)
with Snakemake in OUTPUT_DIR, passing the other arguments to Snakemake, as
snakebids apps do. ``--version`` prints a version. FAKE_APP_FAIL=sub-02 makes
that subject's job fail; FAKE_APP_SLEEP slows every job down.
"""

import os
import sys
from pathlib import Path

SNAKEFILE = r"""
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
"""


def main(argv):
    if argv[:1] == ["--version"]:
        print("fake-app 0.4.2")
        return 0
    bids, out, level, *rest = argv
    assert level in ("participant", "group"), level
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    snakefile = out / ".fake_app.smk"
    snakefile.write_text(SNAKEFILE)
    os.execv(
        sys.executable,
        [
            sys.executable,
            "-m",
            "snakemake",
            "--snakefile",
            str(snakefile),
            "--directory",
            str(out),
            "--config",
            f"bids_dir={os.path.abspath(bids)}",
            *rest,
        ],
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
