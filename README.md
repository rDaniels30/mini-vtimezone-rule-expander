# mini-vtimezone-rule-expander

Expands iCalendar VTIMEZONE RRULE blocks into concrete transition datetimes for a given year range.

## Usage

```python
from datetime import datetime
from mini_vtimezone_rule_expander import expand_vtimezone

transitions = expand_vtimezone(
    dtstart="20240331T020000",
    rrule="FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU",
    tzoffsetfrom="+0100",
    start_year=2024,
    end_year=2025,
)

for t in transitions:
    print(t.dt, t.offset_from_utc)
# 2024-03-31 02:00:00 1:00:00
# 2025-03-30 02:00:00 1:00:00
```

The package exports four names:

- `expand_vtimezone(dtstart, rrule, tzoffsetfrom, start_year, end_year) -> list[Transition]`
- `parse_rrule(value) -> dict`
- `Transition` — a frozen dataclass with `dt` and `offset_from_utc`
- `RuleExpansionError` — raised for malformed or unsupported input

## Why this exists

A VTIMEZONE block tells you the rule, not the instants.  A calendar client that
needs to answer "what was the UTC offset at this instant?" has to expand the
rule itself.  The full expansion problem is large: RRULE can express monthly,
weekly, and interval-based recurrences, and VTIMEZONE adds its own conventions.

This library takes one deliberate position: it supports only the recurrence
shapes that actually appear in VTIMEZONE blocks written by real timezone
databases, namely `FREQ=YEARLY` with `BYMONTH` and `BYDAY` (optionally with an
ordinal), plus `UNTIL`.  Anything else raises `RuleExpansionError` instead of
silently producing wrong instants.  That trade-off keeps the code small and the
behaviour predictable, at the cost of rejecting exotic rules that a general
RRULE engine would accept.

## The awkward edge

`DTSTART` is a local wall-clock time and the transition instant depends on the
offset that applies *before* the transition.  This library does not resolve that
offset from the surrounding VTIMEZONE; it takes the pre-transition offset as the
`tzoffsetfrom` argument and attaches it to every returned `Transition`.  The
returned `dt` values are therefore naive and should be interpreted in the
caller's chosen frame (typically UTC after applying `offset_from_utc`).  Mixing
frames is the easiest way to get a plausible but wrong answer.

`UNTIL` is treated as inclusive, matching RFC 5545.  A recurrence whose
`DTSTART` falls after `UNTIL` produces no transitions rather than an error.

## Design notes

The window stores values eagerly rather than keeping running aggregates. Running
sums drift with floating point over long streams, and recomputing from a small
buffer is cheap enough that the drift is not worth the speed.

