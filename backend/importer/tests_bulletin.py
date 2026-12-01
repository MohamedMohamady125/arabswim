"""Program/start-list bulletin parsing — day detection across formats."""
import os
from datetime import date

from django.test import TestCase

from importer.bulletin import ABBR_DATE_HEADER, _parse_date_to_iso, parse_bulletin

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))


class AbbrDateHeaderTests(TestCase):
    def test_matches_world_aquatics_session_header(self):
        m = ABBR_DATE_HEADER.match('1 DEC 2026 - 10:00')
        self.assertIsNotNone(m)
        self.assertEqual(_parse_date_to_iso(m), date(2026, 12, 1))

    def test_matches_each_day(self):
        self.assertEqual(_parse_date_to_iso(ABBR_DATE_HEADER.match('6 DEC 2026 - 09:30')), date(2026, 12, 6))

    def test_ignores_birthdate_midline(self):
        # a swimmer's birth date mid-row must NOT be read as a day header
        self.assertIsNone(ABBR_DATE_HEADER.match('0 0 GAO Jialian Candice HKG 28 JAN 2012 4:11.85'))

    def test_ignores_meet_range_full_month(self):
        self.assertIsNone(ABBR_DATE_HEADER.match('1 - 6 December 2026'))


class WorldAquaticsStartListTests(TestCase):
    """Regression on the real Beijing 2026 start list (6 days)."""
    PDF = os.path.join(REPO_ROOT, 'Beijing_2026_Start_Lists_Days_1-6.pdf')

    def test_events_span_all_six_days(self):
        if not os.path.exists(self.PDF):
            self.skipTest('Beijing start-list PDF not present')
        items = parse_bulletin(self.PDF, date(2026, 12, 1))
        days = {it['day'] for it in items}
        self.assertTrue(items)
        # the 6-day meet must not collapse onto day 1
        self.assertGreaterEqual(len(days), 5)
        self.assertEqual(max(days), 6)


class ExcelRowStatusTests(TestCase):
    """The rank cell must carry the file's own mark (HC / NC / DNS / DQ …)."""
    def _rs(self, has_time, time_cell, rank_cell, status_cell):
        from importer.parsers.detector import _row_status
        return _row_status(has_time, time_cell, rank_cell, status_cell)

    def test_nc_with_time_keeps_nc_label(self):
        # "N.C." (non classé) with a real time keeps "NC" — not relabelled "HC"
        self.assertEqual(self._rs(True, '27.10', 'N.C.', None), 'NC')

    def test_hc_with_time_is_hc(self):
        self.assertEqual(self._rs(True, '25.37', 'H.C.', None), 'HC')

    def test_no_time_status_words_from_file(self):
        self.assertEqual(self._rs(False, None, None, 'Disqual.'), 'Disqual.')
        self.assertEqual(self._rs(False, None, None, 'Frf n.d.'), 'Frf n.d.')
