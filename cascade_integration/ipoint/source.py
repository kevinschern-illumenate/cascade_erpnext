"""Read the iPoint extract from a folder or a zip file.

Files are UTF-8 CSV with a byte order mark, one header row and every value as text. Names
are matched without their folder, so ``extract/items.csv`` and
``extract/customers_projects_invoices/invoices.csv`` are both found by their file name.
"""

from __future__ import annotations

import csv
import io
import os
import zipfile
from collections.abc import Iterator

csv.field_size_limit(1 << 30)

# The columns each stage reads. ``prepare`` keeps only these, which makes the upload small
# and keeps sensitive columns (card processing, portal passwords) out of it entirely.
COLUMNS: dict[str, list[str]] = {
	"items.csv": [
		"item_type",
		"has_components",
		"id_Serial",
		"id",
		"item",
		"Part_Number",
		"manufacturer",
		"category",
		"type",
		"unit",
		"Unit_Price",
		"Unit_Cost",
		"Unit_Hard_Cost",
		"Minimum_Price_MAP",
		"vendor_Name",
		"id_Vendor",
		"labor_Phase",
		"labor_Phase_Name",
		"labor_Time",
		"Active",
		"archive",
		"Flag_Discontinued",
		"Flag_Package",
		"Flag_Labor_Only",
		"NonInventory",
		"id_Class",
		"Description_Customer",
		"Description_Purchase",
		"Memo",
		"hyperlink",
		"ipoint_ImageURL",
		"rack_height_in_IU",
		"Watts",
		"Volts",
		"z_modificationTimestamp",
	],
	"packages.csv": ["package_kind", "id_Serial", "item", "Part_Number", "component_count"],
	"package_components.csv": [
		"id_JOIN",
		"parent_id",
		"child_id",
		"child_item",
		"qty",
		"Sort_Order",
		"Flag_Default",
		"Flag_Hidden",
		"Price_Override",
		"Flag_Price_Override",
		"Cost_Override",
		"Flag_Cost_Override",
		"id_Labor_Phase_Override",
		"labor_Time_Override",
	],
	"lookup_M_Labor_Rates.csv": [
		"id",
		"laborPhase",
		"laborCost",
		"laborPrice",
		"id_Item",
		"Sort",
		"Flag_Hide_From_Tech",
	],
	"lookup_M_Vendors.csv": [
		"id",
		"name",
		"archive",
		"terms",
		"email",
		"phone_Main",
		"primary_Contact",
		"id_QuickBooks",
		"address1",
		"addressCity",
		"addressState",
		"addressZip",
		"Country",
	],
	"customers.csv": [
		"role",
		"id",
		"id_Parent",
		"top_customer_id",
		"top_customer_name",
		"parent_name",
		"nameFirst",
		"nameLast",
		"nameFull",
		"company",
		"type",
		"Job_Type",
		"active",
		"archive",
		"email",
		"phone_Main",
		"phone_Mobile",
		"website",
		"terms",
		"Sales_Tax_Code",
		"Sales_Rep",
		"id_QuickBooks",
		"QuickBooks_FullName",
		"primaryAddress",
		"id_Site_Address",
		"notes",
		"Alert_Text",
		"Date_Created",
		"job_Title",
		*[f"Attribute_{i}_{p}" for i in range(1, 9) for p in ("Type", "Value", "Desc")],
	],
	"addresses.csv": [
		"id",
		"owner_type",
		"id_Contact",
		"derived_is_billing",
		"derived_is_site",
		"address_Name",
		"address1",
		"address2",
		"addressCity",
		"addressState",
		"addressZip",
		"country",
	],
	"contact_attributes.csv": ["id", "owner_type", "contact", "attribute", "type", "note", "isPrimary"],
	"projects.csv": [
		"id",
		"id_Serial",
		"name",
		"Project_Name",
		"Client",
		"address",
		"phase",
		"Status",
		"archive",
		"description",
		"notes",
		"supervisor_Name",
		"Class",
		"z_creationTimestamp",
		"estimatedProjectTime",
	],
	"invoices.csv": [
		"doc_type",
		"resolved_customer_id",
		"id",
		"id_Serial",
		"id_Complex",
		"id_Contact",
		"id_Project",
		"design_Name",
		"name_Project",
		"status",
		"Creation_Date",
		"date_Due",
		"Date_Paid",
		"Terms",
		"Subtotal_Stored",
		"Tax_Due_Stored",
		"total_Grand_Stored",
		"total_Paid",
		"total_Due_Stored",
		"Design_Payment_Name",
		"Sales_Rep_Name",
		"Class",
		"po",
		"notes_Internal",
		"notes_Printed",
		"bill_to_AddressName",
		"bill_to_AddressStreet",
		"bill_to_AddressCity",
		"bill_to_AddressState",
		"bill_to_AddressZip",
		"Ship_to_AddressName",
		"Ship_to_AddressStreet",
		"Ship_to_AddressCity",
		"Ship_to_AddressState",
		"Ship_to_AddressZip",
		"SalesTax_Rate",
		"subtotal_minus_lines",
	],
	"invoice_lines.csv": [
		"id",
		"id_Invoice",
		"id_Item",
		"item_id_Serial",
		"item",
		"part_number",
		"description",
		"qty_Out",
		"qty_In_Credit_Memo",
		"Units",
		"unit_Price",
		"unit_Price_Extended",
		"unit_Cost",
		"taxable",
		"flag_labor",
		"labor_Time",
		"flag_Hidden",
		"flag_Summary",
		"Sort_Order",
		"id_Serial",
	],
	"payments.csv": [
		"id",
		"id_Customer",
		"TxnDate",
		"RefNumber",
		"Name_Payment_Method",
		"Check_Number",
		"memo",
		"Payment_Amount",
		"applied_total",
		"Flag_Deposit_Only",
	],
	"payments_applied.csv": ["id", "id_Invoice", "id_Payment_Received", "Amount_Applied", "Creation_Date"],
	"lookup_users.csv": ["id", "nameFull", "email", "active"],
}


class Source:
	"""A folder or zip holding the extract's CSV files (found by file name, any subfolder)."""

	def __init__(self, path: str):
		self.path = path
		self._zip = zipfile.ZipFile(path) if zipfile.is_zipfile(path) else None
		self._index: dict[str, str] = {}
		if self._zip:
			for name in self._zip.namelist():
				self._index.setdefault(os.path.basename(name).lower(), name)
		else:
			for root, _dirs, files in os.walk(path):
				for f in files:
					self._index.setdefault(f.lower(), os.path.join(root, f))

	def has(self, name: str) -> bool:
		return name.lower() in self._index

	def rows(self, name: str) -> Iterator[dict[str, str]]:
		key = name.lower()
		if key not in self._index:
			raise FileNotFoundError(f"{name} is not in {self.path}")
		target = self._index[key]
		if self._zip:
			raw = io.TextIOWrapper(self._zip.open(target), encoding="utf-8-sig", newline="")
		else:
			raw = open(target, encoding="utf-8-sig", newline="")
		with raw as f:
			for row in csv.DictReader(f):
				yield {(k or "").lstrip("﻿"): (v or "") for k, v in row.items()}

	def read(self, name: str) -> list[dict[str, str]]:
		return list(self.rows(name)) if self.has(name) else []
