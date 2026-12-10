# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Custom fields on stock doctypes, applied on install and on every migrate.

Integrator fields on Item, and location / system / phase / package fields on quote and
order lines. ``create_custom_fields`` updates fields that already exist, so changing a
definition here and running ``bench migrate`` is enough.
"""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

ITEM_FIELDS = [
	{"fieldname": "ci_tab", "fieldtype": "Tab Break", "label": "Integrator", "insert_after": "description"},
	{
		"fieldname": "ci_model_number",
		"fieldtype": "Data",
		"label": "Model Number",
		"insert_after": "ci_tab",
		"description": "Manufacturer model. The manufacturer is the stock Brand field.",
		"search_index": 1,
	},
	{
		"fieldname": "ci_system",
		"fieldtype": "Link",
		"label": "System",
		"options": "CI System",
		"insert_after": "ci_model_number",
		"in_standard_filter": 1,
	},
	{"fieldname": "ci_data_sheet", "fieldtype": "Attach", "label": "Data Sheet", "insert_after": "ci_system"},
	{
		"fieldname": "ci_discontinued",
		"fieldtype": "Check",
		"label": "Discontinued",
		"insert_after": "ci_data_sheet",
	},
	{"fieldname": "ci_col_1", "fieldtype": "Column Break", "insert_after": "ci_discontinued"},
	{"fieldname": "ci_rack_units", "fieldtype": "Int", "label": "Rack Units (U)", "insert_after": "ci_col_1"},
	{"fieldname": "ci_watts", "fieldtype": "Float", "label": "Power (W)", "insert_after": "ci_rack_units"},
	{"fieldname": "ci_btu_h", "fieldtype": "Float", "label": "Heat (BTU/h)", "insert_after": "ci_watts"},
	{"fieldname": "ci_poe_watts", "fieldtype": "Float", "label": "PoE Draw (W)", "insert_after": "ci_btu_h"},
	{
		"fieldname": "ci_weight_lbs",
		"fieldtype": "Float",
		"label": "Weight (lb)",
		"insert_after": "ci_poe_watts",
	},
	{
		"fieldname": "ci_labor_section",
		"fieldtype": "Section Break",
		"label": "Default Labor",
		"insert_after": "ci_weight_lbs",
		"description": "Install hours per unit by phase. Packages use these when a component row has no hours of its own.",
	},
	{
		"fieldname": "ci_default_labor",
		"fieldtype": "Table",
		"label": "Default Labor",
		"options": "CI Item Labor",
		"insert_after": "ci_labor_section",
	},
	{
		"fieldname": "ci_source_section",
		"fieldtype": "Section Break",
		"label": "Source",
		"collapsible": 1,
		"insert_after": "ci_default_labor",
	},
	{
		"fieldname": "ci_source_system",
		"fieldtype": "Data",
		"label": "Source System",
		"insert_after": "ci_source_section",
		"description": "Where the item was imported from, e.g. iPoint or D-Tools.",
	},
	{"fieldname": "ci_source_col", "fieldtype": "Column Break", "insert_after": "ci_source_system"},
	{
		"fieldname": "ci_source_id",
		"fieldtype": "Data",
		"label": "Source ID",
		"insert_after": "ci_source_col",
		"search_index": 1,
	},
]


def _line_fields(after: str) -> list[dict]:
	return [
		{
			"fieldname": "ci_section",
			"fieldtype": "Section Break",
			"label": "Location, System and Package",
			"insert_after": after,
			"collapsible": 1,
		},
		{
			"fieldname": "ci_location",
			"fieldtype": "Link",
			"label": "Location",
			"options": "CI Location",
			"insert_after": "ci_section",
			"in_list_view": 1,
			"columns": 2,
			"allow_on_submit": 1,
		},
		{
			"fieldname": "ci_system",
			"fieldtype": "Link",
			"label": "System",
			"options": "CI System",
			"insert_after": "ci_location",
			"in_list_view": 1,
			"columns": 1,
			"allow_on_submit": 1,
		},
		{
			"fieldname": "ci_phase",
			"fieldtype": "Link",
			"label": "Phase",
			"options": "CI Phase",
			"insert_after": "ci_system",
			"allow_on_submit": 1,
		},
		{
			"fieldname": "ci_line_type",
			"fieldtype": "Select",
			"label": "Line Type",
			"options": "\nMaterial\nLabor",
			"insert_after": "ci_phase",
			"read_only": 1,
		},
		{"fieldname": "ci_col", "fieldtype": "Column Break", "insert_after": "ci_line_type"},
		{
			"fieldname": "ci_package",
			"fieldtype": "Link",
			"label": "Package",
			"options": "CI Package",
			"insert_after": "ci_col",
			"read_only": 1,
		},
		{
			"fieldname": "ci_package_instance",
			"fieldtype": "Data",
			"label": "Package Instance",
			"insert_after": "ci_package",
			"read_only": 1,
			"description": "Lines added together by one package share this ID.",
		},
		{
			"fieldname": "ci_unit_cost",
			"fieldtype": "Currency",
			"label": "Unit Cost",
			"options": "currency",
			"insert_after": "ci_package_instance",
			"print_hide": 1,
		},
		{
			"fieldname": "ci_margin_pct",
			"fieldtype": "Percent",
			"label": "Margin %",
			"insert_after": "ci_unit_cost",
			"read_only": 1,
			"print_hide": 1,
		},
	]


def _parent_fields(after: str, totals_after: str | None) -> list[dict]:
	fields = [
		{
			"fieldname": "ci_site",
			"fieldtype": "Link",
			"label": "Job Site",
			"options": "CI Location",
			"insert_after": after,
			"description": "The site at the top of this job's location tree.",
		},
	]
	if totals_after:
		fields += [
			{
				"fieldname": "ci_totals_section",
				"fieldtype": "Section Break",
				"label": "Job Cost and Margin",
				"insert_after": totals_after,
			},
			{
				"fieldname": "ci_total_cost",
				"fieldtype": "Currency",
				"label": "Total Cost",
				"options": "currency",
				"insert_after": "ci_totals_section",
				"read_only": 1,
				"print_hide": 1,
			},
			{"fieldname": "ci_totals_col", "fieldtype": "Column Break", "insert_after": "ci_total_cost"},
			{
				"fieldname": "ci_margin_pct",
				"fieldtype": "Percent",
				"label": "Margin %",
				"insert_after": "ci_totals_col",
				"read_only": 1,
				"print_hide": 1,
			},
			{"fieldname": "ci_totals_col_2", "fieldtype": "Column Break", "insert_after": "ci_margin_pct"},
			{
				"fieldname": "ci_labor_hours",
				"fieldtype": "Float",
				"label": "Labor Hours",
				"insert_after": "ci_totals_col_2",
				"read_only": 1,
				"precision": "2",
			},
		]
	return fields


def _task_tab(after: str) -> list[dict]:
	return [
		{"fieldname": "ci_tasks_tab", "fieldtype": "Tab Break", "label": "Job Tasks", "insert_after": after},
		{
			"fieldname": "ci_tasks",
			"fieldtype": "Table",
			"label": "Job Tasks",
			"options": "CI Job Task",
			"insert_after": "ci_tasks_tab",
			"allow_on_submit": 1,
			"description": "Every task the job needs, with estimated hours, from the packages and items on it. "
			"Edit or add tasks here; they become the project's tasks when the order is won.",
		},
	]


TASK_FIELDS = [
	{
		"fieldname": "ci_location",
		"fieldtype": "Link",
		"label": "Location",
		"options": "CI Location",
		"insert_after": "project",
		"in_standard_filter": 1,
	},
	{
		"fieldname": "ci_phase",
		"fieldtype": "Link",
		"label": "Phase",
		"options": "CI Phase",
		"insert_after": "ci_location",
		"in_standard_filter": 1,
		"in_list_view": 1,
	},
	{
		"fieldname": "ci_skill",
		"fieldtype": "Select",
		"label": "Skill",
		"options": "\nTechnician\nLead Technician\nProgrammer\nLicensed Electrician\nProject Manager",
		"insert_after": "ci_phase",
		"in_standard_filter": 1,
	},
	{
		"fieldname": "ci_package",
		"fieldtype": "Link",
		"label": "Package",
		"options": "CI Package",
		"insert_after": "parent_task",
		"read_only": 1,
	},
	{
		"fieldname": "ci_item",
		"fieldtype": "Link",
		"label": "Item",
		"options": "Item",
		"insert_after": "ci_package",
		"read_only": 1,
	},
	{
		"fieldname": "ci_quantity",
		"fieldtype": "Float",
		"label": "Quantity",
		"insert_after": "ci_item",
		"read_only": 1,
	},
]


def _source_fields(after: str, quickbooks: bool = False, job: bool = False) -> list[dict]:
	"""Where an imported record came from, so a second import updates it instead of copying it."""
	fields = [
		{
			"fieldname": "ci_source_section",
			"fieldtype": "Section Break",
			"label": "Imported From",
			"insert_after": after,
			"collapsible": 1,
		},
		{
			"fieldname": "ci_source_system",
			"fieldtype": "Data",
			"label": "Source System",
			"insert_after": "ci_source_section",
			"read_only": 1,
			"no_copy": 1,
		},
		{
			"fieldname": "ci_source_id",
			"fieldtype": "Data",
			"label": "Source ID",
			"insert_after": "ci_source_system",
			"read_only": 1,
			"no_copy": 1,
			"search_index": 1,
		},
	]
	if quickbooks:
		fields.append(
			{
				"fieldname": "ci_quickbooks_id",
				"fieldtype": "Data",
				"label": "QuickBooks ID",
				"insert_after": "ci_source_id",
				"read_only": 1,
				"no_copy": 1,
			}
		)
	if job:
		fields.append(
			{
				"fieldname": "ci_ipoint_job",
				"fieldtype": "Data",
				"label": "iPoint Job",
				"insert_after": "ci_source_id",
				"read_only": 1,
				"in_standard_filter": 1,
				"description": "The QuickBooks Customer:Job this project was billed under in iPoint.",
			}
		)
	return fields


def get_custom_fields() -> dict[str, list[dict]]:
	return {
		"Item": ITEM_FIELDS,
		"Quotation Item": _line_fields("item_name"),
		"Quotation": _parent_fields("customer_name", "total") + _task_tab("supplier_quotation"),
		"Sales Order": _parent_fields("customer_name", None) + _task_tab("proforma_html"),
		"Sales Order Item": [
			*_line_fields("item_name"),
			{
				"fieldname": "ci_change_order",
				"fieldtype": "Link",
				"label": "Change Order",
				"options": "CI Change Order",
				"insert_after": "ci_package_instance",
				"read_only": 1,
				"allow_on_submit": 1,
			},
		],
		"Task": [
			*TASK_FIELDS,
			{
				"fieldname": "ci_change_order",
				"fieldtype": "Link",
				"label": "Change Order",
				"options": "CI Change Order",
				"insert_after": "ci_quantity",
				"read_only": 1,
			},
		],
		"Sales Invoice": [
			{
				"fieldname": "ci_pay_application",
				"fieldtype": "Link",
				"label": "Pay Application",
				"options": "CI Pay Application",
				"insert_after": "project",
				"read_only": 1,
				"no_copy": 1,
			},
		],
		"Customer": _source_fields("customer_details", quickbooks=True),
		"Supplier": _source_fields("supplier_details", quickbooks=True),
		"Address": _source_fields("links"),
		"Contact": _source_fields("links"),
		"Project": [
			*_source_fields("notes", job=True),
			{
				"fieldname": "ci_site",
				"fieldtype": "Link",
				"label": "Job Site",
				"options": "CI Location",
				"insert_after": "sales_order",
			},
		],
	}


def setup_custom_fields():
	create_custom_fields(get_custom_fields(), update=True)
