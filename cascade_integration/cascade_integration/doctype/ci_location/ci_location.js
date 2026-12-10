frappe.ui.form.on("CI Location", {
	refresh(frm) {
		frm.set_query("parent_ci_location", () => ({ filters: { is_group: 1 } }));
		if (!frm.is_new() && frm.doc.is_group) {
			frm.add_custom_button(__("Add Rooms"), () => cascade_add_rooms(frm));
		}
	},
});

function cascade_add_rooms(frm) {
	const d = new frappe.ui.Dialog({
		title: __("Add rooms to {0}", [frm.doc.location_name]),
		fields: [
			{
				fieldname: "names",
				fieldtype: "Small Text",
				label: __("Room names, one per line"),
				reqd: 1,
			},
			{
				fieldname: "location_type",
				fieldtype: "Select",
				label: __("Type"),
				options: "Room\nArea\nFloor\nBuilding\nRack",
				default: "Room",
			},
		],
		primary_action_label: __("Add"),
		primary_action(values) {
			frappe
				.call("cascade_integration.api.locations.add_children", {
					parent: frm.doc.name,
					names: values.names,
					location_type: values.location_type,
				})
				.then((r) => {
					d.hide();
					frappe.show_alert({ message: __("{0} added", [r.message.length]), indicator: "green" });
					frm.reload_doc();
				});
		},
	});
	d.show();
}
