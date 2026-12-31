from __future__ import annotations

import re
from typing import Callable

from tracker.models import EvaluatedJob, Job

# Company-history blurbs to ignore when scanning descriptions for years of experience.
_COMPANY_BLURB_RE = re.compile(
    r"\b(?:for\s+over|more\s+than\s+a\s+decade|celebrat(?:e|ing)|history|"
    r"founded|legacy|in\s+the\s+industry|serving\s+clients|trusted\s+partner|"
    r"delivering\s+excellence|our\s+company|decades\s+of|years\s+in\s+business)\b",
    re.I,
)
_OPTIONAL_LINE_RE = re.compile(
    r"\b(?:preferred|nice\s+to\s+have|good\s+to\s+have|bonus|added\s+advantage|plus)\b",
    re.I,
)

# Order matters: more specific range patterns first.
_RANGE_RE = re.compile(
    r"\b(\d{1,2}(?:\.\d{1,2})?)\s*(?:\+|plus)?\s*(?:-|–|—|to)\s*(\d{1,2}(?:\.\d{1,2})?)\s*"
    r"(?:\+|plus)?\s*(?:yrs?|years?)\b",
    re.I,
)
_UPTO_RE = re.compile(
    r"\b(?:up\s*to|upto|less\s+than|under|max(?:imum)?(?:\s+of)?)\s*"
    r"(\d{1,2}(?:\.\d{1,2})?)\s*(?:yrs?|years?)\b",
    re.I,
)
_PLUS_RE = re.compile(
    r"\b(?:min(?:imum)?(?:\s+of)?|at\s+least)?\s*(\d{1,2}(?:\.\d{1,2})?)\s*\+\s*(?:yrs?|years?)\b",
    re.I,
)
_MIN_ONLY_RE = re.compile(
    r"\b(?:min(?:imum)?(?:\s+of)?|at\s+least)\s*(\d{1,2}(?:\.\d{1,2})?)\s*(?:yrs?|years?)\b",
    re.I,
)
_SINGLE_EXP_RE = re.compile(
    r"\b(?:exp(?:erience)?\s*[:\-]\s*(\d{1,2}(?:\.\d{1,2})?)\s*(?:yrs?|years?)|"
    r"(\d{1,2}(?:\.\d{1,2})?)\s*(?:yrs?|years?)\s+(?:of\s+)?(?:relevant\s+|hands[\s-]on\s+|"
    r"industry\s+|software\s+|work\s+|professional\s+)?exp(?:erience)?)\b",
    re.I,
)
_PRIMARY_EXP_HINT_RE = re.compile(
    r"\b(?:overall|total|relevant|required|experience\s*[:\-]|exp\s*[:\-])\b",
    re.I,
)


def _fmt_num(val: float) -> str:
    return str(int(val)) if val == int(val) else f"{val:g}"


def format_experience(min_exp: float | None, max_exp: float | None) -> str:
    if min_exp is None and max_exp is None:
        return "exp not stated"
    if min_exp is not None and max_exp is not None:
        if min_exp == max_exp:
            return f"{_fmt_num(min_exp)} yrs"
        return f"{_fmt_num(min_exp)}-{_fmt_num(max_exp)} yrs"
    if min_exp is not None:
        return f"{_fmt_num(min_exp)}+ yrs"
    assert max_exp is not None
    return f"up to {_fmt_num(max_exp)} yrs"


