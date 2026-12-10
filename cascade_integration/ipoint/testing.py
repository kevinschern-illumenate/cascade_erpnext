"""A tiny made-up iPoint extract for tests (no real data): two labor rates, a few items,
a flagged package, an item with accessories, a customer with a job, a project and invoices."""

import csv
import os

RATE_LV = "R-LV"
RATE_ELEC = "R-EL"


def _write(folder, name, rows):
	cols = []
	for r in rows:
		for k in r:
			if k not in cols:
				cols.append(k)
	with open(os.path.join(folder, name), "w", encoding="utf-8-sig", newline="") as f:
		w = csv.DictWriter(f, fieldnames=cols)
		w.writeheader()
		w.writerows(rows)


def item(serial, name, pn, **kw):
	row = {
		"item_type": "inventory",
		"id_Serial": serial,
		"id": f"id-{serial}",
		"item": name,
		"Part_Number": pn,
		"manufacturer": "Lutron",
		"category": "dimmers and switches",
		"type": "",
		"unit": "ea",
		"Unit_Price": "10",
		"Unit_Cost": "6",
		"Active": "1",
		"id_Class": "Inventory",
		"labor_Phase": "",
		"labor_Phase_Name": "",
		"labor_Time": "",
		"Description_Customer": "",
		"Memo": "",
		"id_Vendor": "V1",
		"z_modificationTimestamp": "1/1/2026",
	}
	row.update(kw)
	return row


