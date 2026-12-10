# iPoint to ERPNext: mapping, decisions and open questions

This is how the iPoint extract (the CSV files harvested from the FileMaker database) becomes
records in the Cascade site, and what still needs Cascade's or Kevin's answer. The importer is
in `cascade_integration/ipoint/` and is repeatable: every record keeps its iPoint ID, so running
it again updates what the last run made instead of copying it.

Numbers below are from the December 10, 2026 extract (dry run on a fresh v16 site).

## How to run it

1. **Make the upload** on any machine with Python 3.10+ (no Frappe needed). It keeps only the
   columns the importer reads, which leaves card-processing fields, portal passwords and sync
   data out of the file entirely:

   ```
   python -m cascade_integration.ipoint.prepare "C:/Users/Kevin/Cascade ERPNext/extract" ipoint_all.zip
   ```

   The whole extract comes to about 12 MB; `--stages catalog` makes a 4 MB catalog-only file.
2. **Dry run.** In the site, open **CI Import Run**, attach the zip, tick the stages, leave
   **Dry Run** on and press **Start Dry Run**. It writes nothing; the attached report has
   `summary.md`, `exceptions.csv` (one row per record skipped, guessed or cleaned),
   `mapping_categories.csv`, `mapping_phases.csv`, `open_ar.csv` and `unapplied_payments.csv`.
   From a bench shell the same thing is
   `bench --site <site> execute cascade_integration.ipoint.load.run --kwargs "{'source': '/path/ipoint_all.zip', 'stages': 'catalog', 'dry_run': 1}"`.
3. **Import** stage by stage, in order: Catalog, then Customers, Projects, Invoice History.
4. **Adjust and re-run.** To change how categories become item groups and systems, or how iPoint
   labor phases map to Cascade phases, edit `mapping_categories.csv` / `mapping_phases.csv` from
   the report, put them in the extract folder, make the zip again and re-run.

Run time on a 4-core test machine: catalog 8 minutes the first time (about 8 minutes again when
it updates everything), customers, projects and invoice history together under 3 minutes.
The local test import of everything finished with no failed records.

## Catalog

| iPoint | Count | Becomes | Notes |
| --- | ---: | --- | --- |
| M_Labor_Rates (labor phases) | 18 | **CI Phase** (same names) | Cost per hour = laborCost; the phase's labor item is the rate's own labor item, so its Item Price is the sell rate. Phases with "Elec" or "Commercial" in the name need a licensed electrician. An Activity Type of the same name is made for timesheets. |
| Labor items with no rate | 4 | CI Phase of their own | Finish, LV Finish, CAD, Change Order Low Volt. "Rough in Task", "Trim Task", "Programming Labor" and "Labor Programming" map to the phase of the same or nearest name. |
| M_Inventory (items) | 17,915 rows, 17,890 unique | **Item** | See item fields below. 25 rows share an id_Serial with another row; the active, most recently changed one is kept and invoice lines on the other copy point to it. |
| item price / cost | | **Item Price** on Standard Selling (Unit_Price) and Standard Buying (Unit_Cost) | 34,046 prices. Unit_Hard_Cost, MAP and margin fields are not carried (open question 6). |
| manufacturer (free text) | 910 spellings, 818 after merging case and spacing | **Brand** | "Lutron" and "lutron" become one brand, using the most common spelling. |
| category (free text) | 507 spellings, 492 after merging | **Item Group** under "iPoint Catalog" | Labor items go to "Cascade Labor", package items to "iPoint Packages", items with no category to "iPoint Uncategorized". |
| category, type, name | | **System** on the item (ci_system) | Keyword rules (cameras -> Surveillance, Lutron/keypad/dimmer -> Lighting Control, circuits/receptacles/Romex -> Electrical, and so on). About 3,360 items match no rule and have no system. Editable in mapping_categories.csv. |
| unit | 15 spellings | **UOM**: ea/EA/1/blank -> Nos, ft -> Foot, pr/Pair -> Pair, pk/pack -> Pack, set, kit, Month | Two items have prices in the unit field ("45.50") and get Nos. |
| M_Vendors | 345 | **Supplier** | Each item's vendor becomes its supplier (Item Supplier row). Vendor addresses and contacts are not imported yet. |
| labor_Phase + labor_Time | 9,067 items | one **default task** on the item (phase, hours per unit, skill) | 370 items have hours but no phase; those hours are left out and listed. |
| Flagged packages (Flag_Package) | 2,809 | **CI Package** (2,768 imported) | 41 have no components and are skipped. |
| Items with accessories | 3,130 | **CI Package** "&lt;item&gt; (with accessories)" | The item itself is the first component, then its accessories. |
| M_Product_Accessories rows | 29,073 | **CI Package Component** / **CI Package Labor** | See package rules below. |

