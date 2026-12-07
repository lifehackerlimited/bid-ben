"""Checks for the niche files, the per-niche Monday issue and the same-day alerts.

    python -m unittest discover -s tests
"""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from builder import alerts, issue, niches, notices, site, trades  # noqa: E402
from test_builder import fts, notice  # noqa: E402

TODAY = dt.date(2026, 11, 12)

SECURITY = r"""
# A made-up second niche, for the tests only.
name: Security and front of house
label: Security & reception      # the small heading
noun: security
summary: security guarding and reception
trades:
  security-guarding:
    name: Security guarding
    cpv: ['79713', '79714']
    title:
      - '\bsecurity guard'
      - '\bmanned guarding\b'
      - '\bkey ?holding\b'
    not_title: ['\bcyber', '\bsecurity (software|systems?)\b']
"""


class ReadingTheFiles(unittest.TestCase):
    def test_the_plain_yaml_the_files_use(self):
        got = niches.read_yaml("""
# a comment
name: Cleaning & grounds     # after a value
quoted: 'it''s # not a comment'
double: "two: words"
number: 5000
yes: true
nothing: []
codes: ['9091', '7731']
words:
  - cleaning          # with a comment
  - 'window clean\\w*'
para: >
  Several lines
  become one.
deep:
  one:
    two: three
same_indent_list:
- a
- b
""")
        self.assertEqual(got, {
            "name": "Cleaning & grounds", "quoted": "it's # not a comment", "double": "two: words", "number": 5000,
            "yes": True, "nothing": [], "codes": ["9091", "7731"], "words": ["cleaning", "window clean\\w*"],
            "para": "Several lines become one.", "deep": {"one": {"two": "three"}}, "same_indent_list": ["a", "b"]})

    def test_mistakes_are_reported_with_the_line(self):
        for text, part in (("a: 1\n\tb: 2", "tabs"), ("a: 1\na: 2", "twice"), ("a: 'open", "not closed"),
                           ("a:\n  - b: c", "plain values"), ("a: 1\n    b: 2", "unexpected indent"),
                           ("a: &anchor x", "isn't supported"), ("just some words", "key: value")):
            with self.assertRaises(niches.NicheError, msg=text) as e:
                niches.read_yaml(text, "niches/x.yaml")
            self.assertIn(part, str(e.exception))
            self.assertIn("niches/x.yaml, line", str(e.exception))

    def test_a_niche_file(self):
        n = niches.from_text("security", SECURITY)
        self.assertEqual((n["name"], n["label"], n["noun"], n["default"]),
                         ("Security and front of house", "Security & reception", "security", False))
        t = n["trades"]["security-guarding"]
        self.assertEqual(t["cpv"], ("79713", "79714"))
        self.assertEqual(t["title"], r"\bsecurity guard|\bmanned guarding\b|\bkey ?holding\b")
        self.assertEqual((t["noun"], t["niche"]), ("security guarding", "security"))

    def test_a_niche_file_that_cannot_work_is_refused(self):
        for slug, text, part in (
                ("security", "name: X", "trades"),
                ("security", "trades:\n  a:\n    name: A\n    title: ['x']", "name"),
                ("Security", SECURITY, "lower case"),
                ("2026-12-07", SECURITY, "starting with a letter"),
                ("security", SECURITY.replace(r"'\bkey ?holding\b'", "'(unclosed'"), "valid pattern"),
                ("security", SECURITY.replace("['79713', '79714']", "['guards']"), "CPV"),
                ("security", "name: X\ntrades:\n  a:\n    name: A", "nothing will ever match")):
            with self.assertRaises(niches.NicheError, msg=part) as e:
                niches.from_text(slug, text)
            self.assertIn(part, str(e.exception))

    def test_the_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with self.assertRaises(niches.NicheError):
                niches.load_all(folder)                                  # no files at all
            real = (niches.FOLDER / "cleaning-grounds.yaml").read_text(encoding="utf-8")
            (folder / "cleaning-grounds.yaml").write_text(real, encoding="utf-8")
            (folder / "a-security.yaml").write_text(SECURITY, encoding="utf-8")
            both = niches.load_all(folder)
            self.assertEqual(list(both), ["cleaning-grounds", "a-security"])      # the default one first
            (folder / "copy.yaml").write_text(SECURITY, encoding="utf-8")
            with self.assertRaises(niches.NicheError) as e:
                niches.load_all(folder)
            self.assertIn("belongs to one niche", str(e.exception))
            (folder / "copy.yaml").write_text(real.replace("  cleaning:", "  other-cleaning:", 1), encoding="utf-8")
            with self.assertRaises(niches.NicheError) as e:
                niches.load_all(folder)
            self.assertIn("default: true", str(e.exception))

    def test_the_files_in_the_repo_are_valid(self):
        found = niches.load_all()
        self.assertEqual(sum(1 for n in found.values() if n["default"]), 1)
        for n in found.values():
            self.assertTrue(n["name"] and n["label"] and n["noun"] and n["trades"])

    def test_agrees_with_a_real_yaml_reader(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML isn't installed (the builder doesn't need it)")
        for path in niches.FOLDER.glob("*.yaml"):
            text = path.read_text(encoding="utf-8")
            want = yaml.safe_load(text)
            want["subscriber"] = want["subscriber"].strip()
            self.assertEqual(niches.read_yaml(text), want, path.name)


