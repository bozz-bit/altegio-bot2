import unittest
from datetime import date
from zoneinfo import ZoneInfo

from closing_policy import report_send_day
from watch_menu import source_report

TZ = ZoneInfo('Asia/Qyzylorda')


class NightReportDay(unittest.TestCase):
    def test_after_midnight_belongs_to_previous_day(self):
        # Юлдуз 16:00 on 08.12, report sent at 00:36 local (19:36 UTC).
        self.assertEqual(report_send_day('2026-12-08T19:36:10+00:00', TZ), date(2026, 12, 8))
        self.assertIn('Дата визита: 08.12.2026', source_report('Юлдуз\n16:00-18:00', '2026-12-08T19:36:10+00:00', TZ))

    def test_daytime_and_evening_keep_their_day(self):
        self.assertEqual(report_send_day('2026-12-09T03:00:00+00:00', TZ), date(2026, 12, 9))  # 08:00 local
        self.assertEqual(report_send_day('2026-12-09T02:50:00+00:00', TZ), date(2026, 12, 8))  # 07:50 local
        self.assertEqual(report_send_day('2026-12-09T18:50:00+00:00', TZ), date(2026, 12, 9))  # 23:50 local

    def test_written_date_still_wins(self):
        body = 'Шахинабону\nДата 08.12\n13:15'
        self.assertEqual(source_report(body, '2026-12-09T19:36:00+00:00', TZ), body)


if __name__ == '__main__':
    unittest.main()