def _extract_exp_candidates(text: str) -> list[tuple[float | None, float | None, bool]]:
    """Extract (min_exp, max_exp, is_primary) tuples from free text."""
    candidates: list[tuple[float | None, float | None, bool]] = []
    if not text:
        return candidates

    # Evaluate sentence/clause-sized chunks so company blurbs don't taint unrelated lines.
    segments = re.split(r"[\n\r;•|]+|(?<=\.)\s+", text)
    for seg in segments:
        seg_clean = seg.strip()
        if not seg_clean:
            continue
        if _COMPANY_BLURB_RE.search(seg_clean):
            continue
        if _OPTIONAL_LINE_RE.search(seg_clean) and not _PRIMARY_EXP_HINT_RE.search(seg_clean):
            continue

        is_primary = bool(_PRIMARY_EXP_HINT_RE.search(seg_clean))
        matched_spans: list[tuple[int, int]] = []

        def _overlaps(start: int, end: int) -> bool:
            return any(not (end <= s or start >= e) for s, e in matched_spans)

        for m in _RANGE_RE.finditer(seg_clean):
            lo, hi = float(m.group(1)), float(m.group(2))
            if lo <= hi <= 25 and lo <= 20:
                matched_spans.append(m.span())
                candidates.append((lo, hi, is_primary))

        for m in _UPTO_RE.finditer(seg_clean):
            if _overlaps(*m.span()):
                continue
            hi = float(m.group(1))
            if 0 < hi <= 25:
                matched_spans.append(m.span())
                candidates.append((0.0, hi, is_primary))

        for m in _PLUS_RE.finditer(seg_clean):
            if _overlaps(*m.span()):
                continue
            lo = float(m.group(1))
            if 0 <= lo <= 20:
                matched_spans.append(m.span())
                candidates.append((lo, None, is_primary))

        for m in _MIN_ONLY_RE.finditer(seg_clean):
            if _overlaps(*m.span()):
                continue
            lo = float(m.group(1))
            if 0 <= lo <= 20:
                matched_spans.append(m.span())
                candidates.append((lo, None, is_primary))

        for m in _SINGLE_EXP_RE.finditer(seg_clean):
            if _overlaps(*m.span()):
                continue
            raw_num = m.group(1) or m.group(2)
            if raw_num is None:
                continue
            val = float(raw_num)
            if 0 <= val <= 20:
                matched_spans.append(m.span())
                candidates.append((val, val, True))

    return candidates


def parse_experience(job: Job) -> tuple[float | None, float | None]:
    """Resolve (min_exp, max_exp) from structured ATS fields, exp_text, or description."""
    if job.min_exp is not None or job.max_exp is not None:
        return job.min_exp, job.max_exp

    if job.exp_text:
        cands = _extract_exp_candidates(job.exp_text)
        if cands:
            return cands[0][0], cands[0][1]

    cands = _extract_exp_candidates(job.description)
    if not cands:
        return None, None

    # Prefer explicit primary/overall experience expressions; fall back to highest min_exp
    # so "3+ years Java, 1+ years AWS" uses 3+, and "5+ years exp, 2+ years Spring" uses 5+.
    primary = [c for c in cands if c[2]]
    pool = primary if primary else cands
    chosen = max(pool, key=lambda c: (c[0] if c[0] is not None else -1.0))
    return chosen[0], chosen[1]


def is_description_truncated(job: Job, trunc_cfg: dict) -> bool:
    if job.description_truncated:
        return True
    desc = (job.description or "").strip()
    if not desc:
        return True
    min_len = int(trunc_cfg.get("min_length", 200))
    if len(desc) < min_len:
        return True
    for pat in trunc_cfg.get("suffix_patterns", []):
        if re.search(pat, desc, re.I):
            return True
    return False


