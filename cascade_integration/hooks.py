app_name = "cascade_integration"
app_title = "Cascade Integration"
app_publisher = "Cascade Integration"
app_description = (
	"Integrator workflows for Cascade on ERPNext: packages, job locations, quoting by room, system and phase"
)
app_email = "dev@cascade-integration.invalid"
app_license = "mit"

required_apps = ["erpnext"]

add_to_apps_screen = [
	{
		"name": "cascade_integration",
		"logo": "/assets/erpnext/images/erpnext-logo.svg",
		"title": "Cascade",
		"route": "/app/ci-package",
	},
	{
		"name": "cascade_field",
		"logo": "/assets/erpnext/images/erpnext-logo.svg",
		"title": "Cascade Field",
		"route": "/tech",
	},
]

# Desk scripts
app_include_js = "/assets/cascade_integration/js/cascade_desk.js"

doctype_js = {
	"Quotation": "public/js/quotation.js",
	"Sales Order": "public/js/sales_order.js",
	"Project": "public/js/project.js",
}

# Install and migrate
after_install = "cascade_integration.install.after_install"
after_migrate = "cascade_integration.install.after_migrate"

# Document events
doc_events = {
	"Quotation": {
		"validate": "cascade_integration.api.quotation.validate",
	},
	"Sales Order": {
		"before_insert": "cascade_integration.api.job.copy_tasks_from_quotation",
	},
}

# Jinja helpers for the proposal print format
override_doctype_dashboards = {
	"Project": "cascade_integration.api.billing.project_dashboard",
	"Sales Order": "cascade_integration.api.billing.sales_order_dashboard",
}

jinja = {
	"methods": [
		"cascade_integration.api.quotation.group_by_location",
	],
}

fixtures = []
