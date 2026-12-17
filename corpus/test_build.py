"""Tests for corpus/build.py. Run with: python3 -m unittest discover -s corpus -v

Each test builds a tiny archive in the same layout the Legislature publishes, so the real
entry point (build.build) is what runs.
"""

import datetime
import json
import os
import tempfile
import unittest
import zipfile

import build
import check_built
import record_publish

NS = 'xmlns:caml="http://lc.ca.gov/legalservices/schemas/caml.1#"'
STAMP = "2026-12-11 01:00:00"


def caml(body: str) -> str:
    return f"<caml:Content {NS}>{body}</caml:Content>"


def q(value):
    """Quote a field the way the archive does: backticks, or bare NULL."""
    return "NULL" if value is None else f"`{value}`"


class Archive:
    """Collects rows and writes them as a pubinfo-style zip."""

    def __init__(self):
        self.sections, self.toc, self.toc_sections, self.lobs = [], [], [], {}
        self.codes = ["`EDC`\t`Education Code - EDC`", "`GOV`\t`Government Code - GOV`"]

    def node(self, path, level, sequence, heading, code="EDC"):
        fields = [q(code), q("1."), None, None, None, None, q(heading), q("Y"), q("LEG_ESI"),
                  STAMP, str(sequence), str(level), "1", q(path), q("Y"), None, None, None, None]
        self.toc.append("\t".join("NULL" if f is None else f for f in fields))

    def section(self, row_id, number, xml, *, history="Enacted by Stats. 1976, Ch. 1010.",
                effective=None, path="1.1", order=1, code="EDC", columns=None):
        lob = f"LAW_SECTION_TBL_{len(self.lobs) + 1}.lob"
        self.lobs[lob] = xml
        fields = [q(row_id), q(code), q(number), q("1976"), q("1010"), "NULL",
                  effective or "NULL", q("id_x"), q("1."), "NULL", "NULL", "NULL", "NULL",
                  q(history), lob, q("Y"), q("LEG_ESI"), STAMP]
        if columns is not None:
            fields = fields[:columns]
        self.sections.append("\t".join(fields))
        self.toc_sections.append("\t".join([
            q(row_id), q(code), q(path), q(number), str(order), q(number), q("1976"), q("1010"),
            "NULL", q("LEG_ESI"), STAMP, q("id_x"), "1"]))

    def write(self, directory):
        path = os.path.join(directory, "pubinfo.zip")
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("CODES_TBL.dat", "\n".join(self.codes) + "\n")
            archive.writestr("LAW_SECTION_TBL.dat", "\n".join(self.sections) + "\n")
            archive.writestr("LAW_TOC_TBL.dat", "\n".join(self.toc) + "\n")
            archive.writestr("LAW_TOC_SECTIONS_TBL.dat", "\n".join(self.toc_sections) + "\n")
            for name, xml in self.lobs.items():
                archive.writestr(name, xml)
        return path


def good_archive() -> Archive:
    archive = Archive()
    archive.node("1", 1, 1, "TITLE 1. GENERAL PROVISIONS [1. - 400.]")
    archive.node("1.1", 2, 2, "CHAPTER 3. English Learners [300. - 340.]")
    archive.section("EDC44000.19761010", "44000.", caml("<p>Definitions govern this part.</p>"),
                    order=3)
    archive.section(
        "EDC313.20266192", "313.", caml("<p>(a)<span class=\"EnSpace\"/>Old rule.</p>"),
        history=("Amended by Stats. 2026, Ch. 619, Sec. 2.   Effective September 27, 2026.   "
                 "Inoperative July 1, 2027, by its own provisions.   "
                 "Repealed as of January 1, 2028, by its own provisions."),
        effective="2026-09-27 00:00:00", order=1)
    archive.section(
        "EDC313.20266193", "313.", caml("<p>(a)<span class=\"EnSpace\"/>New rule.</p>"),
        history=("Repealed (in Sec. 2) and added by Stats. 2026, Ch. 619, Sec. 3.   "
                 "Effective September 27, 2026.   Operative July 1, 2027, by its own provisions."),
        effective="2026-09-27 00:00:00", order=2)
    # A row for another code must be ignored entirely, even though its markup is unknown.
    archive.section("GOV1.19431340", "1.", caml("<marquee>other code</marquee>"), code="GOV")
    return archive


class BuildCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.out = os.path.join(self.tmp, "public")

    def tearDown(self):
        self._tmp.cleanup()

    def run_build(self, archive, **kwargs):
        return build.build(archive.write(self.tmp), self.out, "EDC", **kwargs)

    def read(self, name):
        with open(os.path.join(self.out, name), encoding="utf-8") as handle:
            return json.load(handle)


class GoodBuild(BuildCase):
    def test_writes_sections_index_toc_and_meta(self):
        meta = self.run_build(
            good_archive(),
            headers={"etag": '"abc"', "last_modified": "Mon, 14 Dec 2026 05:22:27 GMT",
                     "url": "https://example.invalid/pubinfo_2027.zip"},
            now=datetime.datetime(2026, 12, 17, tzinfo=datetime.timezone.utc))
        self.assertEqual(meta["codes"]["EDC"]["sections"], 2)
        self.assertEqual(meta["codes"]["EDC"]["versions"], 3)
        self.assertEqual(meta["codes"]["EDC"]["sections_with_several_versions"], 1)
        self.assertEqual(meta["built_at"], "2026-12-17T00:00:00Z")
        self.assertEqual(self.read("meta.json"), meta)
        self.assertEqual(sorted(os.listdir(os.path.join(self.out, "edc"))),
                         ["313.json", "44000.json", "index.json", "toc.json"])

        section = self.read("edc/44000.json")
        self.assertEqual(section["section"], "44000")
        self.assertEqual(section["code_name"], "Education Code")
        self.assertTrue(section["url"].endswith("lawCode=EDC&sectionNum=44000."))
        self.assertEqual(section["source"]["archive_etag"], '"abc"')
        version = section["versions"][0]
        self.assertEqual(version["text"], "Definitions govern this part.")
        self.assertIsNone(version["effective_date"])
        self.assertEqual(version["hierarchy"],
                         ["TITLE 1. GENERAL PROVISIONS", "CHAPTER 3. English Learners"])

        self.assertEqual(self.read("edc/index.json")["sections"], ["313", "44000"])
        toc = self.read("edc/toc.json")["nodes"]
        self.assertEqual([node["path"] for node in toc], ["1", "1.1"])
        self.assertEqual(toc[1]["range"], ["300", "340"])
        self.assertEqual(toc[1]["sections"], ["313", "44000"])

    def test_every_version_of_a_section_is_kept_with_its_dates(self):
        self.run_build(good_archive())
        versions = self.read("edc/313.json")["versions"]
        self.assertEqual([v["id"] for v in versions], ["EDC313.20266192", "EDC313.20266193"])
        old, new = versions
        self.assertEqual(old["text"], "(a) Old rule.")
        self.assertEqual(old["effective_date"], "2026-09-27")
        self.assertEqual(old["inoperative_date"], "2027-07-01")
        self.assertEqual(old["repeal_date"], "2028-01-01")
        self.assertIsNone(old["operative_date"])
        self.assertEqual(new["operative_date"], "2027-07-01")
        self.assertIsNone(new["inoperative_date"])
        self.assertIn("Operative July 1, 2027", new["history"])

    def test_effective_date_comes_from_the_note_when_the_column_is_empty(self):
        archive = good_archive()
        archive.section("EDC101400.20248128", "101400.", caml("<p>Bond act.</p>"),
                        history=("Added by Stats. 2024, Ch. 81, Sec. 28.   (AB 247)   Approved in "
                                 "Proposition 2 at the November 5, 2024, election. "
                                 "Effective November 6, 2024."))
        self.run_build(archive)
        self.assertEqual(self.read("edc/101400.json")["versions"][0]["effective_date"],
                         "2024-11-06")

    def test_index_follows_the_table_of_contents_not_numeric_order(self):
        archive = Archive()
        archive.node("1", 1, 1, "PART 1. First [14002. - 14003.]")
        archive.node("2", 1, 2, "PART 2. Second [100. - 200.]")
        # The Legislature's order here is neither integer-parts nor decimal order.
        for order, number in enumerate(["14002", "14002.05", "14002.1", "14002.9", "14002.10"]):
            archive.section(f"EDC{number}.1", number + ".", caml("<p>x</p>"), path="1", order=order)
        archive.section("EDC150.1", "150.", caml("<p>x</p>"), path="2", order=1)
        # Not placed under any heading that exists: listed after everything else.
        archive.section("EDC7.1", "7.", caml("<p>x</p>"), path="9.9", order=1)
        meta = self.run_build(archive, min_placed_fraction=0.8)
        self.assertEqual(self.read("edc/index.json")["sections"],
                         ["14002", "14002.05", "14002.1", "14002.9", "14002.10", "150", "7"])
        self.assertEqual(meta["codes"]["EDC"]["versions_without_heading"], 1)

    def test_rebuild_replaces_the_previous_files(self):
        self.run_build(good_archive())
        smaller = Archive()
        smaller.node("1", 1, 1, "TITLE 1. GENERAL PROVISIONS [1. - 400.]")
        smaller.section("EDC1.19761010", "1.", caml("<p>Only section.</p>"), path="1")
        self.run_build(smaller)
        self.assertEqual(sorted(os.listdir(os.path.join(self.out, "edc"))),
                         ["1.json", "index.json", "toc.json"])


