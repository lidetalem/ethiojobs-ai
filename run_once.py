#!/usr/bin/env python
"""
One-shot CLI runner.

Useful for testing locally and for the serverless GitHub Actions option
(no long-running worker needed).

Usage:
    python run_once.py              # fetch + post (respects POSTS_PER_RUN)
    python run_once.py --ingest     # collect only, do not post
    python run_once.py --dry-run    # print the post instead of sending it
    python run_once.py --preview    # render the next pending job and exit
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the EthioJobs AI pipeline once.")
    parser.add_argument("--ingest", action="store_true", help="Collect jobs without posting")
    parser.add_argument("--dry-run", action="store_true", help="Log posts instead of sending them")
    parser.add_argument("--preview", action="store_true", help="Print the next pending post and exit")
    args = parser.parse_args()

    if args.dry_run:
        os.environ["DRY_RUN"] = "true"
    if args.ingest:
        os.environ["POSTS_PER_RUN"] = "0"
    # Never start the background scheduler from the CLI.
    os.environ["SCHEDULER_ENABLED"] = "false"

    # Imported after env tweaks so config picks them up.
    from app.db import crud
    from app.db.session import init_db, session_scope
    from app.formatter import format_preview
    from app.logging_config import setup_logging
    from app.pipeline import run_pipeline

    setup_logging()
    init_db()

    if args.preview:
        with session_scope() as session:
            pending = crud.get_unposted_jobs(session, 1)
            if not pending:
                print("No pending jobs. Run `python run_once.py --ingest` first.")
                return 1
            print(format_preview(pending[0]))
        return 0

    stats = asyncio.run(run_pipeline())
    print(
        "fetched={fetched} new={new} duplicates={duplicates} "
        "filtered={filtered} posted={posted} errors={errors}".format(**stats.as_dict())
    )
    return 0 if stats.errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
