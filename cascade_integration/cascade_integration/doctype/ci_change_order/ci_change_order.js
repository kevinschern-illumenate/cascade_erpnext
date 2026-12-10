// Copyright (c) 2026, Cascade Integration and contributors
// For license information, please see license.txt

const CO_API = "cascade_integration.api.change_order";

frappe.ui.form.on("CI Change Order", {
	setup(frm) {
		frm.set_query("sales_order", () => ({ filters: { docstatus: 1, status: ["not in", ["Closed", "Completed"]] } }));
	},
	refresh(frm) {
		const colors = { Draft: "gray", Sent: "blue", Approved: "green", Rejected: "red", Cancelled: "red" };
		frm.page.set_indicator(__(frm.doc.status || "Draft"), colors[frm.doc.status] || "gray");
		if (frm.is_new() || frm.doc.docstatus !== 0) {
			if (frm.doc.docstatus === 1 && frm.doc.project) {
				frm.add_custom_button(__("Job Task Board"), () =>
					frappe.set_route("List", "Task", "Kanban", `${frm.doc.project} Tasks`)
				);
			}
			return;
		}
		frm.add_custom_button(__("Add Package"), () => co_add_package(frm), __("Lines"));
		frm.add_custom_button(__("Remove Lines"), () => co_remove_lines(frm), __("Lines"));
		frm.add_custom_button(__("Remove Package"), () => co_remove_package(frm), __("Lines"));
		if (frm.doc.status !== "Sent") {
			frm.add_custom_button(__("Mark Sent to Client"), () => co_status(frm, "Sent"), __("Status"));
		}
		if (frm.doc.status !== "Rejected") {
			frm.add_custom_button(__("Mark Rejected"), () => co_status(frm, "Rejected"), __("Status"));
		}
		const approve = frm.add_custom_button(__("Record Client Approval"), () => co_approve(frm));
		approve.addClass("btn-primary");
	},
	reason(frm) {
		frm.set_value("billable", frm.doc.reason === "Internal Error" ? 0 : 1);
	},
});

frappe.ui.form.on("CI Change Order Item", {
	qty: (frm) => frm.dirty(),
	rate: (frm) => frm.dirty(),
});

function co_saved(frm) {
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save the change order first."));
		return false;
	}
	return true;
}

function co_status(frm, status) {
	frappe.call({ method: `${CO_API}.set_status`, args: { change_order: frm.doc.name, status } }).then(() => frm.reload_doc());
}

function co_add_package(frm) {
	if (!co_saved(frm)) return;
	const d = new frappe.ui.Dialog({
		title: __("Add Package to Change Order"),
		fields: [
			{ fieldname: "package", fieldtype: "Link", options: "CI Package", label: __("Package"), reqd: 1, get_query: () => ({ filters: { disabled: 0 } }) },
			{ fieldname: "location", fieldtype: "Link", options: "CI Location", label: __("Room / Location") },
			{ fieldname: "col", fieldtype: "Column Break" },
			{ fieldname: "units", fieldtype: "Float", label: __("Units"), default: 1 },
			{ fieldname: "zones", fieldtype: "Int", label: __("Zones"), default: 1 },
			{ fieldname: "run_length_ft", fieldtype: "Float", label: __("Measured Cable Run (ft)") },
		],
		primary_action_label: __("Add"),
		primary_action(values) {
			frappe
				.call({ method: `${CO_API}.add_package`, args: { change_order: frm.doc.name, ...values }, freeze: true })
				.then((r) => {
					d.hide();
					frappe.show_alert({ message: __("{0} lines and {1} tasks added", [r.message.lines, r.message.tasks]), indicator: "green" });
					frm.reload_doc();
				});
		},
	});
	d.show();
}

function co_order_lines(frm) {
	return frappe.call(`${CO_API}.order_lines`, { sales_order: frm.doc.sales_order }).then((r) => r.message || []);
}

