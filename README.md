# Daily Official-Portal Job Tracker

Zero-dependency Python tracker that runs daily on GitHub Actions and sends new **Java + Spring Boot (India)** job matches to Telegram.

Designed for a **public repo**: [state.json](state.json) stores only SHA-256 hashes of seen job IDs and the last-run timestamp. No job details or credentials are logged in CI.

## Sources

Configured in [config.json](config.json) (see [portals.md](portals.md) for portal research):

| Company | Adapter | Endpoint |
|---------|---------|----------|
| Persistent Systems | `zwayam.py` | `POST https://public.zwayam.com/jobs/search` |
| Coforge | `zwayam.py` | `POST https://public.zwayam.com/jobs/search` |
| Cognizant | `cognizant_xml.py` | `GET https://careers.cognizant.com/india-en/jobs/xml/` |
| Thoughtworks | `ashby.py` | `GET https://api.ashbyhq.com/posting-api/job-board/thoughtworks?includeCompensation=true` |

## Filters

- **Stack:** Must mention both `Java` (not `JavaScript` alone) and `Spring Boot`.
- **Experience:** Range overlaps `1–4` years (structured ATS fields take priority; unstated jobs kept as `exp not stated`).
- **Location:** Noida, Greater Noida, Gurugram/Gurgaon, Mumbai, Pune, Bengaluru/Bangalore, Hyderabad, or remote in India.
- **Exclusions:** QA/Test/SDET/Support/Maintenance titles; `production support`, `L1/L2/L3 support`, `maintenance project`, `rotational/night shift`, `24x7` descriptions.
- **Truncated descriptions:** Fetches full text when available; otherwise marks matching jobs `[check manually]`.
- **Tags:** `Java 17+`, `microservices`, `REST`, `SQL`, `CI/CD`.

## GitHub Setup

1. **Secrets:** **Settings → Secrets and variables → Actions** → add `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
2. **Permissions:** **Settings → Actions → General → Workflow permissions** → select **Read and write permissions**.
3. **Verify:** **Actions → Daily Job Tracker → Run workflow** — test once with `dry_run` checked, then run live.

Runs automatically daily at **9:17 AM IST** (`cron: "47 3 * * *"`). Job hashes are marked seen only after Telegram confirms delivery.

## Local Usage

Requires Python 3.12+ (standard library only).

```bash
# Unit tests
python3 -m unittest discover -s tests -v

# Dry-run with local preview (no Telegram send, no state update)
python3 -m tracker.main --dry-run --preview

# Live run
TELEGRAM_BOT_TOKEN=... TELEGRAM_CHAT_ID=... python3 -m tracker.main
```
