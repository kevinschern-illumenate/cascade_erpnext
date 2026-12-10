// Cascade Integration: links from the Project form to the field app and the task board.
frappe.ui.form.on("Project", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Open in Field App"), () => window.open(`/tech#/p/${encodeURIComponent(frm.doc.name)}`), __("Cascade"));
		frm.add_custom_button(
			__("Job Task Board"),
			() => frappe.set_route("List", "Task", "Kanban", `${frm.doc.name} Tasks`),
			__("Cascade")
		);
	},
});