class JobFilter:
    """Config-driven filter engine for normalized Job postings."""

    def __init__(self, filters_cfg: dict) -> None:
        self.cfg = filters_cfg
        self.must_have = [
            (item["label"], re.compile(item["pattern"], re.I))
            for item in filters_cfg.get("must_have_patterns", [])
        ]
        exp_cfg = filters_cfg.get("experience", {})
        self.target_min = float(exp_cfg.get("target_min", 1.0))
        self.target_max = float(exp_cfg.get("target_max", 4.0))
        self.reject_min_above = float(exp_cfg.get("reject_min_above", 4.0))

        self.cities = []
        for city in filters_cfg.get("cities", []):
            canonical = city["canonical"]
            aliases = [re.escape(a) for a in city.get("aliases", [canonical])]
            pattern = re.compile(r"\b(?:" + "|".join(aliases) + r")\b", re.I)
            self.cities.append((canonical, pattern))

        self.remote_patterns = [
            re.compile(p, re.I) for p in filters_cfg.get("remote_patterns", [])
        ]
        self.india_markers = [
            re.compile(r"\b" + re.escape(m) + r"\b", re.I)
            for m in filters_cfg.get("india_markers", [])
        ]
        self.title_excludes = [
            re.compile(p, re.I) for p in filters_cfg.get("title_exclude_patterns", [])
        ]
        self.desc_excludes = [
            (item["label"], re.compile(item["pattern"], re.I))
            for item in filters_cfg.get("description_exclude_patterns", [])
        ]
        self.flags = [
            (item["label"], re.compile(item["pattern"], re.I))
            for item in filters_cfg.get("flags", [])
        ]
        self.trunc_cfg = filters_cfg.get("truncation", {})

    def _match_location(self, job: Job) -> str | None:
        loc_blob = f"{job.location} {job.country}".strip()
        title_loc_blob = f"{loc_blob} {job.title}"

        is_india = any(p.search(loc_blob) for p in self.india_markers)
        # If country explicitly says a non-India country (and India is not listed), reject.
        country_clean = (job.country or "").strip()
        if country_clean and not any(p.search(country_clean) for p in self.india_markers):
            return None

        matched_cities: list[str] = []
        seen_lower: set[str] = set()
        # Match Greater Noida before Noida, and avoid counting "Noida" inside "Greater Noida".
        loc_for_cities = job.location or ""
        if not loc_for_cities or re.fullmatch(r"\s*india\s*", loc_for_cities, re.I):
            loc_for_cities = f"{loc_for_cities} {job.title}"

        scrubbed = loc_for_cities
        for canonical, pat in self.cities:
            if pat.search(scrubbed):
                if canonical.lower() not in seen_lower:
                    matched_cities.append(canonical)
                    seen_lower.add(canonical.lower())
                # Remove matched phrase so "Greater Noida" doesn't also trigger "Noida"
                scrubbed = pat.sub(" ", scrubbed)

        is_remote = job.is_remote or any(p.search(title_loc_blob) for p in self.remote_patterns)

        if matched_cities:
            city_text = ", ".join(matched_cities)
            return f"{city_text} (Remote)" if is_remote else city_text

        if is_remote and is_india:
            return "Remote (India)"

        return None

    def _experience_ok(self, min_exp: float | None, max_exp: float | None) -> bool:
        if min_exp is None and max_exp is None:
            return True
        if min_exp is not None and min_exp > self.reject_min_above:
            return False
        if max_exp is not None and max_exp < self.target_min:
            return False
        # Range overlap with [target_min, target_max]
        eff_min = min_exp if min_exp is not None else 0.0
        eff_max = max_exp if max_exp is not None else float("inf")
        return eff_min <= self.target_max and eff_max >= self.target_min

    def evaluate(
        self,
        job: Job,
        full_desc_fetcher: Callable[[Job], str | None] | None = None,
    ) -> EvaluatedJob | None:
        """Return EvaluatedJob if the job passes filters, or None if rejected."""
        # 1. Reject excluded titles (QA/test/SDET/support/maintenance)
        title = job.title or ""
        if any(p.search(title) for p in self.title_excludes):
            return None

        # 2. Location check (target India cities or remote in India)
        city_display = self._match_location(job)
        if city_display is None:
            return None

        # 3. Check truncation early ONLY after title + location pass (avoids wasted HTTP calls)
        description = job.description or ""
        truncated = is_description_truncated(job, self.trunc_cfg)
        check_manually = False

        if truncated and full_desc_fetcher is not None:
            fetched = full_desc_fetcher(job)
            if fetched:
                job.description = fetched
                job.description_truncated = False
                description = fetched
                truncated = is_description_truncated(job, self.trunc_cfg)

        if truncated:
            check_manually = True

        combined = f"{title}\n{description}"

        # 4. Required keywords: BOTH Java (not just JavaScript) AND Spring Boot
        must_matches = [bool(pat.search(combined)) for _, pat in self.must_have]
        if not all(must_matches):
            # If truncated and at least one required keyword appears in the visible text,
            # keep for manual review instead of rejecting on missing tail text.
            if not (check_manually and any(must_matches)):
                return None

        # 5. Description exclusions (still reject if explicitly present even in partial text)
        if any(pat.search(description) for _, pat in self.desc_excludes):
            return None

        # 6. Experience range check
        min_exp, max_exp = parse_experience(job)
        if not self._experience_ok(min_exp, max_exp):
            return None
        exp_display = format_experience(min_exp, max_exp)

        # 7. Matched bonus flags
        matched_flags = [label for label, pat in self.flags if pat.search(combined)]

        return EvaluatedJob(
            job=job,
            city_display=city_display,
            experience_display=exp_display,
            flags=matched_flags,
            check_manually=check_manually,
        )
