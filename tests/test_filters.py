from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tracker.filters import JobFilter, format_experience, parse_experience
from tracker.models import Job
from tracker.notifier import build_message_chunks, deliver_chunks
from tracker.state import load_state, save_state

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"


def make_job(**overrides) -> Job:
    base = {
        "company": "Persistent Systems",
        "source": "Persistent Systems",
        "posting_id": "12345",
        "title": "Software Engineer - Backend",
        "location": "Pune, Maharashtra, India",
        "country": "India",
        "url": "https://careers.persistent.com/jobview/sample-12345",
        "description": (
            "We are looking for a backend developer with 2-4 years of experience building "
            "RESTful microservices using Java 17 and Spring Boot. You will design SQL schemas, "
            "write unit testing suites, maintain code quality, and ship via CI/CD pipelines "
            "using Jenkins. Great opportunity to collaborate with product engineering teams."
        ),
        "is_remote": False,
        "min_exp": None,
        "max_exp": None,
        "exp_text": "",
    }
    base.update(overrides)
    return Job(**base)


class FilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        cls.flt = JobFilter(cls.cfg["filters"])

    def test_valid_java_spring_boot_match_and_flags(self) -> None:
        res = self.flt.evaluate(make_job())
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res.city_display, "Pune")
        self.assertEqual(res.experience_display, "2-4 yrs")
        self.assertFalse(res.check_manually)
        self.assertEqual(res.flags, ["Java 17+", "microservices", "REST", "SQL", "CI/CD"])

    def test_rejects_javascript_only_even_with_spring_boot(self) -> None:
        job = make_job(
            description=(
                "We need a full stack engineer with 2-3 years of experience in JavaScript, "
                "TypeScript, React, and integrating with Spring Boot backend APIs. "
                "Bonus if you know SQL and REST services and modern web frameworks."
            )
        )
        self.assertIsNone(self.flt.evaluate(job))

    def test_accepts_java_alongside_javascript(self) -> None:
        job = make_job(
            description=(
                "Looking for 2-4 years experience in Java, JavaScript, React, and Spring Boot "
                "microservices with PostgreSQL and REST APIs. Collaborate with engineers daily "
                "on scalable cloud platforms and automated deployments."
            )
        )
        self.assertIsNotNone(self.flt.evaluate(job))

    def test_rejects_missing_spring_boot(self) -> None:
        job = make_job(
            description=(
                "Seeking a Java backend engineer with 2-3 years of experience in Core Java, "
                "Hibernate, SQL, and REST APIs. Work on enterprise banking services across "
                "distributed cloud systems with agile engineering teams."
            )
        )
        self.assertIsNone(self.flt.evaluate(job))

    def test_does_not_reject_on_maintain_or_testing_alone(self) -> None:
        job = make_job(
            description=(
                "Build and maintain Java and Spring Boot services. Experience: 3 years. "
                "Responsibilities include writing automated testing, maintaining documentation, "
                "code reviews, and collaborating with cross-functional engineers across Pune."
            )
        )
        res = self.flt.evaluate(job)
        self.assertIsNotNone(res)

    def test_rejects_qa_test_sdet_support_maintenance_titles(self) -> None:
        bad_titles = [
            "QA Engineer - Java Spring Boot",
            "Quality Assurance Lead",
            "SDET - Backend",
            "Test Automation Engineer",
            "Java Application Support Engineer",
            "Spring Boot Maintenance Developer",
        ]
        for title in bad_titles:
            with self.subTest(title=title):
                self.assertIsNone(self.flt.evaluate(make_job(title=title)))

    def test_title_exclude_respects_word_boundaries(self) -> None:
        job = make_job(title="Backend Engineer (Latest Platform, Attestation APIs)")
        self.assertIsNotNone(self.flt.evaluate(job))

    def test_rejects_excluded_description_phrases(self) -> None:
        phrases = [
            "Provide production support for banking apps.",
            "Handle L2 support tickets and escalations.",
            "Work on L1/L2/L3 support rotation.",
            "Assigned to a legacy maintenance project.",
            "Must be comfortable with rotational shifts.",
            "Role requires night shift availability.",
            "Participate in 24x7 on-call coverage.",
            "Available for 24/7 operations.",
        ]
        base_desc = (
            "Java and Spring Boot developer with 2-4 years experience building REST APIs "
            "and SQL queries for enterprise products and microservices platforms. "
        )
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIsNone(self.flt.evaluate(make_job(description=base_desc + phrase)))

    def test_experience_overlap_rules(self) -> None:
        cases = [
            (0.0, 2.0, True, "0-2 yrs"),
            (1.0, 3.0, True, "1-3 yrs"),
            (2.0, 5.0, True, "2-5 yrs"),
            (4.0, 6.0, True, "4-6 yrs"),
            (3.0, None, True, "3+ yrs"),
            (5.0, 8.0, False, None),
            (5.0, None, False, None),
            (0.0, 0.5, False, None),
            (None, None, True, "exp not stated"),
        ]
        for lo, hi, should_keep, expected_label in cases:
            with self.subTest(lo=lo, hi=hi):
                desc = (
                    "Build scalable Java and Spring Boot REST microservices with SQL and Docker "
                    "in a collaborative product engineering team using modern cloud tooling."
                )
                res = self.flt.evaluate(make_job(min_exp=lo, max_exp=hi, description=desc))
                if should_keep:
                    self.assertIsNotNone(res)
                    assert res is not None
                    self.assertEqual(res.experience_display, expected_label)
                else:
                    self.assertIsNone(res)

    def test_experience_ignores_company_history_blurb(self) -> None:
        job = make_job(
            description=(
                "For over 30+ years, our company has been delivering excellence to global clients. "
                "We are hiring a Java and Spring Boot engineer to build REST APIs, microservices, "
                "and SQL backends with modern cloud architecture and CI/CD pipelines."
            )
        )
        lo, hi = parse_experience(job)
        self.assertEqual((lo, hi), (None, None))
        self.assertEqual(format_experience(lo, hi), "exp not stated")
        res = self.flt.evaluate(job)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res.experience_display, "exp not stated")

    def test_cities_aliases_and_remote_india(self) -> None:
        self.assertEqual(self.flt.evaluate(make_job(location="Greater Noida, UP, India")).city_display, "Greater Noida")
        self.assertEqual(self.flt.evaluate(make_job(location="Noida, Uttar Pradesh, India")).city_display, "Noida")
        self.assertEqual(self.flt.evaluate(make_job(location="Gurgaon, Haryana, India")).city_display, "Gurugram")
        self.assertEqual(self.flt.evaluate(make_job(location="Bangalore, Karnataka, India")).city_display, "Bengaluru")
        self.assertEqual(self.flt.evaluate(make_job(location="Hyderabad, Telangana, India")).city_display, "Hyderabad")
        self.assertEqual(self.flt.evaluate(make_job(location="Mumbai, Maharashtra, India")).city_display, "Mumbai")
        self.assertEqual(
            self.flt.evaluate(make_job(location="Remote, India", is_remote=True)).city_display,
            "Remote (India)",
        )
        self.assertIsNone(self.flt.evaluate(make_job(location="Chennai, Tamil Nadu, India", is_remote=False)))
        self.assertIsNone(self.flt.evaluate(make_job(location="New York, NY, United States", country="United States", is_remote=True)))

    def test_truncated_description_fetches_full_before_filtering(self) -> None:
        job = make_job(description="Java and Spring Boot developer needed...")

        def fetcher(_j: Job) -> str:
            return (
                "Java and Spring Boot backend engineer with 2-4 years experience. "
                "Responsible for production support and rotational shift operations across teams."
            )

        self.assertIsNone(self.flt.evaluate(job, full_desc_fetcher=fetcher))

    def test_truncated_description_marks_check_manually_if_fetch_fails(self) -> None:
        job = make_job(description="Java and Spring Boot developer needed...")
        res = self.flt.evaluate(job, full_desc_fetcher=lambda _j: None)
        self.assertIsNotNone(res)
        assert res is not None
        self.assertTrue(res.check_manually)

    def test_truncated_unrelated_job_is_skipped(self) -> None:
        job = make_job(title="HR Business Partner", description="Short HR summary...")
        self.assertIsNone(self.flt.evaluate(job, full_desc_fetcher=lambda _j: None))


class StateAndNotifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        cls.flt = JobFilter(cls.cfg["filters"])

    def test_state_stores_only_hashes_and_last_run(self) -> None:
        job = make_job()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            save_state(path, [job.job_hash], run_time=datetime(2026, 12, 26, 3, 47, tzinfo=timezone.utc))
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(set(raw.keys()), {"last_run", "seen_hashes"})
            self.assertNotIn("Spring Boot", json.dumps(raw))
            self.assertNotIn(job.title, json.dumps(raw))
            hashes, last_run = load_state(path)
            self.assertEqual(hashes, {job.job_hash})
            self.assertIn("2026-12-26T03:47:00", last_run or "")

    def test_message_splitting_and_partial_delivery_confirmation(self) -> None:
        matches = []
        for i in range(6):
            j = make_job(posting_id=str(100 + i), title=f"Backend Developer Role {i} " + ("X" * 60))
            ev = self.flt.evaluate(j)
            assert ev is not None
            matches.append(ev)

        stats = [("Persistent Systems", 582, None), ("Thoughtworks", 0, "0 total jobs returned")]
        chunks = build_message_chunks(matches, stats, max_length=650, now_utc=datetime(2026, 12, 26, 3, 47, tzinfo=timezone.utc))
        self.assertGreater(len(chunks), 1)
        for ch in chunks:
            self.assertLessEqual(len(ch.text), 650)

        # Simulate first chunk delivered, remaining chunks failed
        responses = [(True, None)] + [(False, "Telegram HTTP 429")] * (len(chunks) - 1)
        with patch("tracker.notifier.send_telegram_message", side_effect=responses):
            report = deliver_chunks("dummy", "123", chunks)

        self.assertEqual(report.sent_chunks, 1)
        self.assertEqual(report.failed_chunks, len(chunks) - 1)
        self.assertEqual(report.confirmed_hashes, set(chunks[0].job_hashes))


if __name__ == "__main__":
    unittest.main()
