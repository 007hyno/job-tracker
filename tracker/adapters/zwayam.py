from __future__ import annotations

import json
import time
import uuid

from tracker.adapters.base import JobAdapter, http_request, strip_html
from tracker.models import Job


def _parse_float(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if num >= 0 else None


def _build_multipart(fields: list[tuple[str, str]]) -> tuple[bytes, str]:
    boundary = f"----JobTracker{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields:
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _extract_location(src: dict) -> tuple[str, str]:
    """Return (display_location, country_string) from a Zwayam job source object."""
    locations: list[str] = []
    countries: list[str] = []

    raw_loc = src.get("location")
    if isinstance(raw_loc, str) and raw_loc.strip():
        locations.append(raw_loc.strip())

    records = src.get("jobLocationRecord")
    if isinstance(records, list):
        for rec in records:
            if not isinstance(rec, dict):
                continue
            for key in ("formattedLocation", "location", "city"):
                val = rec.get(key)
                if isinstance(val, str) and val.strip() and val.strip() not in locations:
                    locations.append(val.strip())
                    break
            country = rec.get("country")
            if isinstance(country, str) and country.strip() and country.strip() not in countries:
                countries.append(country.strip())

    raw_country = src.get("country")
    if isinstance(raw_country, str) and raw_country.strip() and raw_country.strip() not in countries:
        countries.append(raw_country.strip())

    return " | ".join(locations), ", ".join(countries)


class ZwayamAdapter(JobAdapter):
    """Shared adapter for companies hosted on Zwayam (Persistent, Coforge, etc.)."""

    def _fetch_page(self, start: int) -> tuple[list[dict], int | None, bool]:
        api_url = self.config["api_url"]
        domain = self.config["domain"]
        company_id = self.config["company_id"]

        filter_cri = {
            "paginationStartNo": start,
            "selectedCall": "sort",
            "sortCriteria": {"name": "modifiedDate", "isAscending": False},
            "anyOfTheseWords": "",
        }
        body, content_type = _build_multipart(
            [
                ("filterCri", json.dumps(filter_cri)),
                ("domain", domain),
                ("companyId", company_id),
            ]
        )
        raw = http_request(
            api_url,
            method="POST",
            data=body,
            headers={
                "Content-Type": content_type,
                "Origin": f"https://{domain}",
                "Referer": f"https://{domain}/",
            },
            timeout=25,
        )
        payload = json.loads(raw.decode("utf-8", errors="replace"))
        if payload.get("code") not in (200, None):
            raise RuntimeError(f"Zwayam API returned code={payload.get('code')}")

        data_obj = payload.get("data") or {}
        items = data_obj.get("data") or []
        total_raw = data_obj.get("totalCount")
        total = int(total_raw) if isinstance(total_raw, (int, float)) else None
        has_more = bool(data_obj.get("hasMoreData"))
        return items, total, has_more

    def fetch_jobs(self) -> list[Job]:
        max_pages = int(self.config.get("max_pages", 100))
        delay = float(self.config.get("page_delay_seconds", 0.15))
        url_template = self.config["job_url_template"]

        jobs: list[Job] = []
        seen_ids: set[str] = set()
        start = 0

        for page_num in range(max_pages):
            items, total, has_more = self._fetch_page(start)
            if not items:
                break

            for entry in items:
                src = entry.get("_source") or {}
                posting_id = str(src.get("id") or src.get("referenceNumber") or "").strip()
                if not posting_id or posting_id in seen_ids:
                    continue
                seen_ids.add(posting_id)

                title = str(src.get("jobTitle") or "").strip()
                loc_str, country_str = _extract_location(src)

                job_url_slug = str(src.get("jobUrl") or "").strip().lstrip("/")
                url = url_template.format(job_url=job_url_slug) if job_url_slug else f"https://{self.config['domain']}/"

                plain_desc = str(src.get("mediumDescriptionWithoutHtml") or "").strip()
                html_desc = str(src.get("mediumDescription") or "").strip()
                short_desc = str(src.get("shortDescriptionWithoutHtml") or "").strip()

                truncated = False
                if plain_desc:
                    description = plain_desc
                elif html_desc:
                    description = strip_html(html_desc)
                    # Zwayam search responses often cap mediumDescription HTML at 300 chars
                    if len(html_desc) <= 305:
                        truncated = True
                else:
                    description = short_desc
                    truncated = True

                min_exp = _parse_float(src.get("minYrsOfExperience"))
                max_exp = _parse_float(src.get("maxYrsOfExperience"))
                exp_text = str(src.get("experienceUIField") or src.get("yrsOfExperience") or "").strip()

                # Treat 0..0 with empty label as unstated rather than "0-0 yrs"
                if min_exp == 0 and max_exp == 0 and not exp_text:
                    min_exp = None
                    max_exp = None

                work_mode = str(src.get("workMode") or "").strip().lower()
                is_remote = "remote" in work_mode or "work from home" in work_mode or "wfh" in work_mode

                posted_at = str(src.get("modifiedDate") or src.get("createdDate") or "")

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
                        min_exp=min_exp,
                        max_exp=max_exp,
                        exp_text=exp_text,
                        posted_at=posted_at,
                        description_truncated=truncated,
                        raw_extra={"job_url_slug": job_url_slug},
                    )
                )

            # Advance by actual returned item count to avoid skipping records
            # (e.g. Persistent returns 9 items/page while stepping by 10 skips #10).
            start += len(items)
            if not has_more:
                break
            if total is not None and start >= total:
                break
            if delay > 0 and page_num < max_pages - 1:
                time.sleep(delay)

        return jobs

    def fetch_full_description(self, job: Job) -> str | None:
        """Best-effort detail fetch if a Zwayam search result ever arrives truncated."""
        slug = job.raw_extra.get("job_url_slug", "")
        if not slug:
            return None
        domain = self.config["domain"]
        company_id = self.config["company_id"]
        api_base = self.config["api_url"].rsplit("/jobs/search", 1)[0]
        detail_url = f"{api_base}/core/v2/job/{job.posting_id}"
        try:
            body = json.dumps(
                {
                    "jobURL": slug,
                    "companyId": company_id,
                    "portalSource": "CareerSite",
                }
            ).encode("utf-8")
            raw = http_request(
                detail_url,
                method="POST",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "Origin": f"https://{domain}",
                    "Referer": f"https://{domain}/",
                },
                timeout=15,
                retries=1,
            )
            payload = json.loads(raw.decode("utf-8", errors="replace"))
            data = payload.get("data") or {}
            if isinstance(data, dict):
                plain = str(data.get("mediumDescriptionWithoutHtml") or "").strip()
                if plain:
                    return plain
                html_text = str(data.get("mediumDescription") or "").strip()
                if len(html_text) > 305:
                    return strip_html(html_text)
        except Exception:
            return None
        return None