### Item fields

| ERPNext | iPoint |
| --- | --- |
| Item Code | Part_Number. When two items have the same part number (ignoring case), the second gets its name added: `MA-600 (Lutron dimmer old)`. 29 items with no part number use their name. |
| Item Name | item |
| Description | Description_Customer, then Memo when it says something else |
| Model Number (ci_model_number) | Part_Number |
| Disabled | not Active (9,277 archived items are imported disabled, because old invoices point at them) |
| Maintain Stock | id_Class = Inventory (open question 3) |
| Discontinued | Flag_Discontinued |
| Rack units, watts | rack_height_in_IU, Watts |
| Data sheet | hyperlink, when it is a web address |
| Valuation rate | Unit_Cost |
| Source system / ID | `iPoint` / id_Serial |

### Package rules

iPoint packages are a parent item plus child rows. Labor is mostly hours per unit on each
child item, plus labor items placed in the package as children ("LV Trim" x 0.5 = half an hour
of LV Trim). The Cascade package engine already works the same way, so the mapping is direct:

* A **child that is an item** becomes a component: quantity as is, rule "Per Package", phase =
  the item's labor phase. Its labor comes from the item's default task (hours per unit x qty),
  exactly as iPoint adds it up.
* A child row with a **labor override** (phase or hours, on 5,006 rows) gets that phase and
  hours on the component itself (hours = qty x override hours).
* A **child that is a labor item** becomes a package labor row: hours = qty x the labor item's
  hours (1 for the rate items), in that labor item's phase.
* "Rough in Task" and "Trim Task" rows (1,612 each) carry zero hours. They look like markers
  for the field task list. They are left out; the phases they name are already on the
  package's other rows (open question 1).
* A child that is itself a flagged package becomes a nested package component.
* Rows not on by default (Flag_Default empty, 53 rows) become optional components.
* Package system: the parent's category rule, else the most common system among its components.
* The package's selling price is the sum of its components at today's item prices, as in the
  proof of concept. iPoint's per-row Price_Override values are mostly stale copies; only the
  121 rows flagged as overrides are listed in the exceptions.

## Customers, projects and invoices

| iPoint | Count | Becomes | Notes |
| --- | ---: | --- | --- |
| M_Contact, top-level customers (and 9 referral / other) | 1,442 | **Customer** | Company name if there is one, else the full name. 60 names are used by more than one customer; the second gets its QuickBooks name or iPoint ID added. Terms, tax code, sales rep, website, alerts and notes like "Send invoices here" go in Customer Details. QuickBooks ID is kept (ci_quickbooks_id). |
| M_Contact, jobs (Customer:Job) | 2,858 | not a Customer | Jobs are kept as the **iPoint Job** on projects and legacy invoices, which belong to the top customer. Each job's person, email and phones become a Contact on the top customer. |
| M_Address | 8,587 | **Address** linked to the top customer (3,028) | Jobs often repeat their customer's address: 5,094 duplicates (same customer, street and city) are merged. 371 have no street and are skipped. State and country spellings are cleaned (WA, United States). |
| Contact details and M_Attributes | | **Contact** (4,218) | Emails are checked; 9 values that are not one address ("jeff jtoll@ncelec.com") are listed. |
| M_Projects | 4,217 | **Project** named "&lt;number&gt; &lt;name&gt;" | Archived -> Completed, Declined -> Cancelled, else Open. Description, notes, iPoint phase and supervisor go in Notes. 137 have no customer. |
| Jobs with invoices but no iPoint project | 140 | **Project** "Job: &lt;job name&gt;" | So their invoices link to a project. |
| M_Invoice + lines + applied payments | 11,080 / 42,878 lines / 11,137 payments | **CI Legacy Invoice** (read only) | See below. 12,144 completely blank lines are left out. |
| M_SD_Details (proposals) | 4,359 | not imported yet | Only the headers were exported; the 1.39 million proposal lines are still in the SQLite copy (open question 9). |

### Why invoices are a read-only copy

