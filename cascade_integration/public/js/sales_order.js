// Cascade Integration: job tasks on the Sales Order.
frappe.ui.form.on("Sales Order", {
	refresh(frm) {
		if (frm.is_new()) return;
		if (frm.doc.docstatus === 1 && (frm.doc.ci_tasks || []).length) {
			frm.add_custom_button(
				frm.doc.project ? __("Update Job Tasks") : __("Create Job Tasks"),
				() =>
					frappe
						.call({
							method: "cascade_integration.api.job.create_job_tasks",
							args: { sales_order: frm.doc.name },
							freeze: true,
						})
						.then((r) => {
							frappe.show_alert({
								message: __("{0} tasks created in {1}", [r.message.created, r.message.project]),
								indicator: "green",
							});
							frm.reload_doc();
							frappe.set_route("List", "Task", "Kanban", r.message.board);
						}),
				__("Cascade")
			);
		}
		if (frm.doc.project) {
			frm.add_custom_button(
				__("Job Task Board"),
				() => frappe.set_route("List", "Task", "Kanban", `${frm.doc.project} Tasks`),
				__("Cascade")
			);
		}
		if (frm.doc.docstatus === 1) {
			frm.add_custom_button(__("New Change Order"), () => cascade_new_change_order(frm.doc.name), __("Cascade"));
			frm.add_custom_button(__("Pay Application"), () => cascade_new_pay_application(frm.doc.name), __("Cascade"));
			if (frm.doc.project) {
				frm.add_custom_button(__("Job Financials"), () => cascade_job_financials(frm.doc.project), __("Cascade"));
			}
		}
		if ((frm.doc.ci_tasks || []).length) {
			frm.add_custom_button(__("Job Task Hours"), () => cascade_show_task_hours(frm), __("Cascade"));
		}
	},
});

window.cascade_show_task_hours =
	window.cascade_show_task_hours ||
	function (frm) {
	frappe
		.call("cascade_integration.api.job.task_summary", { doctype: frm.doctype, name: frm.doc.name })
		.then((r) => {
			const data = r.message;
			const table = (title, rows) => `<h5 class="mt-3">${title}</h5>
			<table class="table table-sm table-bordered"><tbody>${rows
				.map(
					(g) =>
						`<tr><td>${frappe.utils.escape_html(g.key)}</td><td class="text-right" style="width:30%">${g.hours} h</td></tr>`
				)
				.join("")}</tbody></table>`;
			const d = new frappe.ui.Dialog({
				title: __("{0} tasks, {1} estimated hours", [data.tasks, data.hours]),
				fields: [{ fieldname: "html", fieldtype: "HTML" }],
			});
			d.fields_dict.html.$wrapper.html(
				table(__("By Phase"), data.phase) + table(__("By Skill"), data.skill) + table(__("By Room"), data.room)
			);
			d.show();
		});
};
