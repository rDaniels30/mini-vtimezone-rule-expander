import unittest
from datetime import datetime, timedelta

from mini_vtimezone_rule_expander import (
    RuleExpansionError,
    Transition,
    expand_vtimezone,
    parse_rrule,
)


class ParseRruleTests(unittest.TestCase):
    def test_simple_rule(self):
        self.assertEqual(
            parse_rrule("FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU"),
            {"FREQ": "YEARLY", "BYMONTH": "3", "BYDAY": "-1SU"},
        )

    def test_empty_parts_are_ignored(self):
        self.assertEqual(
            parse_rrule("FREQ=YEARLY;;BYMONTH=10;"),
            {"FREQ": "YEARLY", "BYMONTH": "10"},
        )

    def test_duplicate_key_is_rejected(self):
        with self.assertRaises(RuleExpansionError):
            parse_rrule("FREQ=YEARLY;FREQ=MONTHLY")

    def test_missing_equals_is_rejected(self):
        with self.assertRaises(RuleExpansionError):
            parse_rrule("FREQ")


class ExpandVtimezoneTests(unittest.TestCase):
    def test_eu_dst_spring_forward(self):
        transitions = expand_vtimezone(
            dtstart="20240331T020000",
            rrule="FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU",
            tzoffsetfrom="+0100",
            start_year=2024,
            end_year=2025,
        )
        self.assertEqual(
            [t.dt for t in transitions],
            [datetime(2024, 3, 31, 2, 0, 0), datetime(2025, 3, 30, 2, 0, 0)],
        )
        self.assertTrue(all(t.offset_from_utc == timedelta(hours=1) for t in transitions))

    def test_eu_dst_fall_back(self):
        transitions = expand_vtimezone(
            dtstart="20241027T030000",
            rrule="FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU",
            tzoffsetfrom="+0200",
            start_year=2024,
            end_year=2024,
        )
        self.assertEqual(
            [t.dt for t in transitions],
            [datetime(2024, 10, 27, 3, 0, 0)],
        )
        self.assertEqual(transitions[0].offset_from_utc, timedelta(hours=2))

    def test_us_dst_second_sunday_in_march(self):
        transitions = expand_vtimezone(
            dtstart="20240310T020000",
            rrule="FREQ=YEARLY;BYMONTH=3;BYDAY=2SU",
            tzoffsetfrom="-0500",
            start_year=2024,
            end_year=2025,
        )
        self.assertEqual(
            [t.dt for t in transitions],
            [datetime(2024, 3, 10, 2, 0, 0), datetime(2025, 3, 9, 2, 0, 0)],
        )

    def test_us_dst_first_sunday_in_november(self):
        transitions = expand_vtimezone(
            dtstart="20241103T020000",
            rrule="FREQ=YEARLY;BYMONTH=11;BYDAY=1SU",
            tzoffsetfrom="-0400",
            start_year=2024,
            end_year=2025,
        )
        self.assertEqual(
            [t.dt for t in transitions],
            [datetime(2024, 11, 3, 2, 0, 0), datetime(2025, 11, 2, 2, 0, 0)],
        )

    def test_until_is_inclusive(self):
        transitions = expand_vtimezone(
            dtstart="20200329T020000",
            rrule="FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU;UNTIL=20220327T020000",
            tzoffsetfrom="+0100",
            start_year=2020,
            end_year=2025,
        )
        self.assertEqual(
            [t.dt for t in transitions],
            [
                datetime(2020, 3, 29, 2, 0, 0),
                datetime(2021, 3, 28, 2, 0, 0),
                datetime(2022, 3, 27, 2, 0, 0),
            ],
        )

    def test_until_before_dtstart_yields_nothing(self):
        transitions = expand_vtimezone(
            dtstart="20240331T020000",
            rrule="FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU;UNTIL=20230326T020000",
            tzoffsetfrom="+0000",
            start_year=2024,
            end_year=2024,
        )
        self.assertEqual(transitions, [])

    def test_requested_range_before_dtstart_is_empty(self):
        transitions = expand_vtimezone(
            dtstart="20240331T020000",
            rrule="FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU",
            tzoffsetfrom="+0100",
            start_year=2000,
            end_year=2023,
        )
        self.assertEqual(transitions, [])

    def test_range_is_clamped_to_dtstart_year(self):
        transitions = expand_vtimezone(
            dtstart="20240331T020000",
            rrule="FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU",
            tzoffsetfrom="+0100",
            start_year=2020,
            end_year=2025,
        )
        self.assertEqual(
            [t.dt for t in transitions],
            [
                datetime(2024, 3, 31, 2, 0, 0),
                datetime(2025, 3, 30, 2, 0, 0),
            ],
        )

    def test_bymonth_without_byday_uses_dtstart_day(self):
        transitions = expand_vtimezone(
            dtstart="20240415T120000",
            rrule="FREQ=YEARLY;BYMONTH=4,10",
            tzoffsetfrom="+0000",
            start_year=2024,
            end_year=2025,
        )
        self.assertEqual(
            [t.dt for t in transitions],
            [
                datetime(2024, 4, 15, 12, 0, 0),
                datetime(2024, 10, 15, 12, 0, 0),
                datetime(2025, 4, 15, 12, 0, 0),
                datetime(2025, 10, 15, 12, 0, 0),
            ],
        )

    def test_february_29_is_skipped_in_non_leap_years(self):
        transitions = expand_vtimezone(
            dtstart="20240229T000000",
            rrule="FREQ=YEARLY",
            tzoffsetfrom="+0000",
            start_year=2024,
            end_year=2025,
        )
        self.assertEqual(
            [t.dt for t in transitions],
            [datetime(2024, 2, 29, 0, 0, 0)],
        )

    def test_positive_ordinal_that_does_not_exist_is_skipped(self):
        transitions = expand_vtimezone(
            dtstart="20240105T000000",
            rrule="FREQ=YEARLY;BYMONTH=2;BYDAY=5FR",
            tzoffsetfrom="+0000",
            start_year=2024,
            end_year=2024,
        )
        self.assertEqual(transitions, [])

    def test_negative_offset_is_parsed(self):
        transitions = expand_vtimezone(
            dtstart="20240310T020000",
            rrule="FREQ=YEARLY;BYMONTH=3;BYDAY=2SU",
            tzoffsetfrom="-0530",
            start_year=2024,
            end_year=2024,
        )
        self.assertEqual(transitions[0].offset_from_utc, -timedelta(hours=5, minutes=30))

    def test_unsupported_freq_is_rejected(self):
        with self.assertRaises(RuleExpansionError):
            expand_vtimezone(
                dtstart="20240101T000000",
                rrule="FREQ=MONTHLY;BYMONTHDAY=1",
                tzoffsetfrom="+0000",
                start_year=2024,
                end_year=2024,
            )

    def test_unknown_rrule_part_is_rejected(self):
        with self.assertRaises(RuleExpansionError):
            expand_vtimezone(
                dtstart="20240101T000000",
                rrule="FREQ=YEARLY;BYHOUR=2",
                tzoffsetfrom="+0000",
                start_year=2024,
                end_year=2024,
            )

    def test_invalid_dtstart_is_rejected(self):
        with self.assertRaises(RuleExpansionError):
            expand_vtimezone(
                dtstart="not-a-date",
                rrule="FREQ=YEARLY",
                tzoffsetfrom="+0000",
                start_year=2024,
                end_year=2024,
            )

    def test_invalid_offset_is_rejected(self):
        with self.assertRaises(RuleExpansionError):
            expand_vtimezone(
                dtstart="20240101T000000",
                rrule="FREQ=YEARLY",
                tzoffsetfrom="+99",
                start_year=2024,
                end_year=2024,
            )

    def test_reversed_year_range_is_rejected(self):
        with self.assertRaises(RuleExpansionError):
            expand_vtimezone(
                dtstart="20240101T000000",
                rrule="FREQ=YEARLY",
                tzoffsetfrom="+0000",
                start_year=2025,
                end_year=2024,
            )

    def test_transition_is_frozen_dataclass(self):
        transition = Transition(datetime(2024, 1, 1), timedelta(0))
        with self.assertRaises(Exception):
            transition.dt = datetime(2025, 1, 1)


if __name__ == "__main__":
    unittest.main()