Posting 11,080 historical invoices as real Sales Invoices would put $77 million of revenue and
receipts into the new ledger, which then has to be reversed against QuickBooks opening balances.
Instead each one is a **CI Legacy Invoice** with its lines and payments, linked to the customer,
project and items, so the history is searchable and reportable without touching the accounts.
85 invoices have no customer that can be found and 2,755 link to no project (their job has
several projects, or none and no invoices of its own). Invoice numbers keep iPoint's number (`iP-1234`); the 147 reused numbers get `(2)` added, and
recurring templates end in `-T`.

**Open receivables are not in the ledger yet.** That is a separate step after the QuickBooks
check (open question 10), using ERPNext opening invoices.

### Receivables check (for the QuickBooks comparison)

The extract README counted 608 invoices with $3.09M due. Splitting that by document type:

| Document type | With a balance | Balance |
| --- | ---: | ---: |
| Invoice | 336 | $1,374,917 |
| Estimate | 146 | $1,639,665 |
| Recurring template | 126 | $71,912 |

So the real open AR in iPoint is about **$1.37M on 336 invoices** (a further $10K of
negative balances sits on other invoices, and 11 credit memos hold -$34.7K); the rest are estimates and
recurring templates that carry a "due" figure but were never billed. `open_ar.csv` lists the
336 invoices with customer, QuickBooks name, job, dates and amounts for the comparison.
118 payments ($672,350) are not fully applied to invoices (customer credits and deposits);
they are listed in `unapplied_payments.csv`.

## Decisions made (cheap to change now)

1. **Keep iPoint's 18 labor phases as Cascade phases**, instead of folding them into the proof
   of concept's seven (Pre-wire, Trim, ...). iPoint's phases carry the trade (LV, residential
   electrical, commercial) and their own rates, and every item points at one of them.
2. **Item code = part number**, not an iPoint number or a new series. Techs and purchasing know
   part numbers. Clashes are rare (9).
3. **Archived items and packages are imported, disabled**, because invoices point at them.
4. **Item groups are iPoint's categories, cleaned**, not a new tree. Easy to regroup later.
5. **Jobs are not customers.** One customer per company or household; jobs are projects.
6. **Invoices are a read-only archive**; open AR comes in separately after the QuickBooks check.
7. **Packages are priced from today's item prices**, as everywhere else in the proof of concept.

## Open questions

1. **Rough in Task / Trim Task:** 1,612 packages include both with zero hours. Are they how
   Cascade builds the field task list today? If so, they should become named tasks on the
   package (with hours) instead of being left out.
2. **Labor phases:** keep all 18 (+4), or merge to fewer phases with the trade as a skill
   (LV vs electrical)? "Estimating", "Meeting", "Travel" and "Job walkthrough" are not job
   labor; should they be phases or only activity types for timesheets?
3. **Stock items:** 14,262 items are iPoint "Inventory" and are imported as stock items. Does
   Cascade want stock tracked in ERPNext for all of them, or only for what is kept on the
   shelf (about 4,200 items have stock figures)?
4. **Items with accessories** (3,130): is it right that adding the item should add its
   accessories (the package form used here), and should a package that includes such an item
   also add its accessories? Today they are not added inside packages (674 rows).
5. **"Labor" items that are not labor:** 112 items such as "Labor RE Electrical .25 hrs" and
   "Can light labor-per can" are priced like materials. Keep them as items, or turn them into
   labor hours in a phase?
6. **Costs:** Unit_Cost is used. Unit_Hard_Cost, the MAP price and the margin and markup
   fields are not carried. Which cost does Cascade trust?
7. **Categories and systems:** 492 categories become item groups. Does Cascade want to clean
   them into a short list first (mapping_categories.csv has one row per category to edit)?
   About 3,360 items get no system.
8. **Duplicate customers:** 60 names are used twice or more ("Stackman Custom Homes"). Merge
   them before import, or keep both and merge in ERPNext?
9. **Proposals:** bring the 4,359 proposal headers (and their 1.39M lines) in as history too,
   or only the open estimates?
10. **Open AR:** check the 336 open invoices ($1.37M) against QuickBooks AR, then decide whether
    opening invoices come from iPoint or from QuickBooks.
11. **Payment terms, tax codes, sales reps:** they are kept as notes on the customer. Make them
    ERPNext Payment Terms Templates, Tax Categories and Sales Persons?