class Refusals(BuildCase):
    """Each of these must stop the build and leave any earlier output untouched."""

    def assert_refused(self, archive, message, **kwargs):
        self.run_build(good_archive())
        before = sorted(os.listdir(os.path.join(self.out, "edc")))
        with self.assertRaises(build.BuildError) as raised:
            self.run_build(archive, **kwargs)
        self.assertIn(message, str(raised.exception))
        self.assertEqual(sorted(os.listdir(os.path.join(self.out, "edc"))), before)
        self.assertEqual(sorted(os.listdir(self.out)), ["edc", "meta.json"])

    def test_unknown_element(self):
        archive = good_archive()
        archive.section("EDC5.19761010", "5.", caml("<p>See <marquee>this</marquee>.</p>"))
        self.assert_refused(archive, "EDC5.19761010: unknown element <marquee>")

    def test_unknown_span_class(self):
        archive = good_archive()
        archive.section("EDC5.19761010", "5.", caml('<p><span class="Strike">gone</span></p>'))
        self.assert_refused(archive, "unknown span class 'Strike'")

    def test_section_without_text(self):
        archive = good_archive()
        archive.section("EDC5.19761010", "5.", caml("<p><span class=\"EnSpace\"/></p>"))
        self.assert_refused(archive, "section has no text")

    def test_escaped_markup_in_text(self):
        archive = good_archive()
        archive.section("EDC5.19761010", "5.", caml("<p>&lt;p&gt;double escaped&lt;/p&gt;</p>"))
        self.assert_refused(archive, "markup survived conversion")

    def test_escaped_markup_of_any_tag_name(self):
        for body in ("See &lt;i&gt;this&lt;/i&gt;.", "&lt;h1&gt;Title&lt;/h1&gt;",
                     "&lt;unknown attr=\"1\"&gt;x&lt;/unknown&gt;", "line&lt;br/&gt;break",
                     "&lt;caml:Fraction&gt;"):
            with self.assertRaises(build.BuildError, msg=body) as raised:
                build.caml_to_text(caml(f"<p>{body}</p>"))
            self.assertIn("markup survived conversion", str(raised.exception))
        # A bare less-than sign in running text is not markup.
        self.assertEqual(build.caml_to_text(caml("<p>if a &lt; b and c &gt; d</p>")),
                         "if a < b and c > d")

    def test_missing_text_file(self):
        archive = good_archive()
        archive.section("EDC5.19761010", "5.", caml("<p>x</p>"))
        del archive.lobs[max(archive.lobs, key=lambda name: int(name.split("_")[-1][:-4]))]
        self.assert_refused(archive, "is not in the archive")

    def test_row_with_wrong_number_of_columns(self):
        archive = good_archive()
        archive.section("EDC5.19761010", "5.", caml("<p>x</p>"), columns=17)
        self.assert_refused(archive, "expected 18 columns, found 17")

    def test_section_number_that_is_not_numeric(self):
        archive = good_archive()
        archive.section("EDC5a.19761010", "5a.", caml("<p>x</p>"))
        self.assert_refused(archive, "is not digits separated by dots")

    def test_sharp_fall_in_section_count(self):
        self.assert_refused(good_archive(), "below the previous publish (100)",
                            previous_count=100)

    def test_too_many_files_for_the_static_limit(self):
        self.assert_refused(good_archive(), "exceeds the static file limit of 4", file_limit=4)

    def test_files_beside_the_code_folder_count_toward_the_limit(self):
        # 2 sections + index + toc + meta = 5 fits a limit of 5 until a landing page is added.
        self.run_build(good_archive(), file_limit=5)
        with open(os.path.join(self.out, "index.html"), "w") as handle:
            handle.write("landing page")
        with self.assertRaises(build.BuildError) as raised:
            self.run_build(good_archive(), file_limit=5)
        self.assertIn("6 files exceeds the static file limit of 5", str(raised.exception))

    def test_table_of_contents_that_places_no_section(self):
        archive = Archive()
        archive.node("1", 1, 1, "TITLE 1. GENERAL PROVISIONS [1. - 400.]")
        archive.section("EDC1.19761010", "1.", caml("<p>x</p>"), path="9.9")
        self.assert_refused(archive, "places only 0 of 1 sections")

    def test_table_of_contents_that_places_too_few_sections(self):
        archive = good_archive()
        for number in range(1000, 1010):
            archive.section(f"EDC{number}.1", f"{number}.", caml("<p>x</p>"), path="9.9")
        self.assert_refused(archive, "places only 2 of 12 sections")

    def test_code_missing_from_archive(self):
        archive = good_archive()
        with self.assertRaises(build.BuildError):
            build.build(archive.write(self.tmp), self.out, "ZZZ")

    def test_small_fall_in_section_count_is_allowed(self):
        # 2 sections against a previous 2: within the allowed 5%.
        self.run_build(good_archive(), previous_count=2)