def build_extract(folder):
	_write(
		folder,
		"lookup_M_Labor_Rates.csv",
		[
			{
				"id": RATE_LV,
				"laborPhase": "LV Trim",
				"laborCost": "75",
				"laborPrice": "150",
				"id_Item": "id-LAB1",
				"Sort": "1",
			},
			{
				"id": RATE_ELEC,
				"laborPhase": "Residential Elec Prewire",
				"laborCost": "75",
				"laborPrice": "140",
				"id_Item": "id-LAB2",
				"Sort": "2",
			},
		],
	)
	_write(folder, "lookup_M_Vendors.csv", [{"id": "V1", "name": "Snap One", "archive": ""}])
	_write(
		folder,
		"items.csv",
		[
			item(
				"LAB1", "LV Trim", "LV Trim", id_Class="Labor", labor_Phase=RATE_LV, labor_Time="1", unit=""
			),
			item(
				"LAB2",
				"Residential Elec Prewire",
				"Residential Elec Prewire",
				id_Class="Labor",
				labor_Time="1",
			),
			item(
				"TASK",
				"Rough in Task",
				"Rough in Task",
				id_Class="Labor",
				labor_Phase_Name="Residential Elec Prewire",
				labor_Time="0",
			),
			item("DIM", "Lutron dimmer", "MA-600", labor_Phase=RATE_LV, labor_Time="0.25"),
			item("DIMDUP", "Lutron dimmer old", "ma-600", Active="0"),
			item(
				"WIRE",
				"14/2 Romex",
				"NM-14/2",
				category="Wire",
				unit="FT",
				labor_Phase_Name="Residential Elec Prewire",
				labor_Time=".01",
			),
			item(
				"PKG",
				"Dimmer Package",
				"PKG-DIM",
				item_type="package",
				category="Lighting Control",
				Unit_Price="0",
			),
			item("TV", "TV 65", "TV65", category="TV", manufacturer="Sony"),
			item("TV", "TV 65 copy", "TV65-B", category="TV", Active="0"),
		],
	)
	_write(
		folder,
		"packages.csv",
		[
			{"package_kind": "flagged_package", "id_Serial": "PKG"},
			{"package_kind": "item_with_accessories", "id_Serial": "TV"},
		],
	)
	_write(
		folder,
		"package_components.csv",
		[
			{
				"id_JOIN": "J1",
				"parent_id": "PKG",
				"child_id": "DIM",
				"qty": "2",
				"Sort_Order": "1",
				"Flag_Default": "1",
			},
			{
				"id_JOIN": "J2",
				"parent_id": "PKG",
				"child_id": "WIRE",
				"qty": "50",
				"Sort_Order": "2",
				"Flag_Default": "1",
				"id_Labor_Phase_Override": RATE_ELEC,
				"labor_Time_Override": "0.02",
			},
			{
				"id_JOIN": "J3",
				"parent_id": "PKG",
				"child_id": "LAB1",
				"qty": ".5",
				"Sort_Order": "3",
				"Flag_Default": "1",
			},
			{
				"id_JOIN": "J4",
				"parent_id": "PKG",
				"child_id": "TASK",
				"qty": "1",
				"Sort_Order": "4",
				"Flag_Default": "1",
			},
			{
				"id_JOIN": "J5",
				"parent_id": "PKG",
				"child_id": "GONE",
				"qty": "1",
				"Sort_Order": "5",
				"Flag_Default": "1",
			},
			{
				"id_JOIN": "J6",
				"parent_id": "TV",
				"child_id": "WIRE",
				"qty": "10",
				"Sort_Order": "1",
				"Flag_Default": "",
			},
		],
	)
	_write(
		folder,
		"customers.csv",
		[
			{
				"role": "customer",
				"id": "C1",
				"company": "Acme Builders",
				"nameFull": "Acme Builders",
				"active": "1",
				"email": "ap@acme.test",
				"phone_Main": "(206) 555-1212",
				"primaryAddress": "A1",
				"id_QuickBooks": "QB1",
			},
			{
				"role": "job",
				"id": "J1",
				"id_Parent": "C1",
				"nameFull": "Smith Residence",
				"nameFirst": "Ann",
				"nameLast": "Smith",
				"active": "1",
				"email": "not an email",
				"id_Site_Address": "A2",
			},
			{"role": "customer", "id": "C2", "nameFull": "Acme Builders", "active": "1"},
		],
	)
	_write(
		folder,
		"addresses.csv",
		[
			{
				"id": "A1",
				"id_Contact": "C1",
				"derived_is_billing": "1",
				"address1": "1 Main St",
				"addressCity": "Seattle",
				"addressState": "Wa ",
				"addressZip": "98101",
				"country": "USA",
			},
			{
				"id": "A2",
				"id_Contact": "J1",
				"derived_is_site": "1",
				"address1": "9 Lake Rd",
				"addressCity": "Medina",
				"addressState": "WA",
				"addressZip": "98039",
				"country": "",
			},
			{"id": "A3", "id_Contact": "J1", "address1": "", "addressCity": "Medina"},
		],
	)
	_write(
		folder, "contact_attributes.csv", [{"id": "X1", "contact": "C1", "attribute": "billing@acme.test"}]
	)
	_write(
		folder,
		"projects.csv",
		[
			{
				"id": "P1",
				"id_Serial": "501",
				"name": "Smith Residence",
				"Client": "J1",
				"archive": "1",
				"Status": "",
			},
		],
	)
	_write(
		folder,
		"invoices.csv",
		[
			{
				"doc_type": "invoice",
				"id": "I1",
				"id_Serial": "100",
				"id_Contact": "J1",
				"id_Project": "",
				"status": "﻿Not Submitted",
				"Creation_Date": "3/4/2024",
				"Subtotal_Stored": "120",
				"total_Grand_Stored": "131.4",
				"total_Paid": "100",
				"total_Due_Stored": "31.4",
			},
			{
				"doc_type": "invoice",
				"id": "I2",
				"id_Serial": "100",
				"id_Contact": "C1",
				"Creation_Date": "3/5/2024",
				"Subtotal_Stored": "10",
				"total_Grand_Stored": "10",
				"total_Paid": "10",
				"total_Due_Stored": "0",
			},
			{
				"doc_type": "estimate",
				"id": "I3",
				"id_Serial": "101",
				"id_Contact": "C1",
				"total_Due_Stored": "500",
			},
		],
	)
	_write(
		folder,
		"invoice_lines.csv",
		[
			{
				"id": "L1",
				"id_Invoice": "I1",
				"id_Item": "id-DIMDUP",
				"item": "Lutron dimmer",
				"qty_Out": "-2",
				"unit_Price": "60",
				"unit_Price_Extended": "120",
				"Sort_Order": "1",
			},
			{"id": "L2", "id_Invoice": "I1", "Sort_Order": "2"},
		],
	)
	_write(
		folder,
		"payments.csv",
		[
			{
				"id": "PM1",
				"id_Customer": "C1",
				"TxnDate": "3/10/2024",
				"Name_Payment_Method": "check",
				"Payment_Amount": "150",
			},
		],
	)
	_write(
		folder,
		"payments_applied.csv",
		[
			{"id": "PA1", "id_Invoice": "I1", "id_Payment_Received": "PM1", "Amount_Applied": "100"},
		],
	)