class TwoNiches(unittest.TestCase):
    """With a second niche file, each niche gets its own issue of its own trades, and the first is untouched."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        security = niches.from_text("security", SECURITY)
        both = {**niches.NICHES, "security": security}
        all_trades = {slug: t for n in both.values() for slug, t in n["trades"].items()}
        self.patches = [mock.patch.object(site, "ROOT", root), mock.patch.object(site, "MANIFEST", root / "data" / "pages.json"),
                        mock.patch.object(issue, "ROOT", root), mock.patch.object(alerts, "ROOT", root),
                        mock.patch.dict(niches.NICHES, both), mock.patch.dict(trades.TRADES, all_trades),
                        mock.patch.object(trades, "ORDER", list(all_trades))]
        for p in self.patches:
            p.start()
        items = [notice("Grass cutting", ocid="a"),
                 notice("Security guarding for the civic offices", buyer="Deal Town Council", cpv=("79713000",),
                        value=60000, ocid="s"),
                 notices.from_release("fts", fts("Cyber security software", cpv=("48730000",), ocid="x"))]
        self.assertIsNone(items.pop())                              # not security guarding: not listed at all
        self.data = {"notices": {n["id"]: n for n in items}, "fetched_to": "2026-11-12"}

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def read(self, rel):
        return (Path(self.tmp.name) / rel).read_text(encoding="utf-8")

    def test_a_notice_is_matched_to_the_new_trade(self):
        self.assertEqual(trades.match_trades("Manned guarding", [], "services"), ["security-guarding"])
        self.assertEqual(trades.match_trades("Cyber security software", ["79713000"], "services"), [])
        self.assertEqual(sorted(n["trades"][0] for n in self.data["notices"].values()),
                         ["grounds-maintenance", "security-guarding"])

    def test_each_niche_gets_its_own_issue(self):
        monday = dt.date(2026, 11, 9)
        self.assertTrue(issue.due(TODAY))
        issue.build(self.data, monday, TODAY)
        self.assertTrue(issue.due(TODAY))                           # the second niche's is still to do
        self.assertFalse(issue.due(TODAY, "cleaning-grounds"))
        issue.build(self.data, monday, TODAY, niche="security")
        self.assertFalse(issue.due(TODAY))

        first = self.read("issues/2026-11-09/email.html")
        self.assertIn("Cleaning &amp; grounds · Monday edition", first)
        self.assertIn("Grass cutting", first)
        self.assertNotIn("Security guarding", first)
        self.assertEqual(json.loads(self.read("issues/latest.json"))["email"],
                         "https://bidben.betttech.co.uk/issues/2026-11-09/email.html")

        second = self.read("issues/security/2026-11-09/email.html")
        self.assertIn("Security &amp; reception · Monday edition", second)
        self.assertIn("Security guarding for the civic offices", second)
        self.assertNotIn("Grass cutting", second)
        self.assertIn("Information only.", second)
        self.assertIn("reply with the word <b>unsubscribe</b>", second)
        self.assertIn("security guarding and reception tenders", self.read("issues/security/2026-11-09/index.html"))
        latest = json.loads(self.read("issues/security/latest.json"))
        self.assertEqual(latest["email"], "https://bidben.betttech.co.uk/issues/security/2026-11-09/email.html")
        meta = json.loads(self.read("issues/security/2026-11-09/issue.json"))
        self.assertEqual((meta["niche"], meta["count"]), ("security", 1))

    def test_the_catalogue_tells_the_sender_which_trade_gets_which_issue(self):
        issue.write_catalogue()
        cat = json.loads(self.read("issues/niches.json"))
        self.assertEqual(cat["default"], "cleaning-grounds")
        self.assertEqual(cat["niches"]["cleaning-grounds"]["latest"], "https://bidben.betttech.co.uk/issues/latest.json")
        self.assertEqual(cat["niches"]["security"]["latest"], "https://bidben.betttech.co.uk/issues/security/latest.json")
        self.assertEqual(cat["niches"]["security"]["trades"], {"security-guarding": {"name": "Security guarding",
                                                                                      "noun": "security guarding"}})
        self.assertIn("window-cleaning", cat["niches"]["cleaning-grounds"]["trades"])

    def test_the_site_still_builds_and_lists_only_the_first_niches_issues(self):
        monday = dt.date(2026, 11, 9)
        issue.build(self.data, monday, TODAY)
        issue.build(self.data, monday, TODAY, niche="security")
        site.build(self.data, TODAY)
        self.assertEqual(self.read("issues/index.html").count("/issues/2026-11-09/"), 1)
        self.assertNotIn("/issues/security/", self.read("issues/index.html"))

    def test_alerts_carry_the_niche(self):
        got = {a["title"]: a for a in alerts.pick(self.data, dt.date(2026, 11, 5))}
        self.assertEqual(got["Security guarding for the civic offices"]["niches"], ["security"])
        self.assertEqual(got["Grass cutting"]["niches"], ["cleaning-grounds"])


class Alerts(unittest.TestCase):
    DAY = dt.date(2026, 11, 5)          # two days after the notices below were published

    def one(self, *args, **kw):
        n = notice(*args, **kw)
        return alerts.pick({"notices": {n["id"]: n}}, self.DAY)

    def test_a_small_parish_job_with_time_to_bid_is_a_strong_fit(self):
        (a,) = self.one("Grass cutting")
        self.assertGreaterEqual(a["score"], alerts.ALERT_SCORE)
        self.assertEqual((a["title"], a["buyer"]), ("Grass cutting", "Halstead Parish Council"))
        self.assertEqual(a["url"], "https://www.find-tender.service.gov.uk/Notice/1-2026")
        self.assertEqual((a["trades"], a["areas"], a["place"]), (["grounds-maintenance"], ["kent"], "Halstead, Kent"))
        self.assertIn("kent", a["covers"])

    def test_the_facts_are_copied_from_the_notice(self):
        """The deadline and the value are the official notice's own fields, never worked out or reworded."""
        release = fts("Grass cutting", value=28000, deadline="2026-11-20T17:00:00Z")
        n = notices.from_release("fts", release)
        notices.locate(n, {})
        (a,) = alerts.pick({"notices": {n["id"]: n}}, self.DAY)
        self.assertEqual(dt.datetime.fromisoformat(a["deadline"]),
                         dt.datetime.fromisoformat(release["tender"]["tenderPeriod"]["endDate"].replace("Z", "+00:00")))
        self.assertEqual(a["value_gbp"], release["tender"]["value"]["amount"])
        self.assertIn("£28,000", a["value"])
        self.assertEqual(a["deadline_text"], "Fri 20 Nov, 17:00")

    def test_what_never_alerts(self):
        self.assertEqual(self.one("Grass cutting", deadline="2026-11-09T17:00:00Z"), [], "closes in four days")
        self.assertEqual(self.one("Grass cutting", deadline=None), [], "no deadline to state")
        self.assertEqual(self.one("Grass cutting", published="2026-10-20T09:00:00Z"), [], "not new")
        self.assertEqual(self.one("Grass cutting", desc="Staff will transfer under TUPE."), [], "TUPE")
        self.assertEqual(self.one("Grass cutting framework"), [], "a framework")
        self.assertEqual(self.one("Cleaning services", buyer="Milton Keynes City Council", cpv=("90910000",),
                                  value=4500000), [], "large")
        self.assertEqual(self.one("Grass cutting", deadline="2027-06-30T17:00:00Z"), [],
                         "a deadline after the start date is probably a mistake in the notice")
        self.assertEqual(self.one("Grass cutting", buyer="Crown Commercial Service", regions=("UK",), buyer_region="",
                                  postcode=""), [], "no place to state")
        gone = dict(notice("Grass cutting"), status="awarded")
        self.assertEqual(alerts.pick({"notices": {gone["id"]: gone}}, self.DAY), [], "already awarded")

    def test_the_score_is_out_of_100_and_explained(self):
        n = notice("Grass cutting")
        points, why = alerts.score(n, notices.assess(n, self.DAY))
        self.assertTrue(alerts.ALERT_SCORE <= points <= 100)
        self.assertIn("a parish or town council, the easiest first public contract", why)
        weaker = notice("Office cleaning", buyer="Acme Facilities Ltd", cpv=("90919200",), value=None)
        self.assertLess(alerts.score(weaker, notices.assess(weaker, self.DAY))[0], alerts.ALERT_SCORE)

    def test_the_same_tender_on_both_feeds_alerts_once(self):
        a = notice("Grass cutting", ocid="one")
        b = dict(notice("Grass cutting", ocid="two"), src="cf", id="cf:two")
        got = alerts.pick({"notices": {a["id"]: a, b["id"]: b}}, self.DAY)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["key"], "grass cutting|halstead parish council")

    def test_the_file(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(alerts, "ROOT", Path(tmp)):
            n = notice("Grass cutting")
            made = alerts.build({"notices": {n["id"]: n}}, self.DAY)
            feed = json.loads((Path(tmp) / "alerts" / "latest.json").read_text(encoding="utf-8"))
        self.assertEqual(made, {"count": 1})
        self.assertEqual((feed["built"], feed["threshold"], len(feed["alerts"])), ("2026-11-05", alerts.ALERT_SCORE, 1))
        self.assertIn("Open Government Licence v3.0", feed["source"])
        self.assertEqual(feed["area_names"]["kent"], "Kent")


if __name__ == "__main__":
    unittest.main()
