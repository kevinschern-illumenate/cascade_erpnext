frappe.ui.form.on("CI Package", {
	refresh(frm) {
		if (!frm.is_new()) {
			frm.add_custom_button(__("Preview Expansion"), () => cascade_preview_package(frm));
		}
	},
});

function cascade_preview_package(frm) {
	const d = new frappe.ui.Dialog({
		title: __("Preview: {0}", [frm.doc.package_name]),
		size: "extra-large",
		fields: [
			{ fieldname: "units", fieldtype: "Float", label: __("Units"), default: 1 },
			{ fieldname: "col1", fieldtype: "Column Break" },
			{ fieldname: "zones", fieldtype: "Int", label: __("Zones"), default: 1 },
			{ fieldname: "col2", fieldtype: "Column Break" },
			{ fieldname: "run_length_ft", fieldtype: "Float", label: __("Measured Run (ft)") },
			{ fieldname: "sec", fieldtype: "Section Break" },
			{ fieldname: "preview", fieldtype: "HTML" },
		],
		primary_action_label: __("Refresh"),
		primary_action: () => render(),
	});
	const render = () => {
		const v = d.get_values();
		frappe
			.call("cascade_integration.api.packages.preview_package", {
				package: frm.doc.name,
				units: v.units,
				zones: v.zones,
				run_length_ft: v.run_length_ft,
			})
			.then((r) => d.fields_dict.preview.$wrapper.html(cascade_lines_table(r.message)));
	};
	d.show();
	render();
}

window.cascade_lines_table = window.cascade_lines_table || function (data) {
	const fmt = (v) => format_currency(v, data.currency);
	const rows = data.lines
		.map(
			(l) => `<tr class="${l.is_alternative ? "text-muted" : ""}">
			<td>${frappe.utils.escape_html(l.item_code)}<div class="small text-muted">${frappe.utils.escape_html(l.item_name || "")}</div></td>
			<td>${frappe.utils.escape_html(l.line_type)}</td>
			<td>${frappe.utils.escape_html(l.phase || "")}</td>
			<td class="text-right">${l.qty} ${frappe.utils.escape_html(l.uom || "")}</td>
			<td class="text-right">${fmt(l.rate)}</td>
			<td class="text-right">${fmt(l.amount)}</td>
			<td class="text-right">${fmt(l.cost_amount)}</td>
			<td>${l.is_alternative ? __("Option") : ""}</td></tr>`
		)
		.join("");
	return `<table class="table table-sm table-bordered">
		<thead><tr><th>${__("Item")}</th><th>${__("Type")}</th><th>${__("Phase")}</th><th class="text-right">${__("Qty")}</th>
		<th class="text-right">${__("Rate")}</th><th class="text-right">${__("Sell")}</th><th class="text-right">${__("Cost")}</th><th></th></tr></thead>
		<tbody>${rows}</tbody>
		<tfoot><tr><th colspan="5">${__("Total (options excluded)")} · ${data.labor_hours} h ${__("labor")}</th>
		<th class="text-right">${fmt(data.sell)}</th><th class="text-right">${fmt(data.cost)}</th>
		<th>${data.margin_pct}%</th></tr></tfoot></table>${window.cascade_tasks_table ? window.cascade_tasks_table(data.tasks) : cascade_pkg_tasks(data.tasks)}`;
};

function cascade_pkg_tasks(tasks) {
	if (!tasks || !tasks.length) return "";
	const rows = tasks
		.map(
			(t) => `<tr><td>${frappe.utils.escape_html(t.task)}${
				t.notes ? `<div class="small text-muted">${frappe.utils.escape_html(t.notes)}</div>` : ""
			}</td><td>${frappe.utils.escape_html(t.phase || "")}</td><td>${frappe.utils.escape_html(t.skill || "")}</td>
			<td class="text-right">${t.hours} h</td></tr>`
		)
		.join("");
	return `<h5 class="mt-3">${__("Job tasks")}</h5><table class="table table-sm table-bordered">
	<thead><tr><th>${__("Task")}</th><th>${__("Phase")}</th><th>${__("Skill")}</th><th class="text-right">${__("Est. hours")}</th></tr></thead>
	<tbody>${rows}</tbody></table>`;
}
