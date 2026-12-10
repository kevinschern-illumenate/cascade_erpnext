# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Pay application arithmetic (AIA G702 / G703 style), in plain Python so it can be unit tested.

Schedule of values
    One line per system and line type ("Audio - Equipment", "Audio - Labor") for the original
    contract, then one line per approved, billable change order. The original lines are the Sales
    Order today minus every approved change order, so a change order never moves money between the
    original lines and the change order lines.

Each application (G703 columns)
    C scheduled value, D from previous application (previous D + E), E work this period,
    F materials presently stored, G = D + E + F, G / C percent, H = C - G balance to finish,
    I retainage.

Summary (G702 lines)
    1 original contract sum, 2 net change by change orders, 3 contract sum to date, 4 total completed
    and stored, 5 retainage, 6 = 4 - 5, 7 previous certificates (line 6 of the last application),
    8 current payment due = 6 - 7, 9 balance to finish including retainage = 3 - 6.
"""

CO_PREFIX = "co::"


def _r(value) -> float:
	return round(float(value or 0), 2)


def line_key(system: str | None, line_type: str | None) -> str:
	return f"{system or ''}::{'Labor' if line_type == 'Labor' else 'Material'}"


def line_label(key: str) -> str:
	system, kind = key.split("::", 1)
	return f"{system or 'General'} - {'Labor' if kind == 'Labor' else 'Equipment and Materials'}"


def build_sov(so_rows: list[dict], change_orders: list[dict], system_order: dict | None = None) -> list[dict]:
	"""Lines of the schedule of values.

	so_rows: the Sales Order rows today, each {system, line_type, amount}.
	change_orders: approved change orders in order, each {name, title, billable, price_change,
	items: [{system, line_type, amount}]}. Amounts of removed lines are negative.
	"""
	system_order = system_order or {}
	totals: dict[str, float] = {}
	for row in so_rows:
		key = line_key(row.get("system"), row.get("line_type"))
		totals[key] = totals.get(key, 0.0) + float(row.get("amount") or 0)
	co_lines = []
	for co in change_orders:
		if not co.get("billable"):
			continue
		for item in co.get("items") or []:
			key = line_key(item.get("system"), item.get("line_type"))
			totals[key] = totals.get(key, 0.0) - float(item.get("amount") or 0)
		co_lines.append(
			{
				"line_key": CO_PREFIX + co["name"],
				"description": f"Change Order {co['name']}: {co.get('title') or ''}".strip(),
				"scheduled_value": _r(co.get("price_change")),
				"change_order": co["name"],
			}
		)

	def sort_key(key):
		system, kind = key.split("::", 1)
		return (system_order.get(system, 999), system, kind == "Labor")

	lines = [
		{"line_key": key, "description": line_label(key), "scheduled_value": _r(value), "change_order": None}
		for key, value in sorted(totals.items(), key=lambda kv: sort_key(kv[0]))
		if _r(value)
	]
	lines += co_lines
	for i, line in enumerate(lines, 1):
		line["line_no"] = i
	return lines


def carry_forward(lines: list[dict], previous_lines: list[dict]) -> list[dict]:
	"""Fill From Previous and the stored materials from the last application's lines."""
	previous = {p["line_key"]: p for p in previous_lines}
	for line in lines:
		prev = previous.get(line["line_key"])
		if prev:
			line["from_previous"] = _r(
				float(prev.get("from_previous") or 0) + float(prev.get("this_period") or 0)
			)
			line["previous_stored"] = _r(prev.get("materials_stored"))
			line.setdefault("materials_stored", _r(prev.get("materials_stored")))
		else:
			line["from_previous"] = 0.0
			line["previous_stored"] = 0.0
			line.setdefault("materials_stored", 0.0)
		line.setdefault("this_period", 0.0)
	return lines


def set_percent(line: dict, percent: float) -> dict:
	"""Set Work This Period so the line's total completed and stored reaches ``percent``."""
	target = float(line.get("scheduled_value") or 0) * float(percent or 0) / 100.0
	line["this_period"] = _r(
		target - float(line.get("from_previous") or 0) - float(line.get("materials_stored") or 0)
	)
	return line


def compute(
	lines: list[dict],
	retainage_pct: float,
	release_retainage: bool = False,
	previous: dict | None = None,
	previous_line_keys: set | None = None,
) -> dict:
	"""Fill each line's computed columns and return the G702 summary.

	previous: the last application's summary, {total_earned_less_retainage, total_retainage}.
	previous_line_keys: line keys on the last application, to split change orders into previous
	and this period.
	"""
	previous = previous or {}
	previous_line_keys = previous_line_keys or set()
	pct = 0.0 if release_retainage else float(retainage_pct or 0) / 100.0

	summary = dict.fromkeys(
		(
			"original_contract_sum",
			"net_change_orders",
			"total_completed_stored",
			"retainage_completed",
			"retainage_stored",
			"gross_this_period",
			"co_additions_previous",
			"co_deductions_previous",
			"co_additions_this",
			"co_deductions_this",
		),
		0.0,
	)
	for line in lines:
		scheduled = float(line.get("scheduled_value") or 0)
		work = float(line.get("from_previous") or 0) + float(line.get("this_period") or 0)
		stored = float(line.get("materials_stored") or 0)
		total = work + stored
		line["total_completed"] = _r(total)
		line["percent_complete"] = round(total / scheduled * 100, 2) if scheduled else 0.0
		line["balance_to_finish"] = _r(scheduled - total)
		# No retainage is held on a deductive change order line.
		held = pct if scheduled >= 0 else 0.0
		line["retainage"] = _r(total * held)
		line["billed_this_period"] = _r(
			float(line.get("this_period") or 0) + stored - float(line.get("previous_stored") or 0)
		)

		summary["total_completed_stored"] += total
		summary["retainage_completed"] += work * held
		summary["retainage_stored"] += stored * held
		summary["gross_this_period"] += line["billed_this_period"]
		if line.get("change_order"):
			summary["net_change_orders"] += scheduled
			when = "previous" if line.get("line_key") in previous_line_keys else "this"
			kind = "additions" if scheduled >= 0 else "deductions"
			summary[f"co_{kind}_{when}"] += abs(scheduled)
		else:
			summary["original_contract_sum"] += scheduled

	summary = {k: _r(v) for k, v in summary.items()}
	summary["contract_sum_to_date"] = _r(summary["original_contract_sum"] + summary["net_change_orders"])
	summary["total_retainage"] = _r(summary["retainage_completed"] + summary["retainage_stored"])
	summary["total_earned_less_retainage"] = _r(
		summary["total_completed_stored"] - summary["total_retainage"]
	)
	summary["less_previous_certificates"] = _r(previous.get("total_earned_less_retainage"))
	summary["current_payment_due"] = _r(
		summary["total_earned_less_retainage"] - summary["less_previous_certificates"]
	)
	summary["balance_to_finish"] = _r(
		summary["contract_sum_to_date"] - summary["total_earned_less_retainage"]
	)
	summary["retainage_this_period"] = _r(
		summary["total_retainage"] - float(previous.get("total_retainage") or 0)
	)
	return summary
