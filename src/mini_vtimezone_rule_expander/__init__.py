"""Public API for mini-vtimezone-rule-expander.

Only the names re-exported here are considered stable.  The implementation
lives in :mod:`mini_vtimezone_rule_expander.core` so that the package can be
reorganised without breaking imports.
"""

from .core import (
    Transition,
    RuleExpansionError,
    expand_vtimezone,
    parse_rrule,
)

__all__ = [
    "Transition",
    "RuleExpansionError",
    "expand_vtimezone",
    "parse_rrule",
]
