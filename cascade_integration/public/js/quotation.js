// Cascade Integration: packages, rooms and totals on the Quotation form.
frappe.ui.form.on("Quotation", {
	setup(frm) {
		frm.set_query("ci_site", () => ({ filters: { location_type: "Site" } }));
		frm.set_query("ci_location", "items", () => cascade_location_query(frm));
	},
	refresh(frm) {
		frm.set_query("ci_location", "items", () => cascade_location_query(frm));
		if (frm.doc.docstatus === 0 && !frm.is_new()) {
			frm.add_custom_button(__("Add Package"), () => cascade_add_package(frm), __("Cascade"));
			frm.add_custom_button(__("Copy Room"), () => cascade_copy_room(frm), __("Cascade"));
			frm.add_custom_button(__("Remove Package"), () => cascade_remove_package(frm), __("Cascade"));
		}
		if (!frm.is_new()) {
			frm.add_custom_button(__("Totals by Room / System / Phase"), () => cascade_show_totals(frm), __("Cascade"));
			if ((frm.doc.ci_tasks || []).length) {
				frm.add_custom_button(__("Job Task Hours"), () => cascade_task_hours(frm), __("Cascade"));
			}
		}
		if (frm.doc.ci_site) {
			frm.add_custom_button(__("Job Locations"), () => frappe.set_route("Tree", "CI Location"), __("Cascade"));
		}
	},
});

function cascade_task_hours(frm) {
	window.cascade_show_task_hours(frm);
}

function cascade_location_query(frm) {
	if (!frm.doc.ci_site) return {};
	return {
		query: "cascade_integration.api.quote_queries.locations_in_site",
		filters: { site: frm.doc.ci_site },
	};
}

function cascade_need_site(frm) {
	if (!frm.doc.ci_site) {
		frappe.msgprint(__("Set the Job Site first, so rooms can be picked from its location tree."));
		return true;
	}
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save the quotation first."));
		return true;
	}
	return false;
}

function cascade_add_package(frm) {
	if (cascade_need_site(frm)) return;
	const d = new frappe.ui.Dialog({
		title: __("Add Package"),
		size: "extra-large",
		fields: [
			{
				fieldname: "location",
				fieldtype: "Link",
				options: "CI Location",
				label: __("Room / Location"),
				reqd: 1,
				get_query: () => cascade_location_query(frm),
			},
			{
				fieldname: "package",
				fieldtype: "Link",
				options: "CI Package",
				label: __("Package"),
				reqd: 1,
				get_query: () => ({ filters: { disabled: 0 } }),
				onchange: () => preview(),
			},
			{ fieldname: "col1", fieldtype: "Column Break" },
			{ fieldname: "units", fieldtype: "Float", label: __("Units"), default: 1, onchange: () => preview() },
			{ fieldname: "zones", fieldtype: "Int", label: __("Zones"), default: 1, onchange: () => preview() },
			{
				fieldname: "run_length_ft",
				fieldtype: "Float",
				label: __("Measured Cable Run (ft)"),
				description: __("Optional. Replaces the package's per-unit footage estimate."),
				onchange: () => preview(),
			},
			{
				fieldname: "include_optional",
				fieldtype: "Check",
				label: __("Include optional components"),
				onchange: () => preview(),
			},
			{ fieldname: "sec", fieldtype: "Section Break", label: __("Lines to be added") },
			{ fieldname: "preview", fieldtype: "HTML" },
		],
		primary_action_label: __("Add to Quote"),
		primary_action(values) {
			frappe
				.call({
					method: "cascade_integration.api.packages.add_package",
					args: { quotation: frm.doc.name, ...values },
					freeze: true,
				})
				.then((r) => {
					d.hide();
					frappe.show_alert({
						message: __("Added {0} lines and {1} tasks ({2} h labor)", [
							r.message.lines,
							r.message.tasks,
							r.message.labor_hours,
						]),
						indicator: "green",
					});
					frm.reload_doc();
				});
		},
	});
	const preview = frappe.utils.debounce(() => {
		const v = d.get_values(true);
		if (!v.package) return;
		frappe
			.call("cascade_integration.api.packages.preview_package", {
				package: v.package,
				units: v.units,
				zones: v.zones,
				run_length_ft: v.run_length_ft,
				include_optional: v.include_optional,
				price_list: frm.doc.selling_price_list,
			})
			.then((r) => d.fields_dict.preview.$wrapper.html(cascade_lines_table(r.message)));
	}, 300);
	d.show();
}

function cascade_rooms_on_quote(frm) {
	return [...new Set((frm.doc.items || []).map((r) => r.ci_location).filter(Boolean))];
}

