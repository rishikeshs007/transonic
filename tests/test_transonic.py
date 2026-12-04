import json
import re
import sys
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import collect_jobs as collector

EXPECTED_COMPANIES = {
    "Skyroot Aerospace",
    "Agnikul Cosmos",
    "Pixxel",
    "Digantara",
    "Aereo",
    "Astrome Technologies",
    "XDLINX Space Labs",
    "SatSure",
    "Manastu Space",
    "GalaxEye",
}


class StartupWatchlistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.companies_config = json.loads((ROOT / "config/companies.json").read_text(encoding="utf-8"))
        cls.companies = cls.companies_config["companies"]
        cls.jobs_data = json.loads((ROOT / "data/jobs.json").read_text(encoding="utf-8"))
        cls.jobs = cls.jobs_data["jobs"]
        cls.bootstrap = json.loads((ROOT / "data/bootstrap_jobs.json").read_text(encoding="utf-8"))["jobs"]
        cls.sources = json.loads((ROOT / "config/sources.json").read_text(encoding="utf-8"))

    def test_exact_ten_named_private_startups(self):
        names = {company["name"] for company in self.companies}
        self.assertEqual(len(self.companies), 10)
        self.assertEqual(names, EXPECTED_COMPANIES)

    def test_no_government_or_psu_companies_or_sources(self):
        forbidden = {"ISRO", "DRDO", "HAL", "Hindustan Aeronautics", "Bharat Electronics", "BDL"}
        company_names = {company["name"] for company in self.companies}
        source_companies = {
            source.get("company")
            for source in self.sources.get("india_web_sources", []) + self.sources.get("direct_sources", [])
        }
        self.assertFalse(company_names & forbidden)
        self.assertTrue(source_companies.issubset(EXPECTED_COMPANIES))
        self.assertFalse(any("government" in str(source).lower() or "psu" in str(source).lower()
                             for source in self.sources.get("india_web_sources", []) + self.sources.get("direct_sources", [])))

    def test_each_startup_has_visible_openings(self):
        self.assertEqual({job["company"] for job in self.jobs}, EXPECTED_COMPANIES)
        for company in EXPECTED_COMPANIES:
            count = sum(job["company"] == company for job in self.jobs)
            self.assertGreaterEqual(count, 1, company)
        self.assertEqual(len(self.jobs), 74)

    def test_all_openings_have_real_titles_and_source_links(self):
        forbidden_titles = {"build fast, test faster", "build fast test faster", "test faster"}
        for job in self.jobs:
            title = job["title"].strip()
            self.assertGreaterEqual(len(title), 4, job)
            self.assertIsNone(re.fullmatch(r"(?:job\s*)?\d+[.)]?", title, re.I), job)
            self.assertNotIn(title.casefold().strip(" .!—–-"), forbidden_titles, job)
            self.assertTrue(job["url"].startswith("https://"), job)
            self.assertTrue(job.get("source"), job)
            self.assertTrue(job.get("source_type"), job)

    def test_jd_availability_is_never_fabricated(self):
        allowed = {"full_summary", "overview", "role_index", "title_only", "not_exposed"}
        summary_statuses = {"full_summary", "overview"}
        for job in self.jobs:
            status = job["jd_status"]
            self.assertIn(status, allowed, job)
            if status in summary_statuses:
                self.assertGreaterEqual(len(job.get("jd_summary", "")), 70, job)
            else:
                self.assertEqual(job.get("jd_summary", ""), "", job)
                self.assertEqual(job.get("jd_bullets", []), [], job)

    def test_manastu_has_eight_detailed_official_role_summaries(self):
        roles = [job for job in self.jobs if job["company"] == "Manastu Space"]
        self.assertEqual(len(roles), 8)
        for role in roles:
            self.assertEqual(role["jd_status"], "full_summary", role)
            self.assertGreaterEqual(len(role["jd_summary"]), 100, role)
            self.assertIn("manastuspace.com/careers", role["url"], role)
            self.assertIn("official", role["source_type"].lower(), role)

    def test_no_duplicate_company_title_location(self):
        keys = [(job["company"].casefold(), job["title"].casefold(), job["location"].casefold()) for job in self.jobs]
        self.assertEqual(len(keys), len(set(keys)))

    def test_publisher_date_is_separate_from_collection_dates(self):
        for job in self.jobs:
            self.assertTrue(job.get("snapshot_checked_at"), job)
            self.assertTrue(job.get("first_seen_at"), job)
            if not job.get("date_posted"):
                self.assertTrue(job.get("posted_label"), job)
                self.assertNotEqual(job.get("posted_label"), job.get("first_seen_at"), job)

    def test_bootstrap_snapshot_matches_visible_index(self):
        self.assertEqual({(x["company"], x["title"]) for x in self.bootstrap},
                         {(x["company"], x["title"]) for x in self.jobs})

    def test_no_newspace_or_linkedin_scraper_is_configured(self):
        all_config = json.dumps(self.sources).casefold()
        self.assertNotIn("newspace research", all_config)
        self.assertIn('"automation": "disabled"', all_config)
        self.assertNotIn("linkedin scraper", all_config)

    def test_region_widget_is_not_an_ordinal_list(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "app.js").read_text(encoding="utf-8")
        soup = BeautifulSoup(html, "html.parser")
        region = soup.find(id="region-list")
        self.assertIsNotNone(region)
        self.assertEqual(region.name, "div")
        self.assertIn('`<div class="region-row">', js)
        self.assertNotIn('<ol class="region', js)
        self.assertNotIn('value="recent">Recently posted', html)

    def test_every_company_has_a_configured_source(self):
        configured = {
            source.get("company")
            for source in self.sources.get("india_web_sources", []) + self.sources.get("direct_sources", [])
            if source.get("enabled", True)
        }
        self.assertEqual(configured, EXPECTED_COMPANIES)


class CollectorParserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.companies_config = json.loads((ROOT / "config/companies.json").read_text(encoding="utf-8"))
        cls.aliases = collector.discover_company_aliases(cls.companies_config)

    def test_numeric_scraped_title_is_rejected(self):
        raw = {"title": "2.", "company": "Skyroot Aerospace", "location": "Hyderabad, India", "url": "https://example.com/job"}
        self.assertIsNone(collector.normalize_job(raw, "test", "official company careers page", self.aliases,
                                                  "Skyroot Aerospace", country_default="India", india_only=True))

    def test_marketing_slogan_is_rejected(self):
        raw = {"title": "Build fast, test faster", "company": "Skyroot Aerospace", "location": "Hyderabad, India", "url": "https://example.com/job"}
        self.assertIsNone(collector.normalize_job(raw, "test", "official company careers page", self.aliases,
                                                  "Skyroot Aerospace", country_default="India", india_only=True))

    def test_manastu_public_role_page_parser_extracts_roles_and_real_jd_text(self):
        html = """
        <main>
          <h3>Lead Instrumentation Engineer – Propulsion Testing</h3>
          <p>Full Time</p><p>Navi Mumbai, India</p>
          <h4>Role Objective</h4>
          <p>Own instrumentation and data acquisition systems for propulsion testing, including sensors, signal conditioning and test-cell integration.</p>
          <h4>Key Responsibilities</h4>
          <ul><li>Develop DAQ architecture and instrumentation plans for propulsion test campaigns.</li></ul>
          <h3>Pressure Vessel Development Lead</h3>
          <p>Full Time</p><p>Navi Mumbai, India</p>
          <h4>Role Overview</h4>
          <p>Lead metallic propellant tank design, structural analysis and qualification for satellite propulsion applications.</p>
          <h4>Qualifications</h4>
          <p>Experience with pressure vessel codes and finite element analysis.</p>
        </main>
        """
        source = {
            "company": "Manastu Space",
            "url": "https://manastuspace.com/careers",
            "source_label": "Manastu Space Careers",
            "source_type": "official employer careers page",
            "industry": "Space propulsion and aerospace engineering",
            "location_default": "Navi Mumbai, Maharashtra, India",
        }
        raw_rows = collector.parse_role_headings(BeautifulSoup(html, "html.parser"), source)
        self.assertEqual(len(raw_rows), 2)
        self.assertEqual(raw_rows[0]["title"], "Lead Instrumentation Engineer – Propulsion Testing")
        self.assertIn("DAQ architecture", raw_rows[0]["description"])
        normalized = collector.normalize_job(
            raw_rows[0], source["source_label"], source["source_type"], self.aliases,
            "Manastu Space", country_default="India", india_only=True,
            source_page_url=source["url"],
        )
        self.assertIsNotNone(normalized)
        self.assertEqual(normalized["jd_status"], "full_summary")
        self.assertIn("instrumentation and data acquisition systems", normalized["jd_summary"].lower())
        self.assertNotIn("Full Time", normalized["jd_summary"])

    def test_kula_rss_parser_extracts_title_description_and_url(self):
        xml = """<?xml version='1.0'?><rss version='2.0'><channel><item><title>GNC Engineer</title><link>https://careers.kula.ai/digantara/123-gnc</link><description>Build orbit determination systems</description><pubDate>Wed, 02 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>"""
        rows = collector.parse_kula_rss(xml, "Digantara", "https://careers.kula.ai/digantara/feed")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "GNC Engineer")
        self.assertIn("orbit determination", rows[0]["description"])
        self.assertEqual(rows[0]["url"], "https://careers.kula.ai/digantara/123-gnc")

    def test_deduplicate_prefers_official_source_and_keeps_jd_summary(self):
        jobs = [
            {"id": "external-1", "title": "Avionics Engineer", "company": "Skyroot Aerospace", "location": "Hyderabad", "url": "https://example.com", "source_type": "third-party job board", "skills": ["C++"]},
            {"id": "official-1", "title": "Avionics Engineer", "company": "Skyroot Aerospace", "location": "Hyderabad", "url": "https://skyroot.in/job", "source_type": "official company ATS"},
            {"id": "bootstrap-1", "title": "Avionics Engineer", "company": "Skyroot Aerospace", "location": "Hyderabad", "url": "https://skyroot.in/job", "source_type": "official company ATS", "jd_summary": "Design avionics for launch vehicles", "jd_bullets": ["PCB design"]},
        ]
        result = collector.deduplicate(jobs)
        self.assertEqual(len(result), 1)
        self.assertIn("official", result[0]["source_type"])
        self.assertEqual(result[0]["jd_summary"], "Design avionics for launch vehicles")

    def test_companies_are_canonicalised_to_watchlist(self):
        config = json.loads((ROOT / "config/companies.json").read_text(encoding="utf-8"))
        self.assertEqual(collector.canonical_company_name("Astrome Technologies Pvt Ltd", config), "Astrome Technologies")

    def test_empty_ats_response_does_not_mark_company_feed_complete(self):
        source_config = {
            "direct_sources": [{
                "company": "Astrome Technologies", "ats": "workable", "account": "astrome-technologies",
                "url": "https://apply.workable.com/astrome-technologies/", "enabled": True,
                "complete_feed": True,
            }]
        }
        from unittest.mock import patch
        with patch.object(collector, "collect_workable", return_value=[]):
            jobs, successes, errors, complete = collector.collect_direct_sources(source_config, self.aliases, 1)
        self.assertEqual(jobs, [])
        self.assertEqual(successes, 1)
        self.assertEqual(errors, [])
        self.assertEqual(complete, set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
