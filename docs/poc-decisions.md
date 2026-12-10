# Proof of concept: choices made and questions for Cascade

These were decided quickly to get something demoable. Each one is cheap to change now and
expensive after go-live, so they are the things to get Cascade's reaction on.

## Choices made in the proof of concept

1. **Manufacturer is the stock Brand field**, not a new CI Manufacturer doctype. The plan lists
   CI Manufacturer; Brand already filters, reports and prints. Add the doctype only if Cascade needs
   manufacturer data Brand cannot hold (rep firm, dealer number, warranty terms).
2. **Systems and phases are records, not fixed lists** (CI System, CI Phase), seeded from the plan.
   Infrastructure was added as a system for wire and terminations not sold inside a package.
3. **Labor bills as one service item per phase** (`LAB-PREWIRE`, `LAB-TRIM`, ...), qty in hours.
   One labor line per phase per added package, in the same room. The alternative is one labor
   line per phase per quote, which is shorter but loses the room.
4. **Labor cost is a cost per hour on the phase**, not Activity Cost per employee yet. Good enough
   to show margin; the full build switches to Activity Cost.
5. **Material cost** comes from the Standard Buying price list, then valuation rate, then last
   purchase rate.
6. **Component labor is hours per package unit** (matching the plan's worked example table),
   not hours per component unit. If a row has no hours, the item's default labor x quantity is used.
7. **Quantity rules**: Per Package, Fixed (once per add), Per Zone, Per Foot. Per Foot's qty is the
   footage estimate per unit, replaced by a measured run when one is entered.
8. **A quote line's system is its package's system**, so the speaker wire in a speaker package
   totals under Audio. A line added by hand takes the item's system.
9. **Alternate groups use ERPNext's alternative-item flag**: the first component is the default,
   the rest follow it as alternatives (not in the total, chosen at Make Sales Order). Optional
   components are simply in or out when the package is added; tickable add-ons on the proposal
   are a later, custom feature.
10. **Location names are the path** (`Site / Floor / Room`), so they are unique across jobs and read
    well in reports. Quote lines show just the room name.
11. **Nested packages** are allowed to five levels; lines of the same item and phase are merged.
12. **No quote builder page yet.** Packages are added with a dialog on the normal Quotation form.
    The tree-and-lines builder page from the plan comes after Cascade reacts to the data model.

13. **Tasks are the labor.** Every labor hour on a package is a task with a name, phase, skill and
    checklist notes, so the quote's labor lines and the job's task list cannot disagree. The owner
    edits tasks on the item (default tasks) or on the package.
14. **One project Task per job task row**, titled "task (room)", using stock ERPNext Project and Task.
    Hours are the task's expected time and its weight for percent complete. The board is a stock
    Kanban board on Task by status, with cards showing phase, room, hours and skill, and grouping by
    phase, room or skill. Tasks are not yet grouped under phase parent tasks, and have no dependencies.
15. **Tasks of a dropped package stay behind** when the Sales Order is made; tasks added by hand on
    the quote come along. Re-running Create Job Tasks only adds tasks not created yet.
16. **Field app is a plain web page at `/tech`**, not a separate mobile app or Frappe UI build.
    It needs a connection (no offline mode yet) and uses stock Project, Task, Timesheet, comments
    and file attachments, so everything a tech does shows up in the desk.
17. **Technicians see no prices.** Equipment lists show item, model and quantity only.
18. **Time is logged to Timesheets** against the project and task, with the phase as Activity Type
    so cost per phase is available later. Entries stack after the tech's last entry to avoid overlaps.
19. **Photos are private Task attachments**; notes are Task comments.
20. **A change order is its own document that amends the Sales Order** through ERPNext's Update
    Items, not a new Quotation or an amended order. Approval is recorded in the desk (name, date,
    signature pad); client portal approval comes later. Approved change orders cannot be cancelled:
    a reversing change order is made instead, so the paper trail stays.
21. **Removing lines works on order rows or whole packages**, and only for quantities not yet
    delivered. A removed package's open tasks are cancelled; completed ones stay.
22. **Internal-error changes** add their lines at zero price, so the cost still shows on the job but
    the contract does not change.
23. **Schedule of values by system, with equipment and labor on separate lines**, plus one line
    per approved, billable change order. Original lines are the order today minus every change
    order, so change orders never move money between lines.
24. **Percent complete is suggested, not forced**: labor from completed task hours, equipment from
    delivered quantities, change order lines from their own tasks. The office edits any line.
    Stored materials are entered by hand.
25. **One pay application per period, built on the last submitted one.** Only one draft at a time.
26. **Accounting:** the invoice is for the gross amount earned this period (a Progress Billing
    service item, one line per schedule line), and a Journal Entry moves this period's retainage to a
    Retainage Receivable account. The invoice's outstanding amount then equals the current payment
    due. No sales tax is added to progress invoices yet, and the invoice is linked to the project, not
    to the order's rows, so the order's "% billed" does not move.

## Questions to ask during the demo
* Which jobs get AIA pay applications (commercial only?), and which use milestone billing?
  Retainage percent, and is it reduced at 50% complete?
* Should the schedule of values be by system, by phase, by floor or building, or per the GC's
  format? Equipment and labor separate or together?
* Who approves change orders on Cascade's side before the client sees them, and is there a dollar
  limit a project manager can approve alone?
* How is sales tax handled on progress invoices today, and on labor versus equipment?
* Do technicians need offline use (basements, new builds without internet)?
* Clock in/out per job, or log hours per task as in the demo? Who approves timesheets?

* How does Cascade price labor today: per phase, per system, one blended rate? Do clients see
  labor per room, per system, or one labor total?
* Are Good / Better / Best real today? Which package families have tiers?
* Which quantity rules come up that these four do not cover (per circuit, per drop, per square foot)?
* How are wire and spools bought: by the foot, by the spool, shared across rooms?
* Should the proposal show part numbers and per-item prices, or only room and system totals?
* What does a typical home have: how many rooms, packages, lines?
* Which iPoint fields on items and packages actually get used (the export will tell us what exists)?
* Who builds packages, and how often do they change?
* What does a Trello card hold today (checklists, photos, due dates, who is assigned)? What are the
  lists on their boards: phases, statuses, or technicians?
* Should tasks be per room, or rolled up per phase or floor for the field (one "Pre-wire, 2nd floor"
  card instead of a card per room)?
* Do technicians need to see prices or only the items and tasks?
