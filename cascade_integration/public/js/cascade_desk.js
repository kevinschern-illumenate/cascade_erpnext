// Cascade Integration: helpers shared by desk forms (loaded on every desk page).

window.cascade_job_financials = function (project) {
	frappe.call("cascade_integration.api.billing.job_financials", { project }).then((r) => {
		const f = r.message;
		const money = (v) => format_currency(v, f.currency);
		const esc = frappe.utils.escape_html;
		const row = (label, value, strong) =>
			`<tr><td>${label}</td><td class="text-right">${strong ? `<b>${value}</b>` : value}</td></tr>`;
		const table = (title, rows) =>
			`<h5 class="mt-3">${title}</h5><table class="table table-sm table-bordered"><tbody>${rows.join("")}</tbody></table>`;
		const margin = f.revised_contract ? ((1 - f.estimated_cost / f.revised_contract) * 100).toFixed(1) + "%" : "-";
		let html = `<div class="row"><div class="col-sm-6">`;
		html += table(__("Contract"), [
			row(__("Original contract"), money(f.original_contract)),
			row(__("Approved change orders"), money(f.approved_change_orders)),
			row(__("Revised contract"), money(f.revised_contract), true),
			row(__("Pending change orders (not approved)"), money(f.pending_change_orders)),
		]);
		html += table(__("Billing"), [
			row(__("Billed to date"), money(f.billed)),
			row(__("Received"), money(f.received)),
			row(__("Outstanding"), money(f.outstanding)),
			row(__("Retainage held"), money(f.retainage_held)),
			row(__("Left to bill"), money(f.left_to_bill), true),
		]);
		html += `</div><div class="col-sm-6">`;
		html += table(__("Cost"), [
			row(__("Estimated cost (from the order)"), money(f.estimated_cost)),
			row(__("Estimated margin"), margin),
			row(__("Cost to date"), money(f.cost_to_date), true),
			row(__("Labor (timesheets)"), money(f.labor_cost)),
			row(__("Purchases"), money(f.purchase_cost)),
			row(__("Equipment delivered and materials issued"), money(f.material_cost)),
		]);
		html += table(__("Progress"), [
			row(__("Percent complete (task hours)"), `${f.percent_complete}%`),
			row(__("Estimated hours"), f.est_hours),
			row(__("Logged hours"), f.logged_hours),
		]);
		html += `</div></div>`;
		const link = (dt, name, label) => `<a href="/app/${frappe.router.slug(dt)}/${encodeURIComponent(name)}">${esc(label || name)}</a>`;
		if (f.change_orders.length) {
			html += table(
				__("Change Orders"),
				f.change_orders.map((c) =>
					row(`${link("CI Change Order", c.name)} ${esc(c.title)} <span class="text-muted">(${__(c.status)}, ${__(c.reason)}${c.billable ? "" : ", " + __("not billable")})</span>`, money(c.price_change))
				)
			);
		}
		if (f.pay_applications.length) {
			html += table(
				__("Pay Applications"),
				f.pay_applications.map((a) =>
					row(`${link("CI Pay Application", a.name, __("Application {0}", [a.application_no]))} <span class="text-muted">${__("period to")} ${frappe.datetime.str_to_user(a.period_to)}${a.docstatus ? "" : ", " + __("draft")}</span>`, money(a.current_payment_due))
				)
			);
		}
		const d = new frappe.ui.Dialog({ title: __("Job Financials: {0}", [f.project_name]), size: "extra-large", fields: [{ fieldname: "html", fieldtype: "HTML" }] });
		d.fields_dict.html.$wrapper.html(html);
		d.show();
	});
};

window.cascade_new_change_order = function (sales_order) {
	frappe.new_doc("CI Change Order", { sales_order });
};

window.cascade_new_pay_application = function (sales_order) {
	frappe.db.get_value("CI Pay Application", { sales_order, docstatus: 0 }, "name").then((r) => {
		if (r.message && r.message.name) return frappe.set_route("Form", "CI Pay Application", r.message.name);
		frappe.new_doc("CI Pay Application", { sales_order });
	});
};