class TextConversion(unittest.TestCase):
    def test_paragraphs_and_spacing(self):
        xml = caml('<p>(a)<span class="EnSpace"/>First.</p><p>(b)<span class="EmSpace"/>Second\n'
                   "\t\t\tline.</p>")
        self.assertEqual(build.caml_to_text(xml), "(a) First.\n\n(b) Second line.")

    def test_mixed_number_keeps_its_space(self):
        xml = caml("<p>equal to \n\t\t1<caml:Fraction><caml:Numerator>1</caml:Numerator>"
                   "<caml:Denominator>2</caml:Denominator></caml:Fraction> percent</p>")
        self.assertEqual(build.caml_to_text(xml), "equal to 1 1/2 percent")

    def test_table_rows_and_leaders(self):
        xml = caml('<p>Schedule:</p><table><colgroup><col width="1"/></colgroup><tbody>'
                   '<tr><td>2008–09<span class="DottedLeaders"/>$66,386,000</td></tr>'
                   '<tr><td><p>Pupils</p><p>Enrolled</p></td><td><p>Amount</p></td></tr>'
                   "</tbody></table><p>After.</p>")
        self.assertEqual(build.caml_to_text(xml),
                         "Schedule:\n\n2008–09 ... $66,386,000\n\nPupils Enrolled | Amount\n\nAfter.")

    def test_table_inside_a_paragraph(self):
        xml = caml("<p>Before<table><tr><td>cell</td></tr></table>after</p>")
        self.assertEqual(build.caml_to_text(xml), "Before\n\ncell\n\nafter")

    def test_small_caps_break_and_heading(self):
        xml = caml('<p>W<span class="SmallCaps">hereas</span>, first<br/>second</p>'
                   "<p><h1>FORM</h1></p><p>(<i>l</i>) item &amp; more</p>")
        self.assertEqual(build.caml_to_text(xml),
                         "WHEREAS, first\n\nsecond\n\nFORM\n\n(l) item & more")

    def test_doctype_is_refused(self):
        with self.assertRaises(build.BuildError):
            build.caml_to_text('<!DOCTYPE x [<!ENTITY a "b">]>' + caml("<p>&a;</p>"))


