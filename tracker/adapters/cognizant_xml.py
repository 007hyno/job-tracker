from __future__ import annotations

import xml.etree.ElementTree as ET

from tracker.adapters.base import JobAdapter, http_request, strip_html
from tracker.models import Job


def _text(elem: ET.Element, tag: str) -> str:
    node = elem.find(tag)
    if node is None or node.text is None:
        return ""
    return node.text.strip()


class CognizantXMLAdapter(JobAdapter):
    """Adapter for Cognizant's official XML jobs feed."""

    def fetch_jobs(self) -> list[Job]:
        feed_url = self.config["feed_url"]
        raw = http_request(feed_url, timeout=45, max_bytes=40_000_000)
        root = ET.fromstring(raw)

        jobs: list[Job] = []
        seen_ids: set[str] = set()

        for node in root.findall(".//job"):
            posting_id = (
                _text(node, "requisitionid")
                or _text(node, "referencenumber")
                or _text(node, "apijobid")
            )
            if not posting_id or posting_id in seen_ids:
                continue
            seen_ids.add(posting_id)

            title = _text(node, "title")
            city = _text(node, "city")
            state = _text(node, "state")
            country = _text(node, "country")
            url = _text(node, "url")
            posted_at = _text(node, "date")
            desc_html = _text(node, "description")
            description = strip_html(desc_html)

            loc_parts = [part for part in (city, state, country) if part]
            location = ", ".join(loc_parts)
            is_remote = "remote" in location.lower()

            jobs.append(
                Job(
                    company=self.name,
                    source=self.name,
                    posting_id=posting_id,
                    title=title,
                    location=location,
                    country=country,
                    url=url,
                    description=description,
                    is_remote=is_remote,
                    posted_at=posted_at,
                )
            )

        return jobs

    def fetch_full_description(self, job: Job) -> str | None:
        """Fallback fetch of the HTML detail page if an XML entry is truncated."""
        if not job.url:
            return None
        try:
            raw = http_request(job.url, timeout=20, retries=1)
            text = raw.decode("utf-8", errors="replace")
            # Try extracting JSON-LD JobPosting description first
            import json
            import re

            for match in re.finditer(
                r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
                text,
                re.S | re.I,
            ):
                try:
                    data = json.loads(match.group(1))
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict) and data.get("@type") == "JobPosting":
                    desc = strip_html(str(data.get("description") or ""))
                    if desc:
                        return desc
        except Exception:
            return None
        return None