function co_remove_lines(frm) {
	if (!co_saved(frm)) return;
	co_order_lines(frm).then((lines) => {
		const d = new frappe.ui.Dialog({
			title: __("Remove Lines from {0}", [frm.doc.sales_order]),
			size: "extra-large",
			fields: [
				{
					fieldname: "rows",
					fieldtype: "Table",
					label: __("Order lines"),
					cannot_add_rows: true,
					in_place_edit: true,
					data: lines.map((l) => ({ ...l, remove_qty: 0 })),
					fields: [
						{ fieldname: "so_detail", fieldtype: "Data", hidden: 1 },
						{ fieldname: "location", fieldtype: "Data", label: __("Room"), in_list_view: 1, read_only: 1, columns: 2 },
						{ fieldname: "item_name", fieldtype: "Data", label: __("Item"), in_list_view: 1, read_only: 1, columns: 3 },
						{ fieldname: "package", fieldtype: "Data", label: __("Package"), in_list_view: 1, read_only: 1, columns: 2 },
						{ fieldname: "qty", fieldtype: "Float", label: __("On Order"), in_list_view: 1, read_only: 1, columns: 1 },
						{ fieldname: "remove_qty", fieldtype: "Float", label: __("Remove Qty"), in_list_view: 1, columns: 1 },
					],
				},
			],
			primary_action_label: __("Add Remove Lines"),
			primary_action(values) {
				const rows = (values.rows || []).filter((r) => flt(r.remove_qty) > 0).map((r) => ({ so_detail: r.so_detail, qty: r.remove_qty }));
				if (!rows.length) return frappe.msgprint(__("Enter a quantity to remove on at least one line."));
				frappe.call({ method: `${CO_API}.remove_lines`, args: { change_order: frm.doc.name, rows }, freeze: true }).then(() => {
					d.hide();
					frm.reload_doc();
				});
			},
		});
		d.show();
	});
}

function co_remove_package(frm) {
	if (!co_saved(frm)) return;
	co_order_lines(frm).then((lines) => {
		const seen = {};
		lines.forEach((l) => {
			if (l.package_instance && !seen[l.package_instance]) seen[l.package_instance] = `${l.location || "-"}: ${l.package}`;
		});
		const options = Object.entries(seen).map(([value, label]) => ({ value, label }));
		if (!options.length) return frappe.msgprint(__("The order has no packages."));
		frappe.prompt(
			[{ fieldname: "instance", fieldtype: "Select", label: __("Package to remove"), options, reqd: 1 }],
			(v) =>
				frappe
					.call({ method: `${CO_API}.remove_package`, args: { change_order: frm.doc.name, package_instance: v.instance }, freeze: true })
					.then(() => frm.reload_doc()),
			__("Remove Package"),
			__("Remove")
		);
	});
}

function co_approve(frm) {
	if (!co_saved(frm)) return;
	const d = new frappe.ui.Dialog({
		title: __("Record Client Approval"),
		fields: [
			{
				fieldname: "summary",
				fieldtype: "HTML",
				options: `<p>${__("Price change")}: <b>${format_currency(frm.doc.price_change, frm.doc.currency)}</b>.
				${__("New contract total")}: <b>${format_currency(frm.doc.new_contract, frm.doc.currency)}</b>.</p>
				<p class="text-muted">${__("Approving updates the Sales Order lines and adds the job tasks.")}</p>`,
			},
			{ fieldname: "approved_by", fieldtype: "Data", label: __("Approved By"), reqd: 1, default: frm.doc.customer_name },
			{ fieldname: "approved_on", fieldtype: "Date", label: __("Approved On"), default: frappe.datetime.get_today() },
			{ fieldname: "signature", fieldtype: "Signature", label: __("Client Signature") },
		],
		primary_action_label: __("Approve and Update Job"),
		primary_action(values) {
			frappe
				.call({ method: `${CO_API}.approve`, args: { change_order: frm.doc.name, ...values }, freeze: true, freeze_message: __("Updating the order...") })
				.then(() => {
					d.hide();
					frappe.show_alert({ message: __("Approved. The Sales Order and job tasks are updated."), indicator: "green" });
					frm.reload_doc();
				});
		},
	});
	d.show();
}
