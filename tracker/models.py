from __future__ import annotations

from dataclasses import dataclass, field
import hashlib


@dataclass
class Job:
    """Normalized representation of a job posting from any platform adapter."""

    company: str
    source: str
    posting_id: str
    title: str
    location: str
    country: str
    url: str
    description: str
    is_remote: bool = False
    min_exp: float | None = None
    max_exp: float | None = None
    exp_text: str = ""
    posted_at: str = ""
    description_truncated: bool = False
    raw_extra: dict[str, str] = field(default_factory=dict)

    @property
    def job_hash(self) -> str:
        """Stable SHA-256 hash identifying this job without storing job details."""
        key = f"{self.company.strip().lower()}:{self.posting_id.strip()}"
        return hashlib.sha256(key.encode("utf-8")).hexdigest()


@dataclass
class EvaluatedJob:
    """A job that passed filtering, annotated with display metadata."""

    job: Job
    city_display: str
    experience_display: str
    flags: list[str]
    check_manually: bool = False


@dataclass
class SourceResult:
    """Result from fetching a single source adapter."""

    source_name: str
    platform: str
    jobs: list[Job] = field(default_factory=list)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and len(self.jobs) > 0
