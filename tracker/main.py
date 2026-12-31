from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

from tracker.adapters.registry import build_adapter
from tracker.filters import JobFilter
from tracker.models import EvaluatedJob, SourceResult
from tracker.notifier import build_message_chunks, deliver_chunks
from tracker.state import load_state, save_state


def load_config(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def run(
    *,
    config_path: Path,
    state_path: Path,
    dry_run: bool = False,
    print_preview: bool = False,
) -> int:
    cfg = load_config(config_path)
    job_filter = JobFilter(cfg.get("filters", {}))
    seen_hashes, last_run = load_state(state_path)
    now_utc = datetime.now(timezone.utc)
    max_msg_len = int(cfg.get("telegram", {}).get("max_message_length", 3900))

    print(
        f"[tracker] start={now_utc.isoformat()} dry_run={dry_run} "
        f"seen_count={len(seen_hashes)} last_run={last_run or 'never'}",
        flush=True,
    )

    source_results: list[SourceResult] = []
    source_stats: list[tuple[str, int, str | None]] = []
    new_matches: list[EvaluatedJob] = []
    run_hashes: set[str] = set()

    for source_cfg in cfg.get("sources", []):
        if not source_cfg.get("enabled", True):
            continue
        name = source_cfg["name"]
        platform = source_cfg["platform"]
        result = SourceResult(source_name=name, platform=platform)

        try:
            adapter = build_adapter(source_cfg)
            jobs = adapter.fetch_jobs()
            result.jobs = jobs
            if len(jobs) == 0:
                result.error = "0 total jobs returned"
                print(f"[source] {name} ({platform}): FAIL total=0", flush=True)
            else:
                matched_count = 0
                new_count = 0
                manual_count = 0
                for job in jobs:
                    jhash = job.job_hash
                    if jhash in seen_hashes or jhash in run_hashes:
                        continue
                    evaluated = job_filter.evaluate(job, full_desc_fetcher=adapter.fetch_full_description)
                    if evaluated is None:
                        continue
                    matched_count += 1
                    new_count += 1
                    if evaluated.check_manually:
                        manual_count += 1
                    run_hashes.add(jhash)
                    new_matches.append(evaluated)
                # Log counts only — never titles, descriptions, cities, or URLs.
                print(
                    f"[source] {name} ({platform}): OK total={len(jobs)} "
                    f"new_matches={new_count} check_manually={manual_count}",
                    flush=True,
                )
        except Exception as exc:
            result.error = f"{type(exc).__name__}: {exc}"
            print(f"[source] {name} ({platform}): FAIL error={result.error}", flush=True)

        source_results.append(result)
        source_stats.append((name, len(result.jobs), result.error))

    chunks = build_message_chunks(
        new_matches,
        source_stats,
        max_length=max_msg_len,
        now_utc=now_utc,
    )

    print(
        f"[summary] new_matches={len(new_matches)} chunks={len(chunks)} "
        f"sources_ok={sum(1 for r in source_results if r.ok)}/{len(source_results)}",
        flush=True,
    )

    if dry_run:
        if print_preview and not os.environ.get("GITHUB_ACTIONS"):
            print("\n--- DRY-RUN MESSAGE PREVIEW (local only) ---")
            for idx, chunk in enumerate(chunks, start=1):
                print(f"\n[chunk {idx}/{len(chunks)} len={len(chunk.text)}]")
                print(chunk.text)
        elif print_preview and os.environ.get("GITHUB_ACTIONS"):
            print("[dry-run] preview suppressed in GitHub Actions logs to avoid leaking job details.")
        print("[dry-run] Telegram not sent; state.json not updated.", flush=True)
        return 0

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("[telegram] SKIP missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID; state not updated.", flush=True)
        return 1

    report = deliver_chunks(token, chat_id, chunks)
    print(
        f"[telegram] sent_chunks={report.sent_chunks} failed_chunks={report.failed_chunks} "
        f"confirmed_hashes={len(report.confirmed_hashes)}",
        flush=True,
    )
    for err in report.errors:
        print(f"[telegram] error={err}", flush=True)

    # Mark a job seen ONLY after Telegram confirmed delivery of its chunk.
    updated_hashes = seen_hashes | report.confirmed_hashes
    if report.sent_chunks > 0:
        save_state(state_path, updated_hashes, run_time=now_utc)
        print(f"[state] saved seen_count={len(updated_hashes)}", flush=True)
    else:
        print("[state] unchanged because no Telegram chunks were confirmed delivered.", flush=True)

    if report.failed_chunks > 0:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Daily official-portal Java/Spring Boot job tracker")
    parser.add_argument("--config", type=Path, default=Path("config.json"))
    parser.add_argument("--state", type=Path, default=Path("state.json"))
    parser.add_argument("--dry-run", action="store_true", help="Fetch and filter without sending Telegram or saving state")
    parser.add_argument("--preview", action="store_true", help="Print formatted message in local dry-run (suppressed in GitHub Actions)")
    args = parser.parse_args(argv)
    return run(
        config_path=args.config,
        state_path=args.state,
        dry_run=args.dry_run,
        print_preview=args.preview,
    )


if __name__ == "__main__":
    sys.exit(main())
