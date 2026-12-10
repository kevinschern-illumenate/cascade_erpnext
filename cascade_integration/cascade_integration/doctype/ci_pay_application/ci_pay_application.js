// Copyright (c) 2026, Cascade Integration and contributors
// For license information, please see license.txt

const PAY_API = "cascade_integration.api.billing";

frappe.ui.form.on("CI Pay Application", {
	setup(frm) {
		frm.set_query("sales_order", () => ({ filters: { docstatus: 1 } }));
	},
	refresh(frm) {
		if (frm.doc.docstatus === 0 && !frm.is_new()) {
			frm.add_custom_button(__("Fill from Job Progress"), () => {
				if (frm.is_dirty()) return frappe.msgprint(__("Save first."));
				frappe.call({ method: `${PAY_API}.fill_from_progress`, args: { pay_application: frm.doc.name }, freeze: true }).then((r) => {
					frappe.show_alert({ message: __("{0} lines updated from completed tasks and deliveries", [r.message.changed]), indicator: "green" });
					frm.reload_doc();
				});
			});
			frm.add_custom_button(__("Refresh Schedule of Values"), () => {
				if (frm.is_dirty()) return frappe.msgprint(__("Save first."));
				frappe.call({ method: `${PAY_API}.refresh_lines`, args: { pay_application: frm.doc.name }, freeze: true }).then(() => frm.reload_doc());
			});
		}
		if (frm.doc.docstatus === 1) {
			if (frm.doc.sales_invoice) {
				frm.add_custom_button(__("Sales Invoice"), () => frappe.set_route("Form", "Sales Invoice", frm.doc.sales_invoice), __("View"));
			}
			if (frm.doc.retainage_entry) {
				frm.add_custom_button(__("Retainage Entry"), () => frappe.set_route("Form", "Journal Entry", frm.doc.retainage_entry), __("View"));
			}
		}
		if (frm.doc.project) {
			frm.add_custom_button(__("Job Financials"), () => window.cascade_job_financials(frm.doc.project), __("View"));
		}
	},
	sales_order(frm) {
		// A new schedule is built from the order on save.
		frm.clear_table("lines");
		frm.refresh_field("lines");
	},
});

frappe.ui.form.on("CI Pay Application Line", {
	percent_complete(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		const target = (flt(row.scheduled_value) * flt(row.percent_complete)) / 100;
		frappe.model.set_value(cdt, cdn, "this_period", flt(target - flt(row.from_previous) - flt(row.materials_stored), 2));
	},
});