class HistoryDates(unittest.TestCase):
    """Every note below is a wording found in the December 2026 archive."""

    def test_inoperative_is_not_read_as_operative(self):
        dates = build.history_dates("Inoperative July 1, 2027, by its own provisions.")
        self.assertIsNone(dates["operative_date"])
        self.assertEqual(dates["inoperative_date"], "2027-07-01")
        self.assertFalse(dates["read_history"])

    def test_operative_wordings(self):
        for note in ("Operative July 1, 2027.",
                     "Operative July 1, 2027, by its own provisions.",
                     "Section operative July 1, 2027, pursuant to Section 5.",
                     "Deemed operative July 1, 2027, by Sec. 9 of Ch. 2.",
                     "Operative on July 1, 2027, pursuant to Section 5."):
            dates = build.history_dates(note)
            self.assertEqual(dates["operative_date"], "2027-07-01", note)
            self.assertFalse(dates["read_history"], note)

    def test_repeal_and_inoperative_wordings(self):
        for note in ("Repealed as of January 1, 2030, by its own provisions.",
                     "Repealed January 1, 2030, pursuant to Section 78084.",
                     "Repealed as of January 1, 2030, pursuant to Sec. 4.5."):
            self.assertEqual(build.history_dates(note)["repeal_date"], "2030-01-01", note)
        for note in ("Section inoperative July 1, 2046.", "Inoperative July 1, 2046.",
                     "Inoperative July 1, 2046, pursuant to Section 78084."):
            self.assertEqual(build.history_dates(note)["inoperative_date"], "2046-07-01", note)

    def test_statements_are_read_one_at_a_time(self):
        dates = build.history_dates(
            "Added by Stats. 2022, Ch. 54, Sec. 27.   (AB 183)   Effective June 30, 2022.   "
            "Inoperative March 15, 2029, pursuant to Section 78084.   "
            "Repealed January 1, 2030, pursuant to Section 78084.")
        self.assertEqual(dates, {"operative_date": None, "inoperative_date": "2029-03-15",
                                 "repeal_date": "2030-01-01", "read_history": False})

    def test_past_tense_operative_wording(self):
        dates = build.history_dates(
            "Became operative on July 1, 2000, pursuant to Sec. 13 of Ch. 1078.")
        self.assertEqual(dates["operative_date"], "2000-07-01")
        self.assertFalse(dates["read_history"])

    def test_timing_statements_without_one_plain_date_point_at_the_note(self):
        for note in (
            "Conditionally operative as prescribed by its own provisions.",
            "Repealed conditionally pursuant to Section 9 (if it becomes operative).",
            "Operative only if the condition in Sec. 4 of Ch. 9 is satisfied on or before "
            "January 1, 2030.",
            "Section inoperative July 1, 2046, or sooner as prescribed in subd. (c).",
            "Repealed on or before January 1, 2047, by its own provisions.",
            "Subdivision (c) inoperative July 1, 2030, by its own provisions.",
            "Inoperative on July 1, 2030, and will resume operation on July 1, 2031, by its "
            "own provisions.",
            "Operative after November 3, 2020, pursuant to Sec. 3 of Ch. 9.",
            "Operative July 1, 2015, pursuant to earlier satisfaction of condition in Sec. 9 "
            "of Ch. 2.",
            "Note: Operational condition applies to Article 10, commencing with Section 33430.",
            "See ongoing operational condition prescribed in Section 79227.",
            "Adding action may become inoperative under conditions prescribed by Stats. 2014, "
            "Ch. 47, Sec. 9.",
            "See the prevailing Section 17250.25 (added by Stats. 2022, Ch. 300).",
            "Superseded on operative date of amendment by Stats. 2023, Ch. 48.",
            "Applicable from January 1, 2019, by Sec. 9 of Ch. 2.",
            # None of these uses a word about operation, repeal or conditions that an
            # earlier version of the build looked for. They are flagged because they are
            # not on the list of routine lines.
            "Operation contingent upon funding, as described in Sec. 5 of Ch. 621.",
            "Implementation contingent upon funding, as prescribed by Sec. 6 of Ch. 1126.",
            "Note: See provision in Section 78218 making operation contingent upon funding.",
            "Note: This section provides for delayed operation of Chapter 4.5, commencing "
            "with Section 95010.",
            "See identical section added by Stats. 2000, Ch. 1021.",
            "See same-numbered section in Article 9, as added by Stats. 1989, Ch. 82.",
            "Amended by Stats. 2016, Ch. 470, Sec. 12, operative July 1, 2017.",
            "A sentence in a form the Legislature has never used before.",
        ):
            dates = build.history_dates(note)
            self.assertTrue(dates["read_history"], note)
            self.assertEqual([dates["operative_date"], dates["inoperative_date"],
                              dates["repeal_date"]], [None, None, None], note)

    def test_ordinary_notes_do_not_point_at_the_note(self):
        for note in ("Enacted by Stats. 1976, Ch. 1010.",
                     "Amended by Stats. 2026, Ch. 619, Sec. 2.   Effective September 27, 2026.",
                     "Repealed and added by Stats. 1996, Ch. 277, Sec. 2.   Effective July 1, 1996.",
                     "Repealed (in Sec. 2) and added by Stats. 2026, Ch. 619, Sec. 3.",
                     "See later operative version added by Sec. 3 of Stats. 2026, Ch. 619.",
                     "See later operative version, as amended by Sec. 4 of Stats. 2025, Ch. 7.",
                     "Added by Stats. 2024, Ch. 81, Sec. 28.   (AB 247)   Approved in "
                     "Proposition 2 at the November 5, 2024, election. Effective November 6, 2024.",
                     "Added November 8, 1988, by initiative Proposition 98, Sec. 10.",
                     "Amended (as added by Stats. 2024, Ch. 642, Sec. 2) by Stats. 2025, Ch. 483, "
                     "Sec. 2.   (SB 1 5x)",
                     "Added by renumbering Section 45 by Stats. 1998, Ch. 914, Sec. 5.",
                     "Note: This section was amended in Prop. 58 on Nov. 8, 2016.",
                     None):
            self.assertEqual(build.history_dates(note),
                             {"operative_date": None, "inoperative_date": None,
                              "repeal_date": None, "read_history": False}, note)

    def test_two_different_dates_of_one_kind_give_none(self):
        dates = build.history_dates("Operative July 1, 2027.   Operative January 1, 2028.")
        self.assertIsNone(dates["operative_date"])
        self.assertTrue(dates["read_history"])

    def test_stated_effective_date(self):
        self.assertEqual(build.stated_effective_date(
            "Added by Stats. 2022, Ch. 54.   Effective June 30, 2022."), "2022-06-30")
        self.assertIsNone(build.stated_effective_date("Enacted by Stats. 1976, Ch. 1010."))
        self.assertIsNone(build.stated_effective_date(
            "Effective June 30, 2022.   Effective July 1, 2023."))
        self.assertIsNone(build.stated_effective_date(
            "Effective on the fifth day after the Secretary of State files the statement."))

    def test_escaped_newline_in_a_field_is_decoded(self):
        self.assertEqual(build._unescape("a.\\n   b"), "a.\n   b")
        with self.assertRaises(build.BuildError):
            build._unescape("bad \\q escape")


