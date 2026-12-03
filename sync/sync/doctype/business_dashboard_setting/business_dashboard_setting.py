# Copyright (c) 2026, RamjanAli Lal and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class BusinessDashboardSetting(Document):
	def validate(self):
		for field in ("reorder_days", "slow_moving_days", "dead_stock_days"):
			if (self.get(field) or 0) < 1:
				frappe.throw(_("{0} must be at least 1").format(self.meta.get_label(field)))
		if self.monthly_sales_target and self.monthly_sales_target < 0:
			frappe.throw(_("Monthly Sales Target cannot be negative"))
