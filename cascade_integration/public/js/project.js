// Cascade Integration: links from the Project form to the field app and the task board.
frappe.ui.form.on("Project", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Open in Field App"), () => window.open(`/tech#/p/${encodeURIComponent(frm.doc.name)}`), __("Cascade"));
		frm.add_custom_button(__("Job Financials"), () => cascade_job_financials(frm.doc.name), __("Cascade"));
		if (frm.doc.sales_order) {
			frm.add_custom_button(__("New Change Order"), () => cascade_new_change_order(frm.doc.sales_order), __("Cascade"));
			frm.add_custom_button(__("Pay Application"), () => cascade_new_pay_application(frm.doc.sales_order), __("Cascade"));
		}
		frm.add_custom_button(
			__("Job Task Board"),
			() => frappe.set_route("List", "Task", "Kanban", `${frm.doc.name} Tasks`),
			__("Cascade")
		);
	},
});