class TextTiming(unittest.TestCase):
    def test_text_that_speaks_about_its_own_timing(self):
        for text in (
            "This section shall remain in effect only until January 1, 2016, and as of that "
            "date is repealed, unless a later enacted statute deletes or extends that date.",
            "(c) This section shall become operative on July 1, 2025.",
            "This article shall be operative only to the extent that federal funds are made "
            "available.",
            "(b) (2) Pursuant to that review, this section is repealed on January 1, 2019.",
            "The provisions of this chapter shall become\ninoperative on July 1, 2030.",
            "(b) This section shall become effective only when the longitudinal data on "
            "pupils can be disaggregated.",
            "(d) The operation of this section is subject to an appropriation being made for "
            "purposes of this section in the annual Budget Act or another statute.",
            "The implementation of this section is contingent upon an appropriation for its "
            "purposes in the annual Budget Act.",
            "(f) This part shall not be implemented by the system unless specifically "
            "authorized by a statute.",
            "(d) The Superintendent shall implement this section only in fiscal years in "
            "which sufficient funds have been appropriated.",
        ):
            self.assertTrue(build.text_states_timing(text), text)

    def test_ordinary_text(self):
        for text in (
            "Definitions govern the construction of this part.",
            "This section applies to charter schools. A report is due by July 1, 2027.",
            "The governing board shall adopt a policy. Any policy is operative on adoption.",
        ):
            self.assertFalse(build.text_states_timing(text), text)


