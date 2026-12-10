frappe.treeview_settings["CI Location"] = {
	breadcrumb: "Cascade Integration",
	title: __("Job Locations"),
	get_tree_root: false,
	root_label: "All Locations",
	get_tree_nodes: "cascade_integration.cascade_integration.doctype.ci_location.ci_location.get_children",
	filters: [
		{
			fieldname: "customer",
			fieldtype: "Link",
			options: "Customer",
			label: __("Customer"),
		},
	],
	fields: [
		{ fieldtype: "Data", fieldname: "location_name", label: __("Location Name"), reqd: true },
		{
			fieldtype: "Select",
			fieldname: "location_type",
			label: __("Type"),
			options: "Building\nFloor\nRoom\nArea\nRack",
			default: "Room",
		},
		{ fieldtype: "Check", fieldname: "is_group", label: __("Has rooms or areas inside") },
	],
	ignore_fields: ["parent_ci_location"],
	onrender(node) {
		if (node.data && node.data.location_type && !node.is_root) {
			$(node.parent).find(".tree-label").first().append(
				` <span class="text-muted small">${frappe.utils.escape_html(node.data.location_type)}</span>`
			);
		}
	},
};
