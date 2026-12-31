from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from html import escape
import json
import urllib.error
import urllib.request

IST = timezone(timedelta(hours=5, minutes=30))


@dataclass
class DeliveryReport:
    """Tracks which job hashes were confirmed delivered by Telegram."""

    sent_chunks: int = 0
    failed_chunks: int = 0
    confirmed_hashes: set[str] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)


@dataclass
class MessageChunk:
    text: str
    job_hashes: list[str] = field(default_factory=list)


def format_job_block(item) -> str:
    """Render one EvaluatedJob as an HTML-safe Telegram block."""
    j = item.job
    flags_str = ", ".join(item.flags) if item.flags else "none"
    badge = " <b>[check manually]</b>" if item.check_manually else ""
    safe_company = escape(j.company)
    safe_title = escape(j.title)
    safe_city = escape(item.city_display)
    safe_exp = escape(item.experience_display)
    safe_flags = escape(flags_str)
    safe_url = escape(j.url, quote=True)
    return (
        f"• <b>{safe_company}</b> — {safe_title}{badge}\n"
        f"  📍 {safe_city} | 🧰 {safe_exp}\n"
        f"  🏷 {safe_flags}\n"
        f"  🔗 <a href=\"{safe_url}\">Apply / View</a>"
    )


def build_message_chunks(
    matches: list,
    source_stats: list[tuple[str, int, str | None]],
    *,
    max_length: int = 3900,
    now_utc: datetime | None = None,
) -> list[MessageChunk]:
    """Build one or more Telegram HTML message chunks keeping entries intact."""
    now_ist = (now_utc or datetime.now(timezone.utc)).astimezone(IST)
    date_str = now_ist.strftime("%Y-%m-%d %H:%M IST")

    header = f"<b>Daily Java/Spring Boot Jobs</b> ({date_str})\nNew matches: <b>{len(matches)}</b>"

    summary_lines = ["\n<b>Source summary:</b>"]
    failures: list[str] = []
    for name, count, error in source_stats:
        if error:
            summary_lines.append(f"• {escape(name)}: ERROR ({escape(error)})")
            failures.append(name)
        elif count == 0:
            summary_lines.append(f"• {escape(name)}: ERROR (0 total jobs returned)")
            failures.append(name)
        else:
            summary_lines.append(f"• {escape(name)}: {count} total jobs")
    if failures:
        summary_lines.append(f"⚠ Failures: {escape(', '.join(failures))}")
    footer = "\n".join(summary_lines)

    if not matches:
        empty_body = "\nNo new matching roles today."
        return [MessageChunk(text=f"{header}{empty_body}\n{footer}", job_hashes=[])]

    chunks: list[MessageChunk] = []
    current_parts: list[str] = [header]
    current_hashes: list[str] = []
    current_len = len(header)

    for item in matches:
        block = "\n\n" + format_job_block(item)
        # If adding this block exceeds max_length, flush current chunk first.
        if current_hashes and (current_len + len(block) > max_length):
            chunks.append(MessageChunk(text="".join(current_parts), job_hashes=current_hashes))
            cont_header = f"<b>Daily Java/Spring Boot Jobs (cont.)</b> ({date_str})"
            current_parts = [cont_header, block]
            current_hashes = [item.job.job_hash]
            current_len = len(cont_header) + len(block)
        else:
            current_parts.append(block)
            current_hashes.append(item.job.job_hash)
            current_len += len(block)

    # Append footer to last chunk if it fits, otherwise put it in its own final chunk.
    footer_block = "\n" + footer
    if current_len + len(footer_block) <= max_length:
        current_parts.append(footer_block)
        chunks.append(MessageChunk(text="".join(current_parts), job_hashes=current_hashes))
    else:
        chunks.append(MessageChunk(text="".join(current_parts), job_hashes=current_hashes))
        chunks.append(MessageChunk(text=footer.lstrip("\n"), job_hashes=[]))

    return chunks


def send_telegram_message(token: str, chat_id: str, text: str, timeout: int = 20) -> tuple[bool, str | None]:
    """Send one HTML message via Telegram Bot API and confirm ok=True."""
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps(
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            data = json.loads(raw.decode("utf-8", errors="replace"))
            if resp.status == 200 and data.get("ok") is True:
                return True, None
            return False, f"Telegram ok={data.get('ok')} description={data.get('description', 'unknown')}"
    except urllib.error.HTTPError as exc:
        return False, f"Telegram HTTP {exc.code}"
    except Exception as exc:
        return False, f"Telegram {type(exc).__name__}"


def deliver_chunks(token: str, chat_id: str, chunks: list[MessageChunk]) -> DeliveryReport:
    """Send chunks in order, recording hashes only for confirmed-delivered chunks."""
    report = DeliveryReport()
    for idx, chunk in enumerate(chunks, start=1):
        ok, err = send_telegram_message(token, chat_id, chunk.text)
        if ok:
            report.sent_chunks += 1
            report.confirmed_hashes.update(chunk.job_hashes)
        else:
            report.failed_chunks += 1
            report.errors.append(f"chunk {idx}/{len(chunks)}: {err}")
    return report