class DeployGuard(BuildCase):
    def test_complete_build_passes(self):
        self.run_build(good_archive())
        self.assertEqual(check_built.problems(self.out, min_sections={}), [])

    def test_too_few_sections_for_the_code_is_refused(self):
        # The default floor is the real Education Code's, far above this two-section build.
        self.run_build(good_archive())
        self.assertIn("2 sections is fewer than the 10000 a complete build has",
                      check_built.problems(self.out)[0])
        self.assertEqual(check_built.main([self.out]), 1)

    def test_contents_cut_short_is_refused_even_when_the_build_allows_for_it(self):
        archive = good_archive()
        for number in range(1000, 1004):
            archive.section(f"EDC{number}.1", f"{number}.", caml("<p>x</p>"), path="9.9")
        # The damaged build counts its own unplaced sections, so that allowance alone
        # would let this through.
        meta = self.run_build(archive, min_placed_fraction=0)
        self.assertEqual(meta["codes"]["EDC"]["versions_without_heading"], 4)
        self.assertIn("toc.json places only 2 of 6 sections",
                      check_built.problems(self.out, min_sections={})[0])

    def test_checkout_without_a_build_is_refused(self):
        os.makedirs(self.out)
        with open(os.path.join(self.out, "index.html"), "w") as handle:
            handle.write("landing page")
        self.assertEqual(check_built.main([self.out]), 1)

    def test_missing_section_file_is_refused(self):
        self.run_build(good_archive())
        os.remove(os.path.join(self.out, "edc", "313.json"))
        self.assertIn("1 section files do not match index.json",
                      check_built.problems(self.out, min_sections={})[0])

    def test_missing_table_of_contents_is_refused(self):
        self.run_build(good_archive())
        os.remove(os.path.join(self.out, "edc", "toc.json"))
        self.assertIn("toc.json is missing", check_built.problems(self.out, min_sections={})[0])

    def test_table_of_contents_that_places_no_sections_is_refused(self):
        self.run_build(good_archive())
        path = os.path.join(self.out, "edc", "toc.json")
        toc = self.read("edc/toc.json")
        for node in toc["nodes"]:
            node["sections"] = []
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(toc, handle)
        self.assertIn("places only 0 of 2 sections",
                      check_built.problems(self.out, min_sections={})[0])

    def test_table_of_contents_naming_a_section_with_no_file_is_refused(self):
        self.run_build(good_archive())
        path = os.path.join(self.out, "edc", "toc.json")
        toc = self.read("edc/toc.json")
        toc["nodes"][1]["sections"].append("999")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(toc, handle)
        self.assertIn("toc.json names 1 sections that have no file",
                      check_built.problems(self.out, min_sections={})[0])

    def test_publish_record(self):
        meta = self.run_build(good_archive(), headers={"etag": '"abc"', "last_modified": "x"},
                              now=datetime.datetime(2026, 12, 17, tzinfo=datetime.timezone.utc))
        log = os.path.join(self.tmp, "log.jsonl")
        for _ in range(2):
            self.assertEqual(record_publish.main([os.path.join(self.out, "meta.json"), log]), 0)
        with open(log, encoding="utf-8") as handle:
            lines = [json.loads(line) for line in handle]
        self.assertEqual(len(lines), 1, "the same publish is recorded once")
        self.assertEqual(lines[0], {
            "published_at": "2026-12-17T00:00:00Z", "archive_last_modified": "x",
            "archive_etag": '"abc"',
            "codes": {"EDC": {"sections": 2, "versions": 3, "versions_marked_read_history": 0,
                              "versions_marked_read_text": 0}}})
        self.assertEqual(meta["codes"]["EDC"]["versions_marked_read_text"], 0)


class SectionOrder(unittest.TestCase):
    def test_fallback_order_for_sections_outside_the_contents(self):
        sections = ["44238.5", "313", "49423.5.1", "49423.5", "44238", "1000"]
        self.assertEqual(build.toc_order([], sections),
                         ["313", "1000", "44238", "44238.5", "49423.5", "49423.5.1"])


if __name__ == "__main__":
    unittest.main()