function cascade_copy_room(frm) {
	if (cascade_need_site(frm)) return;
	const rooms = cascade_rooms_on_quote(frm);
	if (!rooms.length) {
		frappe.msgprint(__("No lines have a location yet."));
		return;
	}
	frappe.call("cascade_integration.api.locations.site_locations", { site: frm.doc.ci_site }).then((r) => {
		const targets = r.message.filter((l) => !l.is_group).map((l) => ({ label: l.name, value: l.name }));
		const d = new frappe.ui.Dialog({
			title: __("Copy Room"),
			fields: [
				{ fieldname: "from_location", fieldtype: "Select", label: __("Copy from"), options: rooms, reqd: 1 },
				{ fieldname: "to_locations", fieldtype: "MultiCheck", label: __("To"), options: targets, columns: 2 },
			],
			primary_action_label: __("Copy"),
			primary_action(values) {
				if (!values.to_locations || !values.to_locations.length) return;
				frappe
					.call({
						method: "cascade_integration.api.packages.copy_room",
						args: { quotation: frm.doc.name, ...values },
						freeze: true,
					})
					.then((res) => {
						d.hide();
						frappe.show_alert({ message: __("{0} lines copied", [res.message]), indicator: "green" });
						frm.reload_doc();
					});
			},
		});
		d.show();
	});
}

function cascade_remove_package(frm) {
	const instances = {};
	(frm.doc.items || []).forEach((r) => {
		if (r.ci_package_instance && !instances[r.ci_package_instance]) {
			instances[r.ci_package_instance] = `${r.ci_package} · ${r.ci_location || ""} (${r.ci_package_instance})`;
		}
	});
	const options = Object.entries(instances).map(([value, label]) => ({ value, label }));
	if (!options.length) {
		frappe.msgprint(__("No package lines on this quote."));
		return;
	}
	frappe.prompt(
		[{ fieldname: "instance", fieldtype: "Select", label: __("Package"), options, reqd: 1 }],
		(v) =>
			frappe
				.call({
					method: "cascade_integration.api.packages.remove_package_instance",
					args: { quotation: frm.doc.name, instance: v.instance },
					freeze: true,
				})
				.then(() => frm.reload_doc()),
		__("Remove Package"),
		__("Remove")
	);
}

function cascade_show_totals(frm) {
	frappe.call("cascade_integration.api.quotation.quote_summary", { quotation: frm.doc.name }).then((r) => {
		const data = r.message;
		const fmt = (v) => format_currency(v, data.currency);
		const table = (title, rows) => `<h5 class="mt-3">${title}</h5>
			<table class="table table-sm table-bordered"><thead><tr><th></th><th class="text-right">${__("Sell")}</th>
			<th class="text-right">${__("Cost")}</th><th class="text-right">${__("Margin")}</th><th class="text-right">${__("Labor h")}</th></tr></thead>
			<tbody>${rows
				.map(
					(g) => `<tr><td>${frappe.utils.escape_html(g.label || g.key)}</td><td class="text-right">${fmt(g.sell)}</td>
				<td class="text-right">${fmt(g.cost)}</td><td class="text-right">${g.margin_pct}%</td><td class="text-right">${g.hours}</td></tr>`
				)
				.join("")}</tbody></table>`;
		const d = new frappe.ui.Dialog({
			title: __("Totals: {0}", [frm.doc.name]),
			size: "large",
			fields: [{ fieldname: "html", fieldtype: "HTML" }],
		});
		d.fields_dict.html.$wrapper.html(
			table(__("By Room"), data.location) + table(__("By System"), data.system) + table(__("By Phase"), data.phase)
		);
		d.show();
	});
}

// Shared with the CI Package form; defined there too in case the Quotation loads first.
window.cascade_lines_table =
	window.cascade_lines_table ||
	function (data) {
		const fmt = (v) => format_currency(v, data.currency);
		const rows = data.lines
			.map(
				(l) => `<tr class="${l.is_alternative ? "text-muted" : ""}">
			<td>${frappe.utils.escape_html(l.item_code)}<div class="small text-muted">${frappe.utils.escape_html(l.item_name || "")}</div></td>
			<td>${frappe.utils.escape_html(l.line_type)}</td><td>${frappe.utils.escape_html(l.phase || "")}</td>
			<td class="text-right">${l.qty} ${frappe.utils.escape_html(l.uom || "")}</td>
			<td class="text-right">${fmt(l.rate)}</td><td class="text-right">${fmt(l.amount)}</td>
			<td class="text-right">${fmt(l.cost_amount)}</td><td>${l.is_alternative ? __("Alternative") : ""}</td></tr>`
			)
			.join("");
		return `<table class="table table-sm table-bordered"><thead><tr><th>${__("Item")}</th><th>${__("Type")}</th>
		<th>${__("Phase")}</th><th class="text-right">${__("Qty")}</th><th class="text-right">${__("Rate")}</th>
		<th class="text-right">${__("Sell")}</th><th class="text-right">${__("Cost")}</th><th></th></tr></thead>
		<tbody>${rows}</tbody><tfoot><tr><th colspan="5">${__("Total (alternatives excluded)")} · ${data.labor_hours} h ${__("labor")}</th>
		<th class="text-right">${fmt(data.sell)}</th><th class="text-right">${fmt(data.cost)}</th><th>${data.margin_pct}%</th></tr></tfoot></table>${cascade_tasks_table(data.tasks)}`;
	};

window.cascade_tasks_table =
	window.cascade_tasks_table ||
	function (tasks) {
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
	};

// Shared with the Sales Order form.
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
