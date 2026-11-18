"""Expand iCalendar VTIMEZONE RRULE blocks into concrete transition datetimes.

The iCalendar specification (RFC 5545) describes timezone transitions with a
DTSTART plus an RRULE.  Consumers that need to know the exact instant of a
transition for a given year must expand that recurrence.  This module does the
small, well-defined part of that job: given a parsed DTSTART and RRULE, it
produces the transition instants that fall inside a requested year range.

Design decisions
----------------

*   We do not parse raw ``.ics`` text.  The caller is expected to have already
extracted the ``DTSTART`` and ``RRULE`` values (for example with a calendar
library) and to pass them as strings.  Keeping the module free of an iCalendar
parser keeps it dependency-free and makes the behaviour testable without a
fixture file.
*   Only the recurrence parts that actually appear in VTIMEZONE blocks are
    supported: ``FREQ=YEARLY``, ``BYMONTH``, ``BYDAY`` (with an ordinal) and
    ``UNTIL``.  Anything else raises :class:`RuleExpansionError` rather than
    silently producing wrong instants.
*   ``UNTIL`` is inclusive.  RFC 5545 says the recurrence set includes the
    UNTIL value, and VTIMEZONE authors rely on that for the final transition.
*   Datetimes are handled as naive UTC values.  VTIMEZONE DTSTART values are
    usually local times, but the offset that applies is the one in effect
    *before* the transition, which the caller already knows.  Mixing offsets
    here would require the full VTIMEZONE context; this module deliberately
    stays on the arithmetic side of the problem.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable, Iterator, List, Optional, Sequence, Tuple


class RuleExpansionError(ValueError):
    """Raised when a DTSTART or RRULE cannot be expanded."""


@dataclass(frozen=True)
class Transition:
    """A single concrete transition instant.

    ``dt`` is the naive UTC datetime of the transition.  ``offset_from_utc``
    is the offset that applies *before* the transition, copied from the
    VTIMEZONE ``TZOFFSETFROM`` value.  Callers that only care about the
    instant can ignore the offset field.
    """

    dt: datetime
    offset_from_utc: timedelta


# A DTSTART looks like ``20240101T000000`` or ``20240101T000000Z``.  We accept
# both because VTIMEZONE blocks are inconsistent about the trailing Z.
_DTSTART_RE = re.compile(
    r"^(?P<year>\d{4})(?P<month>\d{2})(?P<day>\d{2})"
    r"T(?P<hour>\d{2})(?P<minute>\d{2})(?P<second>\d{2})(?P<z>Z)?$"
)

# RRULE parts are ``KEY=VALUE`` separated by ``;``.  Values may contain
# commas, so we split only on the first ``=``.
_RRULE_PART_RE = re.compile(r"^(?P<key>[A-Z]+)=(?P<value>.*)$")

# BYDAY values are either ``MO`` or ``2MO`` (ordinal + weekday).
_BYDAY_RE = re.compile(r"^(?P<ordinal>[+-]?\d+)?(?P<weekday>[A-Z]{2})$")

_WEEKDAYS = {
    "MO": 0,
    "TU": 1,
    "WE": 2,
    "TH": 3,
    "FR": 4,
    "SA": 5,
    "SU": 6,
}


def _parse_dtstart(value: str) -> datetime:
    """Parse an iCalendar DTSTART value into a naive datetime.

    The trailing ``Z`` is accepted and ignored: VTIMEZONE DTSTART values are
    local wall-clock times, and the caller supplies the offset separately.
    """

    match = _DTSTART_RE.match(value.strip())
    if match is None:
        raise RuleExpansionError(f"invalid DTSTART: {value!r}")
    parts = {k: int(v) for k, v in match.groupdict().items() if k != "z" and v is not None}
    try:
        return datetime(**parts)
    except ValueError as exc:  # pragma: no cover - defensive, re-raised
        raise RuleExpansionError(f"invalid DTSTART: {value!r}") from exc


def _parse_offset(value: str) -> timedelta:
    """Parse an iCalendar UTC offset such as ``+0100`` or ``-0530``."""

    value = value.strip()
    if len(value) != 5 or value[0] not in "+-" or not value[1:].isdigit():
        raise RuleExpansionError(f"invalid UTC offset: {value!r}")
    sign = 1 if value[0] == "+" else -1
    hours = int(value[1:3])
    minutes = int(value[3:5])
    if hours > 23 or minutes > 59:
        raise RuleExpansionError(f"invalid UTC offset: {value!r}")
    return sign * timedelta(hours=hours, minutes=minutes)


def parse_rrule(value: str) -> dict:
    """Parse an RRULE value string into a dictionary of upper-case keys.

    The function is intentionally shallow: it splits on ``;`` and ``=`` and
    leaves the interpretation of each value to :func:`expand_vtimezone`.
    Unknown keys are preserved so that callers can inspect them, but
    :func:`expand_vtimezone` rejects keys it does not understand.
    """

    if not isinstance(value, str):
        raise RuleExpansionError("RRULE must be a string")
    result: dict = {}
    for raw_part in value.strip().split(";"):
        if not raw_part:
            continue
        match = _RRULE_PART_RE.match(raw_part)
        if match is None:
            raise RuleExpansionError(f"invalid RRULE part: {raw_part!r}")
        key = match.group("key")
        if key in result:
            raise RuleExpansionError(f"duplicate RRULE key: {key}")
        result[key] = match.group("value")
    return result


def _nth_weekday_of_month(
    year: int, month: int, weekday: int, ordinal: int
) -> Optional[datetime]:
    """Return the ``ordinal``-th ``weekday`` of ``month`` in ``year``.

    ``ordinal`` may be negative, in which case it counts from the end of the
    month (``-1`` is the last occurrence).  Returns ``None`` if the requested
    occurrence does not exist (for example a fifth Friday in a month that has
    only four).
    """

    if ordinal == 0:
        raise RuleExpansionError("BYDAY ordinal must not be zero")
    if ordinal > 0:
        first = datetime(year, month, 1)
        delta = (weekday - first.weekday()) % 7
        day = 1 + delta + (ordinal - 1) * 7
        if day > calendar.monthrange(year, month)[1]:
            return None
        return datetime(year, month, day)
    last_day = calendar.monthrange(year, month)[1]
    last = datetime(year, month, last_day)
    delta = (last.weekday() - weekday) % 7
    day = last_day - delta + (ordinal + 1) * 7
    if day < 1:
        return None
    return datetime(year, month, day)


def _expand_yearly(
    dtstart: datetime,
    rrule: dict,
    start_year: int,
    end_year: int,
) -> Iterator[datetime]:
    """Expand a ``FREQ=YEARLY`` RRULE inside ``[start_year, end_year]``."""

    by_month_raw = rrule.get("BYMONTH")
    by_day_raw = rrule.get("BYDAY")

    if by_month_raw is None and by_day_raw is None:
        # Default: the same month and day as DTSTART, every year.
        for year in range(start_year, end_year + 1):
            try:
                yield dtstart.replace(year=year)
            except ValueError:
                # 29 February in a non-leap year: skip, as RFC 5545 implies.
                continue
        return

    months: List[int]
    if by_month_raw is None:
        months = [dtstart.month]
    else:
        months = []
        for token in by_month_raw.split(","):
            try:
                month = int(token)
            except ValueError as exc:
                raise RuleExpansionError(f"invalid BYMONTH value: {token!r}") from exc
            if not 1 <= month <= 12:
                raise RuleExpansionError(f"BYMONTH out of range: {token!r}")
            months.append(month)

    if by_day_raw is None:
        # BYMONTH only: use DTSTART's day-of-month, skipping invalid dates.
        for year in range(start_year, end_year + 1):
            for month in months:
                try:
                    yield datetime(year, month, dtstart.day)
                except ValueError:
                    continue
        return

    by_days: List[Tuple[Optional[int], int]] = []
    for token in by_day_raw.split(","):
        match = _BYDAY_RE.match(token.strip())
        if match is None:
            raise RuleExpansionError(f"invalid BYDAY value: {token!r}")
        weekday_name = match.group("weekday")
        if weekday_name not in _WEEKDAYS:
            raise RuleExpansionError(f"unknown weekday: {weekday_name!r}")
        ordinal_raw = match.group("ordinal")
        ordinal = int(ordinal_raw) if ordinal_raw is not None else None
        by_days.append((ordinal, _WEEKDAYS[weekday_name]))

    for year in range(start_year, end_year + 1):
        for month in months:
            for ordinal, weekday in by_days:
                if ordinal is None:
                    # Every matching weekday in the month.
                    first = datetime(year, month, 1)
                    delta = (weekday - first.weekday()) % 7
                    day = 1 + delta
                    last_day = calendar.monthrange(year, month)[1]
                    while day <= last_day:
                        yield datetime(year, month, day)
                        day += 7
                else:
                    occurrence = _nth_weekday_of_month(year, month, weekday, ordinal)
                    if occurrence is not None:
                        yield occurrence


def _parse_until(value: str) -> datetime:
    """Parse an RRULE UNTIL value.

    RFC 5545 allows a date-only form; we accept it and treat it as midnight.
    """

    value = value.strip()
    if "T" not in value:
        try:
            return datetime.strptime(value, "%Y%m%d")
        except ValueError as exc:
            raise RuleExpansionError(f"invalid UNTIL: {value!r}") from exc
    match = _DTSTART_RE.match(value)
    if match is None:
        raise RuleExpansionError(f"invalid UNTIL: {value!r}")
    parts = {k: int(v) for k, v in match.groupdict().items() if k != "z" and v is not None}
    try:
        return datetime(**parts)
    except ValueError as exc:
        raise RuleExpansionError(f"invalid UNTIL: {value!r}") from exc


def expand_vtimezone(
    dtstart: str,
    rrule: str,
    tzoffsetfrom: str,
    start_year: int,
    end_year: int,
) -> List[Transition]:
    """Expand a VTIMEZONE recurrence into concrete transitions.

    Parameters
    ----------
    dtstart:
        The VTIMEZONE ``DTSTART`` value, for example ``"20240331T020000"``.
    rrule:
        The VTIMEZONE ``RRULE`` value, for example
        ``"FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU"``.
    tzoffsetfrom:
        The ``TZOFFSETFROM`` value that applies before each transition, for
        example ``"+0100"``.  It is attached to every returned transition.
    start_year, end_year:
        Inclusive year range to expand into.

    Returns
    -------
    A list of :class:`Transition` objects ordered by instant.  The list is
    empty when the recurrence produces no instants inside the range.

    Raises
    ------
    RuleExpansionError
        If the inputs are malformed or use an unsupported recurrence rule.
    """

    if start_year > end_year:
        raise RuleExpansionError("start_year must not be greater than end_year")

    dtstart_dt = _parse_dtstart(dtstart)
    offset = _parse_offset(tzoffsetfrom)
    rule = parse_rrule(rrule)

    freq = rule.get("FREQ")
    if freq != "YEARLY":
        raise RuleExpansionError(
            f"unsupported FREQ: {freq!r}; only YEARLY is supported"
        )

    supported = {"FREQ", "BYMONTH", "BYDAY", "UNTIL"}
    unknown = set(rule) - supported
    if unknown:
        raise RuleExpansionError(
            "unsupported RRULE parts: " + ", ".join(sorted(unknown))
        )

    until: Optional[datetime] = None
    if "UNTIL" in rule:
        until = _parse_until(rule["UNTIL"])

    # The recurrence starts at DTSTART's year.  Years before that cannot
    # produce instants, so clamp the requested range.
    effective_start = max(start_year, dtstart_dt.year)
    if effective_start > end_year:
        return []

    transitions: List[Transition] = []
    for dt in _expand_yearly(dtstart_dt, rule, effective_start, end_year):
        # Preserve the time-of-day from DTSTART.  This matters for rules that
        # select a day via BYDAY but still need the original clock time.
        dt = dt.replace(
            hour=dtstart_dt.hour,
            minute=dtstart_dt.minute,
            second=dtstart_dt.second,
        )
        if dt < dtstart_dt:
            # A rule can select a date earlier in DTSTART's own year (for
            # example BYMONTH=1 with a DTSTART in March).  RFC 5545 says the
            # recurrence set starts at DTSTART, so drop those.
            continue
        if until is not None and dt > until:
            continue
        transitions.append(Transition(dt=dt, offset_from_utc=offset))

    transitions.sort(key=lambda t: t.dt)
    return transitions
