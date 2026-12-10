# Cascade Integration

Custom Frappe app for Cascade on ERPNext v16 (with Frappe CRM and Frappe HR). It replaces the
selling side of D-Tools and iPoint: a product library with integrator fields, a package engine
that expands into quote lines with labor by phase, and quotes organized by room, system and phase.

**Status: proof of concept.** It covers the demoable core of the build plan (modules 3 to 5, in
part) so Cascade can react to it. Data is placeholder until the iPoint export is available.

## What is in the proof of concept

| Area | What you can do |
| --- | --- |
| Product library | Item has an **Integrator** tab: model number, system, data sheet, discontinued, rack units, watts, BTU/h, PoE watts, weight, default labor hours per phase, and the source system and ID it was imported from. Manufacturer is the stock Brand. |
| Systems and phases | **CI System** (Audio, Video, Network, Control, Lighting Control, Security, Surveillance, Shades, Electrical, Infrastructure) and **CI Phase** (Pre-wire, Trim, Install, Programming, Commissioning, Project Management, Electrical). Each phase names the service item that bills its labor and a cost per hour. |
| Job locations | **CI Location** tree per job: Site, Building, Floor, Room, Area, Rack. Names are the readable path (`Henderson Residence (Demo) / Main Floor / Kitchen`). "Add Rooms" on a site or floor adds many at once. |
| Package engine | **CI Package**: system, Good / Better / Best tier, proposal text and image, components (item or nested package, quantity rule, phase, labor hours, optional, alternate group) and extra labor rows. The form shows sell, cost, margin and labor hours for one unit, and "Preview Expansion" shows the lines for any units, zones and cable length. |
| Quoting | On a Quotation, set the **Job Site**, then **Cascade > Add Package** picks a room and a package, previews the lines, and writes real quote lines: materials, then one labor line per phase, all sharing a package instance ID. **Copy Room** copies a room's lines to other rooms. **Remove Package** removes one added package. **Totals by Room / System / Phase** shows sell, cost, margin and labor hours. Every line has location, system, phase, package, unit cost and margin; the quote has total cost, margin and labor hours. |
| Job tasks | Items carry **default tasks** (task, phase, hours per unit, skill, checklist notes) and packages carry **tasks** (component labor rows and package task rows). Adding a package fills the quote's **Job Tasks** tab with every task for that room, with estimated hours. The task hours are the labor hours, so the labor lines and the task list always agree. The Sales Order brings over the tasks of the packages the client kept, and **Cascade > Create Job Tasks** on the submitted order makes a Project, one Task per row (room, phase, skill, item or package, hours, checklist) and a Trello-style **Job Task Board** (Open, Working, Pending Review, Completed, groupable by phase, room or skill). |
| Proposal print | **Cascade Proposal by Room** print format: each room with its equipment grouped by system, its labor, its alternatives, and a room subtotal. |
| Change orders | **CI Change Order** on a submitted Sales Order (Sales Order or Project > Cascade > New Change Order): add packages or items (with their tasks), remove order lines or a whole package, reason (Client Request, Site Condition, Internal Error), billable or not, price, cost, margin and labor hours of the change, and the contract before and after. Status goes Draft, Sent, Approved or Rejected. **Record Client Approval** takes the client's name and signature and submits it, which updates the Sales Order through ERPNext's Update Items, adds its tasks to the project, and cancels the open tasks of a removed package. Internal-error changes go on the order at no charge; their cost still counts. Prints as **Cascade Change Order** with a signature block. |
| Progress billing | **CI Pay Application** (AIA G702 / G703 style) on a submitted Sales Order: a schedule of values by system (equipment and labor lines) plus one line per approved change order, From Previous, This Period, Materials Stored, % complete, balance to finish and retainage per line, and the G702 summary (original contract, net change orders, contract to date, completed and stored, retainage, previous certificates, current payment due). **Fill from Job Progress** sets % complete from completed task hours and delivered equipment. Submitting makes the Sales Invoice for the gross amount and a Journal Entry moving the retainage to a **Retainage Receivable** account; **Release Retainage** on the final application bills it. Prints as **Cascade Pay Application** (application page and continuation sheet). |
| Project links | Change orders, pay applications, Sales Invoices (and timesheets, purchases and stock issues, as stock) all carry the Project. **Cascade > Job Financials** on the Project or Sales Order shows original and revised contract, approved and pending change orders, billed, received, retainage held, left to bill, estimated cost and margin, cost to date, and estimated against logged hours. The Project and Sales Order Connections tabs list the change orders and pay applications. |
| Demo data | 40 placeholder items (33 products, 7 labor items), 10 packages (including the plan's worked ceiling speaker example, Good / Better / Best tiers, an alternate group, an optional component and a nested Media Room package) and a demo house with a 13-package quote. |

Lines are ordinary Quotation Items, so stock reports, printing, "Make Sales Order" and the rest of
ERPNext keep working. The location, system and phase fields are also on Sales Order Item, so they
carry over to the order.

See [docs/poc-decisions.md](docs/poc-decisions.md) for the choices made in the proof of concept and
the questions to ask Cascade during the demo.

## Package rules

When a package is added to a room you give **units** (how many), **zones** (default 1) and,
optionally, a **measured cable run** in feet.

| Quantity rule | Quantity on the quote |
| --- | --- |
| Per Package | qty x units |
| Fixed | qty, once per add |
| Per Zone | qty x zones |
| Per Foot | qty is feet per unit (qty x units), unless a measured run is entered, which replaces it |

* **Component labor** is hours per package unit in the row's phase, scaled the same way as the row.
  When a row has no hours, the item's default labor (Integrator tab) x quantity is used.
* **Package labor rows** add labor not tied to a component (programming per zone, project
  management) with their own basis: Per Package, Per Zone or Fixed.
* **Alternate groups**: the first component of a group is the default; the others are added as
  ERPNext alternative lines right after it. Alternatives are shown on the quote but are not in the
  total or the labor hours, and the client's choice is made at "Make Sales Order".
* **Optional** components are left out unless "Include optional components" is ticked.
* **Nested packages** expand recursively (up to five levels); a package that includes itself is refused.
* Labor becomes one quote line per phase per added package, using the phase's labor item.
* Editing a package never changes quotes already built from it.

The rules are in `cascade_integration/cascade_integration/package_engine.py`, which is plain Python
and unit tested without a site (`python -m unittest discover -s tests/unit`).

## Setting up a proof-of-concept site (Frappe Cloud)

1. Create a bench on **version-16** with the apps **ERPNext**, **CRM** and **HR**, and add this
   repository as a custom app (branch `main` once merged, or the pull request branch to try it early).
2. Create a site with ERPNext, CRM, HR and Cascade Integration installed.
3. Finish the ERPNext setup wizard (company, currency USD, fiscal year).
4. Load the demo data from the bench console or a shell on the bench:

   ```
   bench --site <site> execute cascade_integration.demo.load.run
   ```

   It prints the name of the demo quotation. Running it again keeps the existing records and
   makes another quote. To also have a won job with its project and task board, run
   `bench --site <site> execute cascade_integration.demo.load.win_quote` (it makes a new quote,
   submits it, makes and submits the Sales Order, and creates the job tasks).
5. Open the quotation: **Cascade > Totals by Room / System / Phase**, **Add Package**, **Copy Room**,
   then **Print > Cascade Proposal by Room**.

## Full demo: five jobs at every stage

`bench --site <site> execute cascade_integration.demo.scenarios.run` loads the catalog (57 items,
20 packages) and five jobs, about three minutes on a fresh site:

| Job | Stage |
| --- | --- |
| Alvarez Residence (Demo) | Draft quote, 18 packages in 8 rooms, Good / Better / Best |
| Kim Residence (Demo) | Won 2 days ago, 52 open tasks on the board, a change order sent to the client |
| Henderson Residence (Demo) | Mid-job: pre-wire logged, 3 approved change orders, pay application 1 billed, 2 in draft |
| Lakeview Dental (Demo) | Commercial: 2 change orders, 2 pay applications (first paid), time and deliveries |
| Nguyen Residence (Demo) | Closed: all tasks done and logged, delivered, 3 pay applications, retainage released, paid |

Demo technicians (Employees) log time on past dates, so job costs are real. The job definitions are
in `demo/sample_data/demo_jobs.json`.

## Demo script (about 15 minutes)

1. **Item** `DEMO-SPK-IC65`: the Integrator tab, default labor by phase, source system.
2. **CI Package** "Ceiling Speaker Pair": the worked example from the plan. Components with quantity
   rules and labor, the alternate speaker group, programming per zone. "Preview Expansion" with
   3 units, 2 zones.
3. **CI Package** "Media Room": a package made of packages.
4. **CI Location** tree for the demo house.
5. **Quotation** for the demo house: lines by room and system, Totals by Room / System / Phase,
   margin, Add Package (Good vs Better vs Best in the Primary Bedroom), Copy Room (Kitchen to
   Office), Remove Package.
6. **Job Tasks** tab on the quote and **Cascade > Job Task Hours** (hours by phase, skill, room).
7. **Print** the Cascade Proposal by Room, then **Make Sales Order** to show the fields and tasks
   carry over. Submit it and use **Cascade > Create Job Tasks** to open the job's task board.
8. **Field app** at `/tech` on a phone (or Project > Cascade > Open in Field App). To get a job
   with some progress already, run `bench --site <site> execute cascade_integration.demo.load.win_quote`.
9. **Change orders and billing**: run `bench --site <site> execute cascade_integration.demo.billing.run`
   after `win_quote`. It makes three approved change orders (patio speakers and camera added, one
   access point deleted, and a no-charge internal-error cable run), pay application 1 (submitted,
   with an invoice and retainage) and pay application 2 (draft). Open the Sales Order's Connections,
   the change orders, the pay applications and their print, and **Cascade > Job Financials**.

## Technician field app (`/tech`)

A mobile web page for technicians, served by the app (no separate install). Sign in with any user
that has the Projects User role.

* **Home:** my open tasks and the list of active jobs with progress and the current phase.
* **Job dashboard:** site address (opens maps), client contact (tap to call), percent done, open
  tasks, estimated and logged hours, and four tabs: Tasks (Open / Mine / All, filter by room),
  Phases (progress and hours per phase), Rooms, and Equipment by room (no prices).
* **Task:** start, needs review, complete, assign to me, checklist notes from the package, log time
  (creates a submitted Timesheet with the phase as Activity Type), photos (private attachments,
  phone camera), and notes for the office or the next tech.

## Importing the iPoint data

`cascade_integration/ipoint/` imports the iPoint extract: labor phases, brands, item groups,
suppliers, items, prices and packages, then customers, addresses, contacts, projects and the
invoice history (as read-only **CI Legacy Invoice** records that do not post to the ledger).
Make the upload with `python -m cascade_integration.ipoint.prepare <extract folder> ipoint_all.zip`,
then attach it to a **CI Import Run** in the desk and run a dry run first. Re-running updates the
records instead of copying them. The mapping, the decisions made and the open questions are in
[docs/ipoint-mapping.md](docs/ipoint-mapping.md).

## Replacing the placeholder data with iPoint data

The sample files in `cascade_integration/demo/sample_data/` are shaped like the import the real
catalog needs, so the iPoint extract can be mapped onto them:

* `items.json`: item code, name, item group, brand (manufacturer), model, system, unit, stock item,
  sell rate, cost rate, default tasks (task, phase, hours per unit, skill, notes), rack units, watts,
  BTU/h, PoE watts, weight.
* `packages.json`: package name, system, tier, proposal text, components (item or package, qty,
  quantity rule, phase, labor hours, task, skill, task notes, optional, alternate group, notes) and
  task rows (task, phase, hours, basis, skill, notes).

Imported records should set `ci_source_system` (for example `iPoint`) and `ci_source_id` on Items,
and `source_system` / `source_id` on CI Package, so re-imports can match them. Demo records use
`Sample` and can be found and deleted with a filter on that field.

## Not in the proof of concept (from the plan, for later phases)

Quote builder Desk page (tree on the left, lines in the middle), margin approval workflow, Good /
Better / Best whole-package swaps and tickable add-ons on the proposal, branded web proposal with
e-signature and deposit, distributor price feeds, wire spool rounding at purchase, amplifier
sizing from channels, labor cost from Activity Cost per employee, task dependencies and phase
project templates, dispatch, offline field app, client portal approval for change orders and pay applications, milestone
billing button for residential jobs, sales tax on progress invoices, job cost and WIP reports, service
and the plan designer.

## Development

```
python -m unittest discover -s tests/unit          # package engine, no site needed
bench --site <site> run-tests --app cascade_integration   # integration tests on a site
ruff check . && ruff format --check .
```

Patterns are adapted from the ilLumenate app (`illumenate_lighting`): custom fields created in
code at install and migrate, a schedule-to-quote converter that writes ordinary quote lines, and
tab-indented, ruff-formatted Python. This app does not depend on it.

## License

MIT
