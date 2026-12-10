"""Normalizing iPoint's free text: names, numbers, flags, dates, units, states, countries."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime

_WS = re.compile(r"\s+")
_INVISIBLE = dict.fromkeys(map(ord, "﻿​‌‍­"), None)


def text(value: str | None, limit: int | None = None) -> str:
	"""Single-line text: no byte order marks, no line breaks, single spaces."""
	value = _WS.sub(" ", (value or "").translate(_INVISIBLE)).strip()
	return value[:limit].rstrip() if limit else value


def block(value: str | None) -> str:
	"""Multi-line text kept as lines (FileMaker uses \\r as the line break)."""
	value = (value or "").translate(_INVISIBLE).replace("\r\n", "\n").replace("\r", "\n")
	return "\n".join(line.rstrip() for line in value.split("\n")).strip()


def key(value: str | None) -> str:
	"""Comparison key: case, spacing and punctuation-insensitive."""
	return re.sub(r"[^a-z0-9]+", "", text(value).casefold())


def num(value: str | None, default: float | None = 0.0) -> float | None:
	"""FileMaker numbers: '.5', '1,250.00', '$3', '' -> default; '?' -> default."""
	value = text(value).replace(",", "").replace("$", "")
	if not value:
		return default
	try:
		return float(value)
	except ValueError:
		return default


def is_num(value: str | None) -> bool:
	return num(value, None) is not None


def flag(value: str | None) -> bool:
	return text(value) not in ("", "0")


def date(value: str | None) -> str | None:
	"""'5/12/2015' or '5/12/2015 2:25:48 PM' -> '2015-05-12'. Anything else -> None."""
	value = text(value)
	if not value:
		return None
	for fmt in ("%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y", "%Y-%m-%d"):
		try:
			return datetime.strptime(value, fmt).date().isoformat()
		except ValueError:
			continue
	return None


def preferred_spellings(values) -> dict[str, str]:
	"""Map each comparison key to the most used spelling ('ea', 'EA', 'Ea' -> 'ea')."""
	counts: dict[str, Counter] = {}
	for v in values:
		v = text(v)
		if v:
			counts.setdefault(key(v), Counter())[v] += 1
	return {k: c.most_common(1)[0][0] for k, c in counts.items() if k}


UOMS = {
	"": "Nos",
	"ea": "Nos",
	"each": "Nos",
	"1": "Nos",
	"nos": "Nos",
	"ft": "Foot",
	"foot": "Foot",
	"feet": "Foot",
	"pr": "Pair",
	"pair": "Pair",
	"pk": "Pack",
	"pack": "Pack",
	"set": "Set",
	"kit": "Kit",
	"month": "Month",
	"hr": "Hour",
	"hour": "Hour",
}


def uom(value: str | None) -> tuple[str, bool]:
	"""iPoint unit -> (ERPNext UOM, recognised). Unknown units fall back to Nos."""
	k = key(value)
	if k in UOMS:
		return UOMS[k], True
	return "Nos", False


STATES = {
	"washington": "WA",
	"wa": "WA",
	"w": "WA",
	"wash": "WA",
	"oregon": "OR",
	"california": "CA",
	"idaho": "ID",
	"hawaii": "HI",
	"texas": "TX",
	"britishcolumbia": "BC",
}


def state(value: str | None) -> str:
	v = text(value)
	return STATES.get(key(v), v.upper() if len(v) <= 3 else v)


COUNTRIES = {
	"": "United States",
	"us": "United States",
	"usa": "United States",
	"unitedstates": "United States",
	"unitedstatesofamerica": "United States",
	"canada": "Canada",
	"ca": "Canada",
}


def country(value: str | None) -> tuple[str, bool]:
	k = key(value)
	if k in COUNTRIES:
		return COUNTRIES[k], True
	return "United States", False


_EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
_PHONE = re.compile(r"^\+?[\d\s().\-/]+$")
_EXTENSION = re.compile(r"\s*(x|ext\.?|extension)\s*\d+\s*$", re.I)


def email(value: str | None) -> str | None:
	v = text(value).strip(".;,()<> ")
	return v.lower() if _EMAIL.match(v) and ".." not in v else None


def phone(value: str | None) -> str | None:
	"""A phone number ERPNext accepts; an extension ('x20') is dropped, anything else -> None."""
	v = _EXTENSION.sub("", text(value))
	return v if _PHONE.match(v) and sum(ch.isdigit() for ch in v) >= 7 else None


_NAME_BAD = re.compile(r"[\x00-\x1f<>]")


def docname(value: str | None, limit: int = 140) -> str:
	"""A value usable as a Frappe document name (no control characters or angle brackets)."""
	return text(_NAME_BAD.sub(" ", value or ""), limit)


class UniqueNames:
	"""Hands out names that are unique without regard to case (MariaDB compares names that way)."""

	def __init__(self, taken=()):
		self._taken = {n.casefold() for n in taken}

	def take(self, wanted: str, suffix: str = "", limit: int = 140) -> str:
		base = docname(wanted, limit) or "Unnamed"
		candidates = [base]
		if suffix:
			candidates.append(docname(f"{base[: limit - len(suffix) - 3]} ({suffix})", limit))
		for c in candidates:
			if c.casefold() not in self._taken:
				self._taken.add(c.casefold())
				return c
		n = 2
		while True:
			c = f"{base[: limit - 6]} ({n})"
			if c.casefold() not in self._taken:
				self._taken.add(c.casefold())
				return c
			n += 1
