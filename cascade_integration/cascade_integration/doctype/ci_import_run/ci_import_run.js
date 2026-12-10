// Copyright (c) 2026, Cascade Integration and contributors
// For license information, please see license.txt

frappe.ui.form.on("CI Import Run", {
	refresh(frm) {
		if (!frm.is_new() && !["Queued", "Running"].includes(frm.doc.status)) {
			const label = frm.doc.dry_run ? __("Start Dry Run") : __("Start Import");
			frm.add_custom_button(label, () => {
				const go = () =>
					frappe
						.call("cascade_integration.ipoint.load.start", { run: frm.doc.name })
						.then(() => frm.reload_doc());
				if (frm.doc.dry_run) return go();
				frappe.confirm(
					__("This writes the chosen records into this site. Records from an earlier run are updated, not copied. Continue?"),
					go
				);
			}).addClass("btn-primary");
		}
		if (["Queued", "Running"].includes(frm.doc.status)) {
			frm.dashboard.set_headline(__("Running in the background. Reload to see progress."));
			setTimeout(() => frm.reload_doc(), 10000);
		}
	},
});
