"""A stand-in snakebids app: ``app BIDS_DIR OUTPUT_DIR LEVEL [options]``.

Runs a small workflow (one job per ``sub-*`` folder of BIDS_DIR, then a summary)
with Snakemake in OUTPUT_DIR, passing the arguments it doesn't know to Snakemake, as
snakebids apps do. ``--version`` prints a version. FAKE_APP_FAIL=sub-02 makes
that subject's job fail; FAKE_APP_SLEEP slows every job down.
"""

import argparse
import os
import sys
from pathlib import Path

SNAKEFILE = r"""
import os, time
from pathlib import Path

BIDS = config["bids_dir"]
LABELS = str(config.get("labels") or "").split()
SUBJECTS = sorted(
    p.name for p in Path(BIDS).glob("sub-*") if not LABELS or p.name[4:] in LABELS
)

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
    p = argparse.ArgumentParser(prog="fake-app", allow_abbrev=False)
    p.add_argument("bids_dir")
    p.add_argument("output_dir")
    p.add_argument("analysis_level", choices=["participant", "group", "qc"])
    p.add_argument("--version", action="version", version="fake-app 0.4.2")
    p.add_argument("--participant_label", "--participant-label", nargs="+")
    g = p.add_argument_group("SMOOTHING")
    g.add_argument("--smooth", action="store_true", help="smooth the result")
    g.add_argument(
        "--smooth-fwhm", type=float, default=1.5, help="in mm (default: %(default)s)"
    )
    g.add_argument("--kernel", choices=["gauss", "box"], default="gauss")
    g.add_argument("--hemi", nargs="+", choices=["L", "R"], default=["L", "R"])
    g.add_argument("--secret", help=argparse.SUPPRESS)
    a, rest = p.parse_known_args(argv)
    bids, out = a.bids_dir, Path(a.output_dir)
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
            f"labels='{' '.join(a.participant_label or [])}'",
            *rest,
        ],
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
