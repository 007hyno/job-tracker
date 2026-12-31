from __future__ import annotations

import json

from tracker.adapters.base import JobAdapter, http_request, strip_html
from tracker.models import Job


def _extract_locations(item: dict) -> tuple[str, str]:
    locations: list[str] = []
    countries: list[str] = []

    primary = item.get("location")
    if isinstance(primary, str) and primary.strip():
        locations.append(primary.strip())

    address = item.get("address") or {}
    postal = address.get("postalAddress") if isinstance(address, dict) else {}
    if isinstance(postal, dict):
        country = postal.get("addressCountry")
        if isinstance(country, str) and country.strip():
            countries.append(country.strip())

    secondary = item.get("secondaryLocations")
    if isinstance(secondary, list):
        for sec in secondary:
            if not isinstance(sec, dict):
                continue
            loc_name = sec.get("location")
            if isinstance(loc_name, str) and loc_name.strip() and loc_name.strip() not in locations:
                locations.append(loc_name.strip())
            sec_addr = sec.get("address") or {}
            sec_postal = sec_addr.get("postalAddress") if isinstance(sec_addr, dict) else {}
            if isinstance(sec_postal, dict):
                sec_country = sec_postal.get("addressCountry")
                if isinstance(sec_country, str) and sec_country.strip() and sec_country.strip() not in countries:
                    countries.append(sec_country.strip())

    return " | ".join(locations), ", ".join(countries)


class AshbyAdapter(JobAdapter):
    """Adapter for Ashby's public Job Posting API (Thoughtworks)."""

    def fetch_jobs(self) -> list[Job]:
        api_url = self.config["api_url"]
        raw = http_request(api_url, timeout=25, max_bytes=20_000_000)
        payload = json.loads(raw.decode("utf-8", errors="replace"))

        jobs: list[Job] = []
        seen_ids: set[str] = set()

        for item in payload.get("jobs") or []:
            if item.get("isListed") is False:
                continue
            posting_id = str(item.get("id") or "").strip()
            if not posting_id or posting_id in seen_ids:
                continue
            seen_ids.add(posting_id)

            title = str(item.get("title") or "").strip()
            loc_str, country_str = _extract_locations(item)
            url = str(item.get("jobUrl") or item.get("applyUrl") or "").strip()
            posted_at = str(item.get("publishedAt") or "").strip()

            desc_plain = str(item.get("descriptionPlain") or "").strip()
            desc_html = str(item.get("descriptionHtml") or "").strip()
            description = desc_plain or strip_html(desc_html)

            workplace_type = str(item.get("workplaceType") or "").strip().lower()
            is_remote = bool(item.get("isRemote")) or workplace_type == "remote"

            jobs.append(
                Job(
                    company=self.name,
                    source=self.name,
                    posting_id=posting_id,
                    title=title,
                    location=loc_str,
                    country=country_str,
                    url=url,
                    description=description,
                    is_remote=is_remote,
                    posted_at=posted_at,
                )
            )

        return jobs
