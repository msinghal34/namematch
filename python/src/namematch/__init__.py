"""Rule-based person-name matching for Karnataka property records."""

from .parse import ParsedName, Person, parse
from .rules import VERSION
from .score import ACCEPT_LEVELS, BANDS, OWNER_MODES, MatchResult, band, covers, match

__all__ = ["match", "covers", "OWNER_MODES", "ACCEPT_LEVELS", "parse", "band", "BANDS", "MatchResult", "ParsedName", "Person", "VERSION"]
