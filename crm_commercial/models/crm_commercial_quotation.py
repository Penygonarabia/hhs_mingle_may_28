# -*- coding: utf-8 -*-
from datetime import datetime, timedelta
from lxml import etree
from odoo import fields, models, api, _
from odoo.osv import expression
from odoo.exceptions import ValidationError
import re
import logging
from odoo.exceptions import UserError, ValidationError

APPROVAL_SUMMARY = 'Quotation approval required'
QUOTATION_LOCKED_STATES = (
    "confirmed",
    "partially_delivered",
    "delivered",
    "closed",
    "cancelled",
    "expired",
)
QUOTATION_LOCKED_STATES_EXPR = (
    "('confirmed', 'partially_delivered', 'delivered', 'closed', 'cancelled', 'expired')"
)


class CrmCommercialQuotation(models.Model):
    _name = "crm.commercial.quotation"
    _description = "CRM Commercial Quotation"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char(
        string="Quotation No",
        required=True,
        readonly=True,
        default=lambda self: _("New"),
        copy=False,
        index=True,
    )
    revision_number = fields.Integer(string="Revision #", default=0, readonly=True)
    parent_quotation_id = fields.Many2one(
        "crm.commercial.quotation", string="Parent Quotation", readonly=True
    )
    # 20261222
    export = fields.Char(string="Export")
    export_date = fields.Date(string="Export Date")
    customer_order = fields.Char(string="Customer Order")

    # date oct 9 2026
    lead_id = fields.Many2one(
        "crm.commercial.lead",
        string="Source Lead",
        # readonly=True
    )
    lead_no = fields.Char(
        string="Lead No",
        related="lead_id.lead_no",
        # readonly=True,
        index=True,
    )
    is_warehouse_readonly = fields.Boolean(
        compute="_compute_is_warehouse_readonly"
    )

    is_description_readonly = fields.Boolean(
        compute="_compute_is_description_readonly"
    )

    is_terms_readonly = fields.Boolean(
        string="Terms Readonly",
        compute="_compute_is_terms_readonly",
    )

    @api.depends("state", "name")
    @api.depends_context("uid")
    def _compute_is_terms_readonly(self):
        allow_edit_terms = self.env.user.allow_edit_terms_features
        for rec in self:
            rec.is_terms_readonly = (
                    rec.state in QUOTATION_LOCKED_STATES
                    or not allow_edit_terms
            )

        # 20261121 Gokul Region

    @api.model
    def _get_user_region_city_domain(self):
        if self.env.su or self.env.context.get("ignore_region_filter"):
            return []
        user = self.env.user
        dom = []
        if user.crm_commercial_region_id:
            dom.append(("region_id", "=", user.crm_commercial_region_id.id))
        if user.crm_commercial_city_id:
            dom.append(("city_id", "=", user.crm_commercial_city_id.id))
        if self.env.context.get("only_my_approvals") and not self.env.su:
            waiting_recs = self.with_context(only_my_approvals=False).search([
                ("state", "=", "waiting"),
                "|",
                ("user_ids", "in", [user.id]),
                ("group_ids", "in", user.groups_id.ids),
            ])
            my_ids = waiting_recs.filtered("is_approval_reject_button").ids
            my_waiting_dom = [("id", "in", my_ids)]
            return expression.AND([dom, my_waiting_dom]) if dom else my_waiting_dom
        if user._is_in_crm_approvals(self._get_quotation_approvals()):
            return dom
        approval_dom = [
            "|",
            "&",
            ("state", "=", "waiting"),
            "|",
            ("user_ids", "in", [user.id]),
            ("group_ids", "in", user.groups_id.ids),
            "|",
            ("approved_user_ids", "in", [user.id]),
            ("rejected_user_id", "=", user.id),
        ]
        scope_dom = []
        if user.is_salesman:
            salesman_dom = [("partner_id.user_id", "=", user.id)]
            scope_dom = expression.OR([salesman_dom, approval_dom])
        else:
            is_manager = user.has_group("crm_commercial.group_crm_commercial_manager") or user.has_group("base.group_system")
            if not is_manager:
                user_dom = [
                    "|", "|",
                    ("assigned_id", "=", user.id),
                    ("assigned_id.reporting_manager_id", "=", user.id),
                    ("create_uid", "=", user.id),
                ]
                scope_dom = expression.OR([user_dom, approval_dom])
        if dom and scope_dom:
            return expression.AND([dom, scope_dom])
        return dom or scope_dom

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None):
        region_city_dom = self._get_user_region_city_domain()
        if region_city_dom:
            is_id_search = any(
                isinstance(term, (list, tuple)) and len(term) >= 3 and term[0] == "id" and term[1] in ("=", "in")
                for term in domain
            )
            if not is_id_search:
                domain = expression.AND([region_city_dom, list(domain)])
        return super()._search(domain, offset=offset, limit=limit, order=order)

    # 20261121 Gokul Region
    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        region_city_dom = self._get_user_region_city_domain()
        if region_city_dom:
            is_id_search = any(
                isinstance(term, (list, tuple)) and len(term) >= 3 and term[0] == "id" and term[1] in ("=", "in")
                for term in domain
            )
            if not is_id_search:
                domain = expression.AND([region_city_dom, list(domain)])
        return super()._read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.depends("state", "name")
    @api.depends_context("uid")
    def _compute_is_warehouse_readonly(self):
        allow_edit = self.env.user.allow_edit_quotation
        for record in self:
            if record.state in QUOTATION_LOCKED_STATES:
                record.is_warehouse_readonly = True
            elif record.state == "draft" or record.name == "New":
                record.is_warehouse_readonly = False
            else:
                record.is_warehouse_readonly = not allow_edit

    @api.depends("state", "name")
    @api.depends_context("uid")
    def _compute_is_description_readonly(self):
        allow_edit_desc = self.env.user.allow_edit_quotation_desc
        for record in self:
            record.is_description_readonly = (
                    record.state in QUOTATION_LOCKED_STATES
                    or not allow_edit_desc
            )

    # @api.depends("state", "name")
    # @api.depends_context("uid")
    # def _compute_is_description_readonly(self):
    #     allow_edit = self.env.user.allow_edit_quotation
    #     allow_edit_desc = self.env.user.allow_edit_quotation_desc
    #
    #     for record in self:
    #         record.is_description_readonly = (
    #                 (record.state in ("approved", "confirmed") or record.name != "New")
    #                 and not (allow_edit or allow_edit_desc)
    #         )

    warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Warehouse",
        required=True,
        index=True,
        default=lambda self: self._default_warehouse_id(),
    )

    work_center_id = fields.Many2one(
        "work.center.location",
        string="Work Center",
        compute="_compute_work_center_id",
        store=True,
        readonly=False,
    )

    def _get_city_work_center(self, city):
        if not city:
            return False
        if hasattr(city, "def_work_center_id") and city.def_work_center_id:
            return city.def_work_center_id
        if city.name:
            wc = self.env["work.center.location"].search([
                "|", ("name", "ilike", city.name.strip()), ("code", "ilike", city.name.strip())
            ], limit=1)
            if wc:
                return wc
        return False

    def _get_work_center(self, vals=None):
        vals = vals or {}
        if vals.get("work_center_id"):
            return self.env["work.center.location"].browse(vals["work_center_id"])
        city_id = vals.get("city_id") or (self and hasattr(self, "city_id") and self.city_id.id)
        if city_id:
            city_wc = self._get_city_work_center(self.env["res.city"].browse(city_id))
            if city_wc:
                return city_wc
        if self and hasattr(self, "work_center_id") and self.work_center_id:
            return self.work_center_id
        lead_id = vals.get("lead_id") or (self and hasattr(self, "lead_id") and self.lead_id.id)
        if lead_id:
            lead = self.env["crm.commercial.lead"].browse(lead_id)
            if hasattr(lead, "work_center_id") and lead.work_center_id:
                return lead.work_center_id
        wh_id = vals.get("warehouse_id") or (self and hasattr(self, "warehouse_id") and self.warehouse_id.id)
        if wh_id:
            warehouse = self.env["stock.warehouse"].browse(wh_id)
            if hasattr(warehouse, "work_center_id") and warehouse.work_center_id:
                return warehouse.work_center_id
            elif hasattr(warehouse, "work_center_ids") and warehouse.work_center_ids:
                return warehouse.work_center_ids[0]
        if hasattr(self.env.user, "default_work_center_id") and self.env.user.default_work_center_id:
            return self.env.user.default_work_center_id[0]
        return False

    @api.depends("city_id", "city_id.def_work_center_id", "lead_id", "lead_id.work_center_id", "warehouse_id",
                 "partner_id")
    def _compute_work_center_id(self):
        for rec in self:
            city_wc = rec._get_city_work_center(rec.city_id)
            if city_wc:
                rec.work_center_id = city_wc
            elif not rec.work_center_id:
                rec.work_center_id = rec._get_work_center()

    @api.model
    def _default_warehouse_id(self):
        user = self.env.user
        if user.crm_commercial_default_warehouse_id:
            return user.crm_commercial_default_warehouse_id.id
        if user.available_warehouse_ids:
            return user.available_warehouse_ids[0].id
        default_wh = self.env['stock.warehouse'].search([
            ('company_id', '=', self.env.company.id)
        ], limit=1)
        return default_wh.id or False

    @api.model
    def _default_assigned_id(self):
        user = self.env.user
        if user.is_salesman:
            return user.id
        return False

    @api.model
    def get_view(self, view_id=None, view_type="form", **options):
        res = super().get_view(view_id=view_id, view_type=view_type, **options)
        if view_type == "form" and res.get("arch"):
            doc = etree.fromstring(res["arch"])
            user_region_id = self.env.user.crm_commercial_region_id.id
            region_expr = f"region_id or {user_region_id}" if user_region_id else "region_id"
            city_domain = f"[('country_id', '=?', country_id), ('region_id', '=?', {region_expr})]"
            district_domain = f"[('city_id', '=?', city_id), ('city_id.region_id', '=?', {region_expr})]"
            for node in doc.xpath("//field[@name='city_id']"):
                node.set("domain", city_domain)
            for node in doc.xpath("//field[@name='district']"):
                node.set("domain", district_domain)
            for node in doc.xpath("//field[@name='region_id']"):
                node.set("force_save", "1")
                if user_region_id:
                    node.set("domain", f"[('id', '=', {user_region_id})]")
                    node.set("readonly", "1")
                else:
                    node.set("domain", "[]")
            attachment_readonly = (
                "state in ('partially_delivered', "
                "'delivered', 'closed', 'cancelled', 'expired')"
            )
            for node in doc.xpath("//page[@name='attachments_tab']//field"):
                if node.get("name") in (
                        "attachment_cr",
                        "attachment_vat",
                        "attachment_national_address",
                        "attachment_company_rep",
                        "additional_documents_description",
                        "additional_document_attachment_ids",
                ):
                    node.set("readonly", attachment_readonly)
            for node in doc.xpath("//field[@name='project_name']"):
                node.set("readonly", "is_warehouse_readonly")
            for node in doc.xpath("//page[@name='general_tab']/div[contains(@class, 'mb-2')]"):
                node.set("invisible", "is_warehouse_readonly")
            for node in doc.xpath("//field[@name='line_ids']"):
                node.set("readonly", f"state in {QUOTATION_LOCKED_STATES_EXPR}")
                if not node.get("context"):
                    node.set("context", "{'default_capacity': capacity}")
                parent = node.getparent()
                if parent is not None and not doc.xpath("//sheet/group//field[@name='capacity']"):
                    parent.insert(
                        list(parent).index(node),
                        etree.Element("field", name="capacity", widget="many2many_tags", invisible="1"),
                    )
            for node in doc.xpath("//field[@name='line_ids']/tree"):
                if node.get("delete") == "state == 'draft'":
                    node.attrib.pop("delete")
            for node in doc.xpath("//field[@name='line_ids']/tree/control/create"):
                node.set("invisible", "parent.is_warehouse_readonly")
                node.attrib.pop("readonly", None)
            for node in doc.xpath("//field[@name='line_ids']/tree/field"):
                fname = node.get("name")
                if fname == "product_group_id":
                    node.set("readonly", "is_warehouse_readonly")
                if fname == "capacity":
                    node.set("widget", "many2many_tags")
                    node.set("options", "{'no_create': True, 'no_edit': True, 'no_open': True}")
                if fname in ("name", "sale_price", "discount_percent"):
                    node.set("force_save", "1")
            costing_ro_fields = {
                "supplier_support_recording",
                "dsi_type",
                "salesman_commission_percent",
                "additional_discount_percent",
                "promotion_percent",
            }
            for node in doc.xpath("//page[@name='costing_tab']"):
                node.set("invisible", "not allow_cost_rights")
            for node in doc.xpath("//page[@name='costing_tab']//field"):
                fname = node.get("name")
                if fname in costing_ro_fields:
                    node.set("readonly", "is_warehouse_readonly")
                elif fname == "dsi_percent":
                    node.set("readonly", "is_warehouse_readonly or dsi_type in ('zero', 'original')")
            for tab_field in ("payment_terms_tab", "warranty_terms_tab", "salient_features_tab"):
                for node in doc.xpath(f"//field[@name='{tab_field}']"):
                    node.set("readonly", "is_terms_readonly")
                    node.set("force_save", "1")
            for tab_field in ("settings_tab", "reason_for_loss_project_tab"):
                for node in doc.xpath(f"//field[@name='{tab_field}']"):
                    node.set("readonly", "is_warehouse_readonly")
            for node in doc.xpath("//field[@name='quotation_type_code']"):
                parent = node.getparent()
                if parent is not None:
                    idx = list(parent).index(node) + 1
                    for fname in ("show_lead_id", "show_partner_id", "is_direct_quotation_type"):
                        if not doc.xpath(f"//field[@name='{fname}']"):
                            parent.insert(idx, etree.Element("field", name=fname, invisible="1"))
                            idx += 1
            for node in doc.xpath("//field[@name='lead_id']"):
                node.set("invisible", "not show_lead_id")
            for node in doc.xpath("//field[@name='partner_id']"):
                node.set("invisible", "not show_partner_id")
                node.set("force_save", "1")
            for req_field in ("project_status_id", "project_detail_status_id", "consultant_id"):
                for node in doc.xpath(f"//field[@name='{req_field}']"):
                    node.set("required", "1")
            res["arch"] = etree.tostring(doc, encoding="unicode")
        return res

    @api.model
    def default_get(self, fields_list):
        res = super(CrmCommercialQuotation, self).default_get(fields_list)
        if "warehouse_id" in fields_list and not res.get("warehouse_id"):
            default_wh = self._default_warehouse_id()
            if default_wh:
                res["warehouse_id"] = default_wh
        if "assigned_id" in fields_list and not res.get("assigned_id"):
            default_salesman = self._default_assigned_id()
            if default_salesman:
                res["assigned_id"] = default_salesman
        if "category_id" in fields_list and not res.get("category_id"):
            default_categ = self._default_category_id()
            if default_categ:
                res["category_id"] = default_categ
        if "country_id" in fields_list and not res.get("country_id"):
            default_country = self._default_country_id()
            if default_country:
                res["country_id"] = default_country.id
        if "region_id" in fields_list and not res.get("region_id"):
            if self.env.user.crm_commercial_region_id:
                res["region_id"] = self.env.user.crm_commercial_region_id.id
        if "allow_cost_rights" in fields_list:
            res["allow_cost_rights"] = bool(self.env.user.allow_cost_rights)
        company_id = res.get("company_id")
        company = self.env["res.company"].browse(company_id) if company_id else self.env.company
        if not company.dynamic_approval and res.get("warehouse_id"):
            wh = self.env["stock.warehouse"].browse(res["warehouse_id"])
            if wh.company_id and wh.company_id.dynamic_approval:
                company = wh.company_id
        if not company.dynamic_approval and self.env.company.dynamic_approval:
            company = self.env.company
        if company.dynamic_approval:
            approvals = self._get_quotation_approvals()
            if approvals:
                if "suggested_ids" in fields_list and not res.get("suggested_ids"):
                    res["suggested_ids"] = [(6, 0, approvals.ids)]
                if "quotation_approval_ids" in fields_list and not res.get("quotation_approval_ids"):
                    res["quotation_approval_ids"] = [(6, 0, approvals.ids)]
                if "quotation_approval_id" in fields_list and not res.get("quotation_approval_id"):
                    res["quotation_approval_id"] = approvals[0].id
        return res

    # capacity = fields.Char(string="Capacity")
    capacity = fields.Many2many(
        "crm.commercial.capacity",
        "crm_commercial_quotation_capacity_rel",
        "quotation_id",
        "capacity_id",
        string="Capacity",
    )
    allow_cost_rights = fields.Boolean(
        string="Allow Cost Rights",
        compute="_compute_allow_cost_rights",
    )

    @api.depends("state")
    @api.depends_context("uid")
    def _compute_allow_cost_rights(self):
        allowed = self.env.user.allow_cost_rights
        for rec in self:
            rec.allow_cost_rights = allowed

    category_id = fields.Many2one(
        "product.category",
        string="Category",
        default=lambda self: self._default_category_id(),
    )

    @api.model
    def _is_show_product_category(self):
        val = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param(
                "crm_commercial.show_crm_commerical_product_category",
                default="no",
            )
        )
        return str(val or "").strip().lower() in ("yes", "true", "1")

    @api.model
    def _default_category_id(self):
        ICP = self.env["ir.config_parameter"].sudo()
        if self._is_show_product_category():
            category_id = ICP.get_param(
                "crm_commercial.crm_product_category_id",
                default=False,
            )
            if category_id:
                try:
                    cat = self.env["product.category"].browse(int(category_id)).exists()
                    if cat:
                        return cat.id
                except (ValueError, TypeError):
                    pass
        mda_category = self.env["product.category"].search(
            [("code", "=", "MDA")],
            limit=1,
        )
        if mda_category:
            return mda_category.id
        category_id = ICP.get_param(
            "crm_commercial.crm_product_category_id",
            default=False,
        )
        try:
            return int(category_id) if category_id else False
        except (ValueError, TypeError):
            return False

    @api.depends("category_id")
    @api.depends_context("uid")
    def _compute_crm_product_category_ids(self):
        ICP = self.env["ir.config_parameter"].sudo()
        show_product_category = self._is_show_product_category()
        configured_category_id = ICP.get_param(
            "crm_commercial.crm_product_category_id",
            default="",
        )
        configured_category = self.env["product.category"]
        if configured_category_id:
            try:
                configured_id = int(configured_category_id)
            except (ValueError, TypeError):
                configured_id = False
            if configured_id:
                configured_category = (
                    self.env["product.category"].browse(configured_id).exists()
                )

        if show_product_category:
            root_categories = self.env["product.category"].search(
                [("parent_id", "=", False)]
            )
            product_categories = configured_category | root_categories
        else:
            product_categories = self.env["product.category"].search(
                [("code", "=", "MDA")],
                limit=1,
            )
            if not product_categories:
                product_categories = configured_category

        for rec in self:
            rec.crm_product_category_ids = [(6, 0, product_categories.ids)]

    @api.depends("category_id", "crm_product_category_ids")
    @api.depends_context("uid")
    def _compute_allowed_product_category_ids(self):
        Category = self.env["product.category"].sudo()
        show_product_category = self._is_show_product_category()
        for rec in self:
            if show_product_category:
                roots = rec.category_id
            else:
                roots = Category.search([("code", "=", "MDA")], limit=1)
                if not roots:
                    roots = rec.crm_product_category_ids or rec.category_id

            descendants = Category
            frontier = roots
            while frontier:
                children = Category.search([("parent_id", "in", frontier.ids)]) - descendants - roots
                descendants |= children
                frontier = children

            allowed = descendants.filtered(
                lambda c: c.use_for_crm_commercial and not c.exclude_category
            )
            rec.allowed_product_category_ids = [(6, 0, allowed.ids)]

    # date oct 7 2026
    warehouse_ids = fields.Many2many(
        "stock.warehouse",
        compute="_compute_warehouse_id",
        string="Warehouses",
        default=lambda self: self.env.user.available_warehouse_ids,
    )

    # show_crm_commerical_product_category = fields.Boolean(
    #     compute="_compute_show_product_category",
    # )

    @api.depends_context("uid")
    def _compute_warehouse_id(self):
        user = self.env.user
        user_warehouses = user.available_warehouse_ids
        if not user_warehouses:
            user_warehouses = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)])
            if not user_warehouses:
                user_warehouses = self.env['stock.warehouse'].search([])
        for record in self:
            record.warehouse_ids = user_warehouses

    # def _compute_warehouse_id(self):
    #     self.warehouse_ids = False
    #     user_warehouses = self.env.user.available_warehouse_ids
    #     self.warehouse_ids = [(6, 0, user_warehouses.ids)]

    # -------------------------------------------------------------------------
    # Partner auto-create helper
    # -------------------------------------------------------------------------
    def _get_or_create_partner(self, vals=None):
        """
        Search for an existing res.partner by phone / email from the
        quotation form data.  If found, return that partner.  If no
        match exists and the quotation has a customer name (to_name),
        create a new res.partner and return it.
        Returns a res.partner recordset (possibly empty).
        """
        vals = vals or {}
        phone = (vals.get("phone") or getattr(self, "phone", "") or "").strip()
        email = (vals.get("email") or getattr(self, "email", "") or "").strip()
        to_name = (vals.get("to_name") or getattr(self, "to_name", "") or "").strip()

        if not phone and not email:
            return self.env["res.partner"]

        # Build search domain: match on phone OR mobile OR email
        if phone:
            domain = [("mobile", "=", phone)]
        else:
            domain = [("email", "=", email)]

        partner = self.env["res.partner"].search(domain, limit=1)
        if partner:
            return partner

        # No existing partner found – create one if we have a name
        if not to_name:
            return self.env["res.partner"]

        city_id = vals.get("city_id") or (
            self.city_id.id if getattr(self, "city_id", False) else False
        )
        state_id = vals.get("state_id") or (
            self.state_id.id if getattr(self, "state_id", False) else False
        )
        country_id = vals.get("country_id") or (
            self.country_id.id if getattr(self, "country_id", False) else False
        )
        district_id = vals.get("district") or (
            self.district.id if getattr(self, "district", False) else False
        )
        region_id = vals.get("region_id") or (
            self.region_id.id if getattr(self, "region_id", False) else False
        )

        partner_vals = {
            "name": to_name,
            "email": email or False,
            "mobile": phone or False,
            "street": vals.get("street") or getattr(self, "street", False) or False,
            "street2": vals.get("street2") or getattr(self, "street2", False) or False,
            "zip": vals.get("zip") or getattr(self, "zip", False) or False,
            "state_id": state_id or False,
            "country_id": country_id or False,
            "partner_type_hhs": "customer",
            "sub_partner_type": "project",
        }
        # Conditionally set custom address fields if they exist on res.partner
        if city_id:
            partner_vals["customer_city_id"] = city_id
        if district_id:
            partner_vals["district_id"] = district_id
        if region_id:
            partner_vals["region_id"] = region_id

        new_partner = self.env["res.partner"].create(partner_vals)
        return new_partner

    @api.onchange("phone", "email")
    def _onchange_phone_email(self):
        if self.lead_id or (
            self.partner_id
            and (
                (self.phone and self.phone.strip() in ((self.partner_id.phone or "").strip(), (self.partner_id.mobile or "").strip()))
                or (self.email and self.email.strip() == (self.partner_id.email or "").strip())
            )
        ):
            return
        if not self.phone and not self.email:
            return

        domain = []

        if self.phone:
            phone = self.phone.strip()
            domain = ["|", ("phone", "=", phone), ("mobile", "=", phone)]
        elif self.email:
            email = self.email.strip()
            domain = [("email", "=", email)]

        partner = self.env["res.partner"].search(domain, limit=1)

        if partner:
            self.partner_id = partner
            self.to_name = partner.name
            self.company_name = partner.company_name or (partner.name if partner.is_company else False)

            # Contact details
            self.email = partner.email or ""
            self.phone = partner.phone or False
            self.phone_number = partner.mobile or False

            # Address
            self.street = partner.street or ""
            self.street2 = partner.street2 or ""
            self.zip = partner.zip or ""

            # Location
            self.city_id = partner.customer_city_id or False
            self.city = (
                partner.customer_city_id.name if partner.customer_city_id else ""
            )
            self.district = partner.district_id or False
            user_region = self.env.user.crm_commercial_region_id
            self.region_id = (
                user_region
                or partner.region_id
                or self.region_id
                or False
            )
            self.state_id = partner.state_id or False
            self.country_id = partner.country_id or self.country_id or self._default_country_id()
            return {
                "warning": {
                    "title": _("Existing Customer Found"),
                    "message": _(
                        "Matching customer record found: %s "
                        "(Phone: %s, Email: %s). "
                        "Record linked to existing customer."
                    )
                               % (
                                   partner.name,
                                   partner.phone or partner.mobile or "",
                                   partner.email or "",
                               ),
                }
            }
        else:
            # New phone/email → partner will be created on save
            return {
                "warning": {
                    "title": _("New Customer"),
                    "message": _(
                        "No existing customer found for the given Phone/Email. "
                        "A new customer record will be created automatically "
                        "when you save."
                    ),
                }
            }

    quotation_type_id = fields.Many2one(
        "crm.commercial.quotation.type", string="Quotation Type", index=True, required=True,
    )
    commercial_registration_number=fields.Char(string="CR Number")

    # date oct 9 2026
    quotation_type_code = fields.Char(
        related="quotation_type_id.code",
        string="Quotation Type Code",
    )
    is_direct_quotation_type = fields.Boolean(
        compute="_compute_quotation_type_visibility",
    )
    show_lead_id = fields.Boolean(
        compute="_compute_quotation_type_visibility",
    )
    show_partner_id = fields.Boolean(
        compute="_compute_quotation_type_visibility",
    )

    @api.depends("quotation_type_id", "quotation_type_id.name", "quotation_type_id.code", "lead_id")
    def _compute_quotation_type_visibility(self):
        for rec in self:
            qtype = rec.quotation_type_id
            if not qtype:
                rec.show_lead_id = False
                rec.show_partner_id = False
                rec.is_direct_quotation_type = False
                continue
            name_l = (qtype.name or "").strip().lower()
            code_l = (qtype.code or "").strip().lower()
            is_direct = "direct" in name_l or "direct" in code_l or code_l == "02"
            is_lead = "lead" in name_l or "lead" in code_l or code_l == "01"
            if is_direct and not is_lead:
                rec.show_lead_id = False
                rec.show_partner_id = True
                rec.is_direct_quotation_type = True
            elif is_lead and not is_direct:
                rec.show_lead_id = True
                rec.show_partner_id = False
                rec.is_direct_quotation_type = False
            else:
                rec.show_lead_id = True
                rec.show_partner_id = True
                rec.is_direct_quotation_type = False

    @api.onchange("lead_id")
    def _onchange_lead_id(self):
        if self.lead_id:
            lead = self.lead_id
            partner = lead.partner_id or lead.existing_partner_id
            self.lead_no = lead.lead_no
            self.partner_id = partner
            self.company_name = (
                lead.company_name
                or (partner.company_name if partner and partner.company_name else False)
                or (partner.name if partner and partner.is_company else False)
            )
            self.to_name = (
                (lead.custom_partner or "").strip()
                or (partner.name if partner else False)
                or lead.company_name
                or False
            )
            self.commercial_registration_number = lead.commercial_registration_number
            self.email = lead.email or (partner.email if partner else False)
            self.phone = (
                lead.phone
                or (partner.mobile if partner else False)
                or (partner.phone if partner else False)
            )
            self.phone_number = (
                lead.phone_number
                or (partner.phone if partner else False)
                or (partner.mobile if partner else False)
            )
            self.street = lead.street
            self.street2 = lead.street2
            self.city_id = lead.city_id
            self.city = lead.city
            self.state_id = lead.state_id
            self.district = lead.district
            self.region_id = (
                self.env.user.crm_commercial_region_id
                or lead.region_id
                or False
            )
            self.country_id = lead.country_id or self._default_country_id()
            self.zip = lead.zip
            if lead.warehouse_id:
                self.warehouse_id = lead.warehouse_id
            city_wc = self._get_city_work_center(self.city_id)
            if city_wc:
                self.work_center_id = city_wc
            elif hasattr(lead, "work_center_id") and lead.work_center_id:
                self.work_center_id = lead.work_center_id
            self.assigned_id = lead.assigned_id
            self.project_category_id = lead.project_category_id
            self.project_name = lead.name
            self.tag_ids = lead.tag_ids
            self.expected_confirmation_date = lead.expected_confirmation_date
            self.capacity = [(6, 0, lead.capacity.ids)] if lead.capacity else [(5, 0, 0)]
            if lead.product_group_id:
                self.category_id = lead.product_group_id
            if lead.product_category_ids:
                self.product_category_ids = [(6, 0, lead.product_category_ids.ids)]

        else:
            self.lead_no = False
            self.partner_id = False
            self.company_name = False
            self.to_name = False
            self.commercial_registration_number = False
            self.email = False
            self.phone = False
            self.phone_number = False
            self.street = False
            self.street2 = False
            self.city_id = False
            self.city = False
            self.state_id = False
            self.district = False
            self.region_id = self.env.user.crm_commercial_region_id or False
            self.country_id = self._default_country_id()
            self.zip = False
            if not self.warehouse_id:
                self.warehouse_id = self._default_warehouse_id()
            self.assigned_id = self._default_assigned_id()
            self.project_category_id = False
            self.project_name = False
            self.expected_confirmation_date = False
            self.capacity = [(5, 0, 0)]
            self.tag_ids = [(5, 0, 0)]


    @api.onchange("partner_id")
    def _onchange_partner_id(self):
        if self.partner_id:
            partner = self.partner_id

            if (not self.lead_id or not self.to_name) and self.to_name != partner.name:
                self.to_name = partner.name
            new_company_name = partner.company_name or (partner.name if partner.is_company else False)
            if (not self.lead_id or not self.company_name) and self.company_name != new_company_name:
                self.company_name = new_company_name
            if (not self.lead_id or not self.email) and self.email != (partner.email or False):
                self.email = partner.email or False
            new_phone = partner.phone or False
            if (not self.lead_id or not self.phone) and self.phone != new_phone:
                self.phone = new_phone
            new_phone_number = partner.mobile or False
            if (not self.lead_id or not self.phone_number) and self.phone_number != new_phone_number:
                self.phone_number = new_phone_number
            if self.street != (partner.street or False):
                self.street = partner.street or False
            if self.street2 != (partner.street2 or False):
                self.street2 = partner.street2 or False
            if self.city != (partner.city or False):
                self.city = partner.city or False
            if self.state_id != (partner.state_id or False):
                self.state_id = partner.state_id or False
            if self.zip != (partner.zip or False):
                self.zip = partner.zip or False
            target_country = partner.country_id or self.country_id or self._default_country_id()
            if self.country_id != target_country:
                self.country_id = target_country

        else:
            if self.to_name:
                self.to_name = False
            if self.company_name:
                self.company_name = False
            if self.email:
                self.email = False
            if self.phone:
                self.phone = False
            if self.phone_number:
                self.phone_number = False
            if self.street:
                self.street = False
            if self.street2:
                self.street2 = False
            if self.city:
                self.city = False
            if self.state_id:
                self.state_id = False
            if self.zip:
                self.zip = False
            default_country = self._default_country_id()
            if self.country_id != default_country:
                self.country_id = default_country

    # @api.onchange("quotation_type_id")
    # def _onchange_quotation_type_id(self):
    #     self.lead_id = False
    #     self.lead_no = False
    #     self.partner_id = False
    #     # self.existing_partner_id = False
    #
    #     self.to_name = False
    #     self.email = False
    #     self.phone = False
    #
    #     self.street = False
    #     self.street2 = False
    #     self.city_id = False
    #     self.city = False
    #     self.state_id = False
    #     self.district = False
    #     self.region_id = False
    #     self.country_id = False
    #     self.zip = False
    #
    #     self.warehouse_id = False
    #     self.assigned_id = False
    #     self.project_category_id = False
    #     self.project_name = False
    #     self.tag_ids = [(5, 0, 0)]

    @api.onchange("quotation_type_id")
    def _onchange_quotation_type_id(self):
        self.lead_id = False
        self.lead_no = False
        self.partner_id = False

        self.company_name = False
        self.to_name = False
        self.commercial_registration_number = False
        self.email = False
        self.phone = False
        self.phone_number = False

        self.street = False
        self.street2 = False
        self.city_id = False
        self.city = False
        self.state_id = False
        self.district = False
        self.region_id = self.env.user.crm_commercial_region_id or False
        self.country_id = self._default_country_id()

        # Do NOT clear warehouse_id; keep what the user selected or fallback to default.
        if not self.warehouse_id:
            self.warehouse_id = self._default_warehouse_id()
        # Reset assigned salesman to default instead of empty:
        self.assigned_id = self._default_assigned_id()
        self.project_category_id = False
        self.project_name = False
        self.category_id = self._default_category_id()
        self.product_category_ids = [(5, 0, 0)]
        self.expected_confirmation_date = False
        self.capacity = [(5, 0, 0)]
        self.tag_ids = [(5, 0, 0)]

    @api.onchange("category_id")
    def _onchange_category_id(self):
        if not self.category_id:
            if self.show_product_category:
                self.product_category_ids = [(5, 0, 0)]
        elif self.product_category_ids:
            valid_cats = self.env["product.category"].search([
                ("id", "in", self.product_category_ids.ids),
                ("id", "child_of", self.category_id.id),
                ("id", "!=", self.category_id.id),
            ])
            if set(valid_cats.ids) != set(self.product_category_ids.ids):
                self.product_category_ids = [(6, 0, valid_cats.ids)]

    @api.model
    def _default_restrict_customer_salesman_id(self):
        if self.env["res.config.settings"]._is_customer_restricted_by_salesman():
            return self._default_assigned_id()
        return False

    @api.depends("assigned_id")
    @api.depends_context("uid")
    def _compute_restrict_customer_salesman_id(self):
        restricted = self.env["res.config.settings"]._is_customer_restricted_by_salesman()
        for rec in self:
            if not restricted:
                rec.restrict_customer_salesman_id = False
            elif rec.assigned_id:
                rec.restrict_customer_salesman_id = rec.assigned_id.id
            elif self.env.user.is_salesman:
                rec.restrict_customer_salesman_id = self.env.user.id
            else:
                rec.restrict_customer_salesman_id = False

    @api.model
    def _get_partner_domain(self):
        domain = [
            ("partner_type_hhs", "in", ["customer"]),
            ("sub_partner_type", "in", ["crm_lead", "project"]),
        ]
        if (
                self.env["res.config.settings"]._is_customer_restricted_by_salesman()
                and self.env.user.is_salesman
        ):
            domain.append(("user_id", "=", self.env.user.id))
        return domain

    restrict_customer_salesman_id = fields.Many2one(
        "res.users",
        string="Restrict Customer Salesman",
        compute="_compute_restrict_customer_salesman_id",
        default=_default_restrict_customer_salesman_id,
    )

    partner_id = fields.Many2one(
        "res.partner", string="Customer No", index=True, domain=_get_partner_domain
    )
    to_name = fields.Char(string="Attention To", required=True)
    email = fields.Char(string="Email", required=True)
    phone = fields.Char(string="Mobile number")
    company_name = fields.Char(string="Company Name")
    phone_number = fields.Char(string="Phone Number",required=True)

    def _default_country_id(self):
        return (
                self.env.ref("base.sa", raise_if_not_found=False)
                or self.env["res.country"].search([("code", "=", "SA")], limit=1)
                or self.env.company.country_id
        )

    # Address Fields
    street = fields.Char(
        string="Street 1",
        required=True,
    )
    street2 = fields.Char(string="Street 2")
    city_id = fields.Many2one(
        "res.city",
        string="City",
        domain="[('country_id', '=?', country_id), ('region_id', '=?', region_id)]",
        required=True,
    )
    city = fields.Char(string="City Name")
    state_id = fields.Many2one(
        "res.country.state",
        string="State",
        domain="[('country_id', '=', country_id)]",
        required=True,
    )
    district = fields.Many2one(
        "res.state.district",
        string="District",
        domain="[('city_id', '=?', city_id), ('city_id.region_id', '=?', region_id)]",
        required=True,
    )
    # region_id = fields.Many2one("res.region", string="Region", required=True)
    country_id = fields.Many2one(
        "res.country", string="Country", default=_default_country_id, required=True
    )
    region_id = fields.Many2one(
        "res.region",
        string="Region",
        required=True,
        default=lambda self: self.env.user.crm_commercial_region_id.id or False,
    )
    zip = fields.Char(string="Zip Code")

    def action_print_quotations_xlsx(self):
        """Return the list Excel report action (list columns + costing & margin) for these quotations."""
        return self.env.ref('crm_commercial.action_report_quotation_list_xlsx').report_action(self)

    @api.onchange("region_id")
    def _onchange_region_id(self):
        if (
                self.region_id
                and self.city_id
                and self.city_id.region_id
                and self.city_id.region_id != self.region_id
        ):
            self.city_id = False
            self.city = False
            self.district = False
            self.state_id = False
        elif (
                self.region_id
                and self.district
                and self.district.city_id
                and self.district.city_id.region_id
                and self.district.city_id.region_id != self.region_id
        ):
            self.district = False

    @api.onchange("city_id")
    def _onchange_city_id(self):
        if self.city_id:
            self.city = self.city_id.name
            if self.city_id.state_id:
                self.state_id = self.city_id.state_id
            user_region = self.env.user.crm_commercial_region_id
            if user_region:
                self.region_id = user_region
            elif self.city_id.region_id:
                self.region_id = self.city_id.region_id
            if self.district and self.district.city_id != self.city_id:
                self.district = False
            city_wc = self._get_city_work_center(self.city_id)
            if city_wc:
                self.work_center_id = city_wc

    @api.onchange("district")
    def _onchange_district_id(self):
        if self.district and self.district.city_id and not self.city_id:
            self.city_id = self.district.city_id
            self.city = self.district.city_id.name
            if self.district.city_id.state_id:
                self.state_id = self.district.city_id.state_id
            user_region = self.env.user.crm_commercial_region_id
            if user_region:
                self.region_id = user_region
            elif self.district.city_id.region_id:
                self.region_id = self.district.city_id.region_id
            city_wc = self._get_city_work_center(self.district.city_id)
            if city_wc:
                self.work_center_id = city_wc

    @api.onchange("country_id")
    def _onchange_country_id_reset_city(self):
        if (
                self.country_id
                and self.city_id
                and self.city_id.country_id != self.country_id
        ):
            self.city_id = False
            self.city = False
            self.state_id = False

    state = fields.Selection(
        [
            ("draft", "Draft"),
            ('waiting', 'Waiting For Approval'),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
            ("confirmed", "Confirmed"),
            ("partially_delivered", "Partially Delivered"),
            ("delivered", "Delivered"),
            ("expired", "Expired"),
            ("closed", "Closed"),
            ("cancelled", "Cancelled"),
        ],
        string="Status",
        default="draft",
        tracking=True,
        index=True,
    )
    # Approval Flow 20261102 GOkul
    company_id = fields.Many2one(
        "res.company",
        string="Company",
        default=lambda self: self.env.company,
        index=True,
    )
    is_approval = fields.Boolean(compute="_compute_is_approval")
    suggested_ids = fields.Many2many(
        "approval.approval",
        string="Suggested Approval",
        compute="_compute_suggested_ids",
    )
    quotation_approval_id = fields.Many2one(
        'approval.approval', string='Approval Level', copy=False,
        compute='_compute_quotation_approval_id', store=True, readonly=False)
    quotation_approval_ids = fields.Many2many(
        'approval.approval',
        'crm_quotation_approval_rel',
        'quotation_id',
        'approval_id',
        string='Approval Levels',
        copy=False,
    )
    approval_required = fields.Boolean(compute='_compute_approval_required')

    user_ids = fields.Many2many('res.users', 'crm_quot_waiting_user_rel', 'quotation_id', 'user_id',
                                string='Waiting Users', copy=False)
    group_ids = fields.Many2many('res.groups', 'crm_quot_waiting_group_rel', 'quotation_id', 'group_id',
                                 string='Waiting Groups', copy=False)
    approved_user_ids = fields.Many2many('res.users', 'crm_quot_approved_user_rel', 'quotation_id',
                                         'user_id', string='Approved Users', copy=False)
    next_approval_level = fields.Char(copy=False)
    current_waiting_approval_line_id = fields.Many2one('crm.commercial.quotation.approved', copy=False)
    approved_line_ids = fields.One2many('crm.commercial.quotation.approved', 'quotation_id',
                                        string='Approval Details', copy=False)
    is_approval_reject_button = fields.Boolean(compute='_compute_is_approval_reject_button')
    current_approval_state = fields.Boolean('Current approval state', copy=False)
    all_level_approved = fields.Boolean(
        'All Level Approved', default=False, compute='_compute_all_level_approved'
    )
    is_display = fields.Boolean('Is Display', default=False, compute='_compute_is_approval_reject_button')
    can_confirm_order = fields.Boolean(compute='_compute_can_confirm_order')

    is_rejected = fields.Boolean(copy=False)
    reject_date = fields.Datetime(copy=False)
    rejected_user_id = fields.Many2one('res.users', string='Rejected By', copy=False)
    reject_reason = fields.Text(copy=False)

    def _get_approval_company(self):
        self.ensure_one()
        for comp in [self.company_id, self.warehouse_id.company_id, self.env.company]:
            if comp and comp.dynamic_approval:
                return comp
        return self.company_id or self.warehouse_id.company_id or self.env.company

    def _get_approval_amount(self):
        self.ensure_one()
        product_lines = self.line_ids.filtered(lambda l: not l.display_type)
        if product_lines:
            subtotal = sum(
                (l.qty or 0.0) * (l.sale_price or 0.0) * (1.0 - (l.discount_percent or 0.0) / 100.0)
                for l in product_lines
            )
            vat = sum(
                ((l.qty or 0.0) * (l.sale_price or 0.0) * (1.0 - (l.discount_percent or 0.0) / 100.0)) * (
                        (l.vat_percent or 15.0) / 100.0)
                for l in product_lines
            )
            company = self._get_approval_company()
            if company.approval_type == 'before_tax_amount':
                return subtotal
            return subtotal + vat
        tot = self.total_amount
        vat = self.total_vat
        if self._get_approval_company().approval_type == 'before_tax_amount':
            return tot - vat
        return tot

    def _get_quotation_approvals(self):
        ModelApproval = self.env['model.approval'].sudo().with_context(active_test=False)
        ir_model = self.env['ir.model'].sudo().search([('model', '=', 'crm.commercial.quotation')], limit=1)
        domain = [
            '|', '|', '|',
            ('model_id', '=', 'crm.commercial.quotation'),
            ('model_id.model', '=', 'crm.commercial.quotation'),
            ('model_id', '=', ir_model.id if ir_model else 0),
            ('model_id.name', '=', 'CRM Commercial Quotation'),
        ]
        records = ModelApproval.search(domain)
        if not records and ir_model:
            records = ModelApproval.search([('model_id', '=', ir_model.id)])
        approvals = records.mapped('approval_ids')
        if not approvals:
            all_configs = ModelApproval.search([])
            for conf in all_configs:
                if conf.model_id and (
                        conf.model_id.model == 'crm.commercial.quotation' or conf.model_id.name == 'CRM Commercial Quotation'):
                    approvals |= conf.approval_ids
        return approvals.sorted(key=lambda l: (l.minimum_amount or 0.0, l.id))

    @api.depends('company_id', 'warehouse_id')
    @api.depends_context('company')
    def _compute_is_approval(self):
        for rec in self:
            rec.is_approval = bool(rec._get_approval_company().dynamic_approval)

    @api.depends('company_id', 'warehouse_id', 'is_approval', 'state')
    @api.depends_context('company')
    def _compute_suggested_ids(self):
        approvals = self._get_quotation_approvals()
        for rec in self:
            rec.suggested_ids = approvals if rec.is_approval else False
            if rec.is_approval and approvals and rec.state == 'draft':
                if not rec.quotation_approval_ids:
                    rec.quotation_approval_ids = approvals
                if not rec.quotation_approval_id:
                    rec.quotation_approval_id = approvals[0]

    @api.depends('company_id', 'warehouse_id', 'suggested_ids', 'quotation_approval_ids')
    def _compute_quotation_approval_id(self):
        for rec in self:
            company = rec._get_approval_company()
            if not company.dynamic_approval:
                rec.quotation_approval_id = False
                continue
            approvals = rec.quotation_approval_ids or rec.suggested_ids or self._get_quotation_approvals()
            rec.quotation_approval_id = approvals[:1] or False

    @api.depends('approved_line_ids', 'approved_line_ids.state')
    def _compute_all_level_approved(self):
        for rec in self:
            rec.all_level_approved = bool(
                rec.approved_line_ids and all(rec.approved_line_ids.mapped('state'))
            )

    def _is_quotation_approval_required(self):
        self.ensure_one()
        company = self._get_approval_company()
        if not company.dynamic_approval:
            return False
        if self.assigned_id and self.assigned_id.quotation_auto_approval:
            return False
        approvals = (
                self.quotation_approval_ids
                or self.suggested_ids
                or self._get_quotation_approvals()
                or self.quotation_approval_id
        )
        return bool(approvals)

    @api.depends('quotation_approval_id', 'quotation_approval_ids', 'suggested_ids',
                 'is_approval', 'assigned_id.quotation_auto_approval', 'company_id', 'warehouse_id')
    def _compute_approval_required(self):
        for rec in self:
            rec.approval_required = rec._is_quotation_approval_required()

    @api.depends(
        'user_ids', 'group_ids', 'state',
        'current_waiting_approval_line_id',
        'current_waiting_approval_line_id.state',
        'current_waiting_approval_line_id.approved_user_ids',
        'current_waiting_approval_line_id.user_sequence_ids',
        'current_waiting_approval_line_id.user_sequence_ids.sequence',
    )
    @api.depends_context('uid')
    @api.depends_context('uid')
    def _compute_is_approval_reject_button(self):
        user = self.env.user
        for rec in self:
            allowed = False
            if rec.state == 'waiting':
                current_line = rec.current_waiting_approval_line_id
                if current_line and not current_line.state:
                    if current_line.user_ids:
                        already_approved_ids = current_line.approved_user_ids.ids
                        ordered_users = rec._get_ordered_level_users(current_line)
                        next_user = next(
                            (u for u in ordered_users if u.id not in already_approved_ids),
                            None,
                        )
                        if next_user and next_user.id == user.id:
                            allowed = True
                    elif current_line.group_ids:
                        if (
                                bool(set(current_line.group_ids.ids) & set(user.groups_id.ids))
                                and user not in current_line.approved_user_ids
                        ):
                            allowed = True
                else:
                    if rec.user_ids and user in rec.user_ids:
                        allowed = True
                    elif rec.group_ids and bool(set(rec.group_ids.ids) & set(user.groups_id.ids)):
                        allowed = True
            rec.is_approval_reject_button = allowed
            rec.is_display = allowed

    def _get_ordered_level_users(self, approved_line):
        """Return ordered list of res.users for a user-based approval level.
        Uses 3-tier fallback:
        1. Runtime sequence copied at submission
        2. Template line user sequence
        3. Alphabetical order by user name
        """
        self.ensure_one()
        if approved_line.user_sequence_ids:
            return [s.user_id for s in approved_line.user_sequence_ids.sorted('sequence')]

        template = approved_line.quotation_approval_id or self.quotation_approval_id
        template_line = (
            template.approval_line_ids.filtered(
                lambda l: l.level == approved_line.approval_level
            )[:1]
            if template
            else None
        )
        if template_line and template_line.user_sequence_ids:
            return [s.user_id for s in template_line.user_sequence_ids.sorted('sequence')]

        return sorted(approved_line.user_ids, key=lambda u: u.name or '')

    def _prepare_approved_line(self, line):
        """Copy approval line template into a crm.commercial.quotation.approved row,
        preserving the admin-defined user sequence order.
        """
        if not line:
            return {}
        user_sequence_vals = [
            (0, 0, {'user_id': s.user_id.id, 'sequence': s.sequence})
            for s in line.user_sequence_ids.sorted('sequence')
        ]
        return {
            'approval_level': line.level,
            'quotation_approval_id': line.approval_id.id if line.approval_id else False,
            'user_ids': line.user_ids.ids if line.user_ids else [],
            'group_ids': line.group_ids.ids if line.group_ids else [],
            'user_sequence_ids': user_sequence_vals,
        }

    @api.depends('state', 'create_uid', 'approval_required')
    @api.depends_context('uid')
    def _compute_can_confirm_order(self):
        current_uid = self.env.uid
        for rec in self:
            is_creator = bool(rec.create_uid) and rec.create_uid.id == current_uid
            can_confirm_state = (
                    rec.state == 'approved'
                    or (rec.state == 'draft' and not rec.approval_required)
            )
            rec.can_confirm_order = is_creator and can_confirm_state

    @api.onchange('quotation_approval_id', 'quotation_approval_ids')
    def _onchange_quotation_approval_id(self):
        if self.suggested_ids:
            allowed_ids = {
                r._origin.id or r.id
                for r in self.suggested_ids
                if (r._origin.id or isinstance(r.id, int))
            }
            if self.quotation_approval_id:
                selected_id = self.quotation_approval_id._origin.id or self.quotation_approval_id.id
                if isinstance(selected_id, int) and selected_id not in allowed_ids:
                    return {'warning': {'title': _('Warning'),
                                        'message': _('Selected Approval is not proper as per your configuration!')}}
            if self.quotation_approval_ids:
                selected_ids = {
                    r._origin.id or r.id
                    for r in self.quotation_approval_ids
                    if (r._origin.id or isinstance(r.id, int))
                }
                if not selected_ids.issubset(allowed_ids):
                    return {'warning': {'title': _('Warning'),
                                        'message': _('Selected Approval is not proper as per your configuration!')}}

    def _clear_approval_activities(self):
        for rec in self:
            try:
                rec.activity_ids.filtered(lambda a: a.summary == APPROVAL_SUMMARY).sudo().unlink()
            except Exception:
                pass

    def _notify_approvers(self):
        self.ensure_one()
        self._clear_approval_activities()
        current_line = self.current_waiting_approval_line_id
        users = self.env['res.users']
        if current_line and not current_line.state:
            if current_line.user_ids:
                already_approved_ids = current_line.approved_user_ids.ids
                ordered_users = self._get_ordered_level_users(current_line)
                next_user = next(
                    (u for u in ordered_users if u.id not in already_approved_ids),
                    None,
                )
                if next_user:
                    users = next_user
            elif current_line.group_ids:
                group_ids_set = set(current_line.group_ids.ids)
                users = current_line.group_ids[0].users.filtered(
                    lambda u: u.active and bool(group_ids_set & set(u.groups_id.ids))
                              and u not in current_line.approved_user_ids
                )
        else:
            users = self.user_ids
            if not users and self.group_ids:
                group_ids_set = set(self.group_ids.ids)
                users = self.group_ids[0].users.filtered(
                    lambda u: u.active and bool(group_ids_set & set(u.groups_id.ids))
                )
        for user in users:
            try:
                self.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=user.id, summary=APPROVAL_SUMMARY,
                    note=_('Quotation %s needs your approval (level %s).') % (self.name, self.next_approval_level))
            except Exception:
                pass

    def _notify_salesman(self, body):
        self.ensure_one()
        if self.assigned_id:
            self.message_post(body=body, partner_ids=self.assigned_id.partner_id.ids,
                              subtype_xmlid='mail.mt_comment')

    def action_submit_for_approval(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Only draft quotations can be sent for approval.'))
            if not rec.line_ids.filtered(lambda l: not l.display_type):
                raise ValidationError(_('Please add at least one product line.'))
            if not rec._is_quotation_approval_required():
                raise UserError(_('This quotation does not need approval.'))
            approvals = (
                    rec.quotation_approval_ids
                    or rec.suggested_ids
                    or rec.quotation_approval_id
                    or rec._get_quotation_approvals()
            )
            if not approvals:
                raise ValidationError(_('No approval level found!'))
            ordered_approvals = approvals.sorted(key=lambda a: (a.minimum_amount or 0.0, a.id))
            rec.approved_line_ids.unlink()

            approval_lines_vals = []
            seq_level = 1
            for approval_tmpl in ordered_approvals:
                for line in approval_tmpl.approval_line_ids.sorted('level'):
                    line_vals = rec._prepare_approved_line(line)
                    line_vals['approval_level'] = seq_level
                    approval_lines_vals.append((0, 0, line_vals))
                    seq_level += 1
            if not approval_lines_vals:
                raise ValidationError(_('No approval level found!'))

            rec.with_context(approval_flow=True).write({
                'quotation_approval_ids': [(6, 0, ordered_approvals.ids)],
                'quotation_approval_id': ordered_approvals[0].id,
                'approved_line_ids': approval_lines_vals,
                'approved_user_ids': [(5, 0, 0)],
                'is_rejected': False,
                'current_approval_state': False,
            })
            rec._log_audit(
                'Sent for Approval',
                _('Approval levels: %s') % ', '.join(ordered_approvals.mapped('display_name')),
            )
            rec._goto_next_approval_level()
        return True

    def _goto_next_approval_level(self):
        self.ensure_one()
        rec = self.with_context(approval_flow=True)
        pending = rec.approved_line_ids.filtered(lambda l: not l.state).sorted(
            lambda l: (l.approval_level, l.sequence, l.id)
        )
        if not pending:
            rec.write({
                'state': 'approved',
                'user_ids': [(5, 0, 0)],
                'group_ids': [(5, 0, 0)],
                'current_waiting_approval_line_id': False,
                'next_approval_level': False,
                'current_approval_state': True,
            })
            self._clear_approval_activities()
            self._log_audit('Quotation Approved', _('All approval levels completed.'))
            self._notify_salesman(_('Quotation %s has been fully approved.') % self.name)
            return

        active_line = pending[0]
        rec.write({
            'state': 'waiting',
            'current_waiting_approval_line_id': active_line.id,
            'next_approval_level': str(active_line.approval_level),
            'user_ids': [(6, 0, active_line.user_ids.ids)],
            'group_ids': [(6, 0, active_line.group_ids.ids)],
            'current_approval_state': False,
        })
        self._notify_approvers()

    def action_approval_approve(self):
        for rec in self:
            if rec.state != 'waiting' or not rec.is_approval_reject_button:
                raise UserError(_('You are not allowed to approve this quotation.'))

            active_line = rec.current_waiting_approval_line_id
            if not active_line or active_line.state:
                pending = rec.approved_line_ids.filtered(lambda l: not l.state).sorted(
                    lambda l: (l.approval_level, l.sequence, l.id)
                )
                if not pending:
                    rec._goto_next_approval_level()
                    continue
                active_line = pending[0]

            current_level = active_line.approval_level
            current_user = self.env.user
            user_group_ids = set(current_user.groups_id.ids)

            allowed = False
            if active_line.user_ids:
                already_approved_ids = active_line.approved_user_ids.ids
                ordered_users = rec._get_ordered_level_users(active_line)
                next_user = next(
                    (u for u in ordered_users if u.id not in already_approved_ids),
                    None,
                )
                if next_user and next_user.id == current_user.id:
                    allowed = True
            elif active_line.group_ids and bool(set(active_line.group_ids.ids) & user_group_ids):
                allowed = current_user not in active_line.approved_user_ids

            if not allowed:
                raise UserError(
                    _('You are not the designated approver for the current step (Level %s).') % current_level)

            if current_user not in active_line.approved_user_ids:
                active_line.write({
                    'approved_user_ids': [(4, current_user.id)],
                    'approved_date': fields.Datetime.now(),
                    'approved_id': current_user.id,
                })
                rec.approved_user_ids = [(4, current_user.id)]

            if active_line.user_ids:
                is_level_complete = set(active_line.user_ids.ids).issubset(
                    set(active_line.approved_user_ids.ids)
                )
            else:
                is_level_complete = True

            if is_level_complete:
                active_line.write({'state': True})
                rec.with_context(approval_flow=True).write({'current_approval_state': True})
                rec._log_audit(
                    'Approval Level Approved',
                    _('Level %s approved by %s.') % (current_level, current_user.name),
                )
                rec._goto_next_approval_level()
            else:
                rec._log_audit(
                    'Approval Step Approved',
                    _('Level %s step approved by %s. Waiting for next approver.') % (current_level, current_user.name),
                )
                rec._notify_approvers()
                rec._compute_is_approval_reject_button()
        return True

    def action_approval_reject(self):
        self.ensure_one()
        if self.state != 'waiting' or not self.is_approval_reject_button:
            raise UserError(_('You are not allowed to reject this quotation.'))
        return {
            'name': _('Reject Quotation'),
            'type': 'ir.actions.act_window',
            'view_mode': 'form',
            'res_model': 'crm.commercial.quotation.reject',
            'target': 'new',
            'context': {'default_quotation_id': self.id},
        }

    def action_reset_approval(self):
        for rec in self:
            if rec.state != 'rejected':
                continue
            rec.approved_line_ids.unlink()
            rec.with_context(approval_flow=True).write({
                'state': 'draft', 'user_ids': [(5, 0, 0)], 'group_ids': [(5, 0, 0)],
                'current_waiting_approval_line_id': False, 'next_approval_level': False,
                'current_approval_state': False})
        return True

    assigned_id = fields.Many2one(
        "res.users",
        string="Assigned Salesman",
        domain="[('is_salesman', '=', True)]",
        default=lambda self: self._default_assigned_id(),
        index=True,
        required=True,
    )
    project_category_id = fields.Many2one(
        "crm.commercial.project.category", string="Project Category", index=True, required=True
    )
    product_category_ids = fields.Many2many(
        "product.category",
        "crm_commercial_quotation_products_category_rel",
        "quotation_id",
        "category_id",
        string="Product Group",
        index=True,
        required=True,
        help="Select product category to auto-populate Payment Terms, Warranty Terms and Salient Features tabs.",
    )
    crm_product_category_ids = fields.Many2many(
        # added by vengatesh sep 21
        "product.category",
        "crm_commercial_quotation_product_category_rel",
        "quotation_id",
        "category_id",
        string="CRM Product Category",
        compute="_compute_crm_product_category_ids",
    )
    allowed_product_category_ids = fields.Many2many(
        "product.category",
        string="Allowed Product Groups",
        compute="_compute_allowed_product_category_ids",
    )
    # products_category_ids = fields.Many2many(
    #     "product.category",
    #     "crm_commercial_quotation_products_category_rel",
    #     "quotation_id",
    #     "category_id",
    #     string="Products Groups",
    #     index=True,
    #     # help="Select product category to auto-populate Payment Terms, Warranty Terms and Salient Features tabs.",
    # )

    project_name = fields.Char(string="Project Name", index=True, required=True)

    expected_gross_margin = fields.Float(
        string="Expected Gross Margin %", readonly=True
    )
    approved_date = fields.Date(string="Approved Date", readonly=True, copy=False)
    expected_confirmation_date = fields.Date(string="Expected Confirmation Date")
    date = fields.Date(string="Date", default=fields.Date.context_today, required=True)
    expiry_date = fields.Date(string="Expiry Date")
    project_expected_closure_date = fields.Date(string="Project Expected Closure Date")
    developer = fields.Char(string="Developer")
    possibility_percent = fields.Float(string="Probability (%)", default=50.0)
    project_status_id = fields.Many2one(
        "crm.commercial.project.status",
        string="Project Status",
        # required=True,
    )

    @api.model
    def _get_quotation_expiry_days(self):
        val = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("crm_commercial.quotation_expiry_days", default="0")
        )
        try:
            return int(val or 0)
        except (ValueError, TypeError):
            return 0

    @api.constrains(
        'expiry_date',
        'expected_confirmation_date',
        'project_expected_closure_date'
    )
    def _check_date_sequence(self):
        for record in self:
            if (
                    record.expected_confirmation_date
                    and record.expiry_date
                    and record.expected_confirmation_date >= record.expiry_date
            ):
                raise ValidationError(
                    _("Expiry Date must be greater than Expected Confirmation Date.")
                )

            if (
                    record.expiry_date
                    and record.project_expected_closure_date
                    and record.expiry_date >= record.project_expected_closure_date
            ):
                raise ValidationError(
                    _("Project Expected Closure Date must be greater than Expiry Date.")
                )

    @api.onchange("expiry_date")
    def _onchange_expiry_date(self):
        for record in self:
            if record.expiry_date and record.expiry_date < fields.Date.today():
                raise ValidationError(_("Expiry Date must be today or a future date."))

    @api.onchange("project_status_id")
    def _onchange_project_status_id(self):
        if self.project_status_id:
            self.possibility_percent = self.project_status_id.probability

    project_detail_status_id = fields.Many2one(
        "crm.commercial.project.detail.status",
        string="Project Detail Status",
        # required=True,
    )
    consultant_id = fields.Many2one(
        "crm.commercial.consultant",
        string="Consultant",
    )

    # @api.constrains("project_status_id", "project_detail_status_id", "consultant_id")
    # def _check_required_project_fields(self):
    #     for rec in self:
    #         if rec.state in ("cancelled", "closed"):
    #             continue
    #         missing_fields = []
    #         if not rec.project_status_id:
    #             missing_fields.append(_("Project Status"))
    #         if not rec.project_detail_status_id:
    #             missing_fields.append(_("Project Detail Status"))
    #         if not rec.consultant_id:
    #             missing_fields.append(_("Consultant"))
    #
    #         if missing_fields:
    #             raise ValidationError(
    #                 _(
    #                     "The following fields are mandatory:\n- %s"
    #                 )
    #                 % "\n- ".join(missing_fields)
    #             )

    @api.constrains("line_ids", "line_ids.product_id", "line_ids.display_type")
    def _check_required_product_lines(self):
        if self.env.context.get("skip_validation") or self.env.context.get("approval_flow"):
            return
        for rec in self:
            if rec.state in ("cancelled", "closed"):
                continue
            product_lines = rec.line_ids.filtered(
                lambda l: not l.display_type and l.product_id
            )
            if not product_lines:
                raise ValidationError(
                    _("Please add at least one product in the grid before saving the quotation.")
                )

    tag_ids = fields.Many2many("crm.tag", string="Tags")
    ignore_for_reporting = fields.Boolean(
        string="Ignore this quotation for Reporting", default=False
    )
    show_vat_row_wise = fields.Boolean(
        string="Show the VAT calculation Row wise",
        default=False,
        help="If enabled, shows row-wise VAT details in PDF.",
    )

    # Additional Info Section
    supplier_support_recording = fields.Float(
        string="Total Special Price Support", default=0.0
    )
    dsi_type = fields.Selection(
        [
            ("zero", "Zero"),
            ("original", "Original"),
            ("management", "Management Defined"),
        ],
        string="DSI Mode",
        default="zero",
    )
    dsi_percent = fields.Float(string="DSI %", default=0.0)
    salesman_commission_percent = fields.Float(
        string="Salesman Commission %", default=0.0
    )
    additional_discount_percent = fields.Float(
        string="Additional Discount %", default=0.0
    )
    promotion_percent = fields.Float(string="Promotion (E) %", default=0.0)

    total_project_value = fields.Float(
        string="Total Project Value", compute="_compute_costing_summary", store=True
    )
    delivered_value = fields.Float(string="Delivered Value", default=0.0)
    balance_value = fields.Float(
        string="Balance", compute="_compute_balance_value", store=True
    )

    # Costing Summary Fields
    total_selling_price = fields.Float(
        string="Total Selling Price (A)", compute="_compute_costing_summary", store=True
    )
    total_cost = fields.Float(
        string="Total Cost (B)", compute="_compute_costing_summary", store=True
    )
    total_supplier_support = fields.Float(
        string="Total Special Price Support (S)",
        compute="_compute_costing_summary",
        store=True,
    )
    total_dsi = fields.Float(
        string="Total DSI (C)", compute="_compute_costing_summary", store=True
    )
    total_smc = fields.Float(
        string="Total SMC (D)", compute="_compute_costing_summary", store=True
    )
    total_promo = fields.Float(
        string="Total Promo (E)", compute="_compute_costing_summary", store=True
    )
    net_price = fields.Float(
        string="Net Price (X)", compute="_compute_costing_summary", store=True
    )
    gross_margin = fields.Float(
        string="Gross Margin", compute="_compute_costing_summary", store=True
    )
    gross_margin_percent = fields.Float(
        string="Gross Margin (%)", compute="_compute_costing_summary", store=True
    )
    total_vat = fields.Float(
        string="Total VAT", compute="_compute_costing_summary", store=True
    )
    total_amount = fields.Float(
        string="Total Amount", compute="_compute_costing_summary", store=True
    )

    # Details & Tabs
    line_ids = fields.One2many(
        "crm.commercial.quotation.line",
        "quotation_id",
        string="General Material List Lines",
        copy=True,
    )
    payment_terms_tab = fields.Html(
        string="Payment Terms",
        compute="_compute_category_terms",
        store=True,
        readonly=False,
        precompute=True,
    )
    warranty_terms_tab = fields.Html(
        string="Warranty Terms",
        compute="_compute_category_terms",
        store=True,
        readonly=False,
        precompute=True,
    )
    salient_features_tab = fields.Html(
        string="Salient Features",
        compute="_compute_category_terms",
        store=True,
        readonly=False,
        precompute=True,
    )
    reason_for_loss_project_tab = fields.Html(
        string="Reason For Loss Project",
        # compute="_compute_category_terms",
        # store=True,
        readonly=False,
        # precompute=True,
    )

    def _get_pdf_line_pages(self):
        """Split the quotation lines into PDF pages.

        The report uses fixed-height pages with the footer pinned at the bottom,
        so the number of rows per page is estimated from how far each wraps.
        """
        self.ensure_one()
        first, following, total = 640, 870, 30  # usable table height, px

        def height(line):
            if line.display_type:
                rows = math.ceil(len(line.name or "") / 120)
            else:
                rows = max(
                    math.ceil(len(line.product_id.name or "") / 22),
                    math.ceil(len(line.product_id.default_code or "") / 16),
                )
            return 8 + 13 * max(rows, 1)

        pages = [self.line_ids.browse()]
        used, room = 0, first
        for line in self.line_ids:
            needed = height(line)
            if pages[-1] and used + needed > room:
                pages.append(self.line_ids.browse())
                used, room = 0, following
            pages[-1] |= line
            used += needed
        if used + total > room and len(pages[-1]) > 1:
            # keep the total row together with at least one line
            last = pages[-1][-1]
            pages[-1] -= last
            pages.append(last)
        return pages

    def _default_settings_tab(self):
        ICP = self.env["ir.config_parameter"].sudo()
        header = ICP.get_param("crm_commercial.terms_header_notes", default="")
        paragraph = ICP.get_param(
            "crm_commercial.quotation_intro_paragraph", default=""
        )
        footer = ICP.get_param("crm_commercial.terms_footer_notes", default="")
        combined = (header or "") + (paragraph or "") + (footer or "")
        return combined if combined.strip() else False

    settings_tab = fields.Html(string="Settings", default=_default_settings_tab)
    audit_ids = fields.One2many(
        "crm.commercial.quotation.audit",
        "quotation_id",
        string="Audit Log",
        readonly=True,
    )
    attachment_cr = fields.Binary(string="C.R.", attachment=True)
    attachment_cr_filename = fields.Char(string="C.R. File Name")
    attachment_vat = fields.Binary(string="VAT", attachment=True)
    attachment_vat_filename = fields.Char(string="VAT File Name")
    attachment_national_address = fields.Binary(string="National Address", attachment=True)
    attachment_national_address_filename = fields.Char(string="National Address File Name")
    attachment_company_rep = fields.Binary(string="Company's Representative", attachment=True)
    attachment_company_rep_filename = fields.Char(string="Company's Representative File Name")
    additional_document_attachment_ids = fields.Many2many(
        comodel_name="ir.attachment",
        relation="crm_commercial_quotation_additional_doc_rel",
        column1="quotation_id",
        column2="attach_document_id",
        string="Additional Document(s)",
        help="Multiple Images and PDFs can be attached here.",
        public=True,
    )
    additional_documents_description = fields.Text(
        string="Additional Documents Description"
    )
    sale_order_ids = fields.One2many(
        "crm.commercial.sale.order", "quotation_id", string="Sale Orders"
    )
    sale_order_count = fields.Integer(
        string="Sale Orders Count", compute="_compute_sale_order_count"
    )

    @api.depends("sale_order_ids")
    def _compute_sale_order_count(self):
        for rec in self:
            rec.sale_order_count = len(rec.sale_order_ids)

    def action_view_sale_order(self):
        self.ensure_one()
        orders = self.sale_order_ids
        action = self.env["ir.actions.actions"]._for_xml_id(
            "crm_commercial.action_crm_commercial_sale_order"
        )
        if len(orders) > 1:
            action["domain"] = [("id", "in", orders.ids)]
        elif len(orders) == 1:
            form_view = [
                (
                    self.env.ref(
                        "crm_commercial.view_crm_commercial_sale_order_form"
                    ).id,
                    "form",
                )
            ]
            if "views" in action:
                action["views"] = form_view + [
                    (state, view) for state, view in action["views"] if view != "form"
                ]
            else:
                action["views"] = form_view
            action["res_id"] = orders.id
        else:
            action = {"type": "ir.actions.act_window_close"}
        return action

    def _get_combined_category_terms(self):
        """Collect unique terms from all quotation line categories and parents."""
        self.ensure_one()

        categories = self.env["product.category"]
        seen_category_ids = set()

        for line in self.line_ids:
            product = line.product_id

            category = (
                    line.product_category_id
                    or (
                        getattr(product, "product_group_id", False)
                        if product else False
                    )
                    or (
                        getattr(product, "product_category_id", False)
                        if product else False
                    )
                    or (product.categ_id if product else False)
            )

            # Include the selected category and all its parent categories.
            while category:
                if category.id not in seen_category_ids:
                    categories |= category
                    seen_category_ids.add(category.id)

                category = category.parent_id

        payment_terms = []
        warranty_terms = []
        salient_features = []

        for category in categories:
            if (
                    category.payment_terms_content
                    and category.payment_terms_content not in payment_terms
            ):
                payment_terms.append(category.payment_terms_content)

            if (
                    category.warranty_terms_content
                    and category.warranty_terms_content not in warranty_terms
            ):
                warranty_terms.append(category.warranty_terms_content)

            if (
                    category.salient_features_content
                    and category.salient_features_content not in salient_features
            ):
                salient_features.append(category.salient_features_content)

        # These fields are Html fields, so use HTML line breaks.
        return {
            "payment_terms_tab": "<br/>".join(payment_terms) or False,
            "warranty_terms_tab": "<br/>".join(warranty_terms) or False,
            "salient_features_tab": "<br/>".join(salient_features) or False,
        }

    @api.depends(
        "line_ids",
        "line_ids.product_id",
        "line_ids.product_category_id",
        "line_ids.product_category_id.payment_terms_content",
        "line_ids.product_category_id.warranty_terms_content",
        "line_ids.product_category_id.salient_features_content",
        "line_ids.product_id.categ_id",
    )
    def _compute_category_terms(self):
        for rec in self:
            values = rec._get_combined_category_terms()

            rec.payment_terms_tab = values["payment_terms_tab"]
            rec.warranty_terms_tab = values["warranty_terms_tab"]
            rec.salient_features_tab = values["salient_features_tab"]

    @api.onchange("line_ids")
    def _onchange_line_ids_product_category(self):
        """Refresh all terms when quotation lines change in the form."""
        for rec in self:
            values = rec._get_combined_category_terms()
            if rec.payment_terms_tab != values["payment_terms_tab"]:
                rec.payment_terms_tab = values["payment_terms_tab"]
            if rec.warranty_terms_tab != values["warranty_terms_tab"]:
                rec.warranty_terms_tab = values["warranty_terms_tab"]
            if rec.salient_features_tab != values["salient_features_tab"]:
                rec.salient_features_tab = values["salient_features_tab"]

    # @api.depends("line_ids.product_category_id", "line_ids.product_id")
    # def _compute_category_terms(self):
    #     for rec in self:
    #         payment_terms = False
    #         warranty_terms = False
    #         salient_features = False
    #         # reason_for_project=False
    #
    #         for line in rec.line_ids:
    #             cat = line.product_category_id or (
    #                 line.product_id.categ_id if line.product_id else False
    #             )
    #             while cat:
    #                 if cat.payment_terms_content and not payment_terms:
    #                     payment_terms = cat.payment_terms_content
    #                 if cat.warranty_terms_content and not warranty_terms:
    #                     warranty_terms = cat.warranty_terms_content
    #                 if cat.salient_features_content and not salient_features:
    #                     salient_features = cat.salient_features_content
    #                 if payment_terms and warranty_terms and salient_features:
    #                     break
    #                 cat = cat.parent_id
    #
    #         if payment_terms:
    #             rec.payment_terms_tab = payment_terms
    #         elif not rec.payment_terms_tab:
    #             rec.payment_terms_tab = False
    #
    #         if warranty_terms:
    #             rec.warranty_terms_tab = warranty_terms
    #         elif not rec.warranty_terms_tab:
    #             rec.warranty_terms_tab = False
    #
    #         if salient_features:
    #             rec.salient_features_tab = salient_features
    #         elif not rec.salient_features_tab:
    #             rec.salient_features_tab = False
    #
    #         # if reason_for_project:
    #         #     rec.reason_for_loss_project_tab = reason_for_project
    #         # elif not rec.reason_for_loss_project_tab:
    #         #     rec.reason_for_loss_project_tab = False
    #
    # @api.onchange("line_ids")
    # def _onchange_line_ids_product_category(self):
    #     """Populate payment terms, warranty terms, and salient features strictly when product category or product is selected in grid lines."""
    #     payment_terms = False
    #     warranty_terms = False
    #     salient_features = False
    #
    #     for line in self.line_ids:
    #         cat = line.product_category_id or (
    #             line.product_id.categ_id if line.product_id else False
    #         )
    #         while cat:
    #             if cat.payment_terms_content and not payment_terms:
    #                 payment_terms = cat.payment_terms_content
    #             if cat.warranty_terms_content and not warranty_terms:
    #                 warranty_terms = cat.warranty_terms_content
    #             if cat.salient_features_content and not salient_features:
    #                 salient_features = cat.salient_features_content
    #             if payment_terms and warranty_terms and salient_features:
    #                 break
    #             cat = cat.parent_id
    #
    #     if payment_terms:
    #         self.payment_terms_tab = payment_terms
    #     if warranty_terms:
    #         self.warranty_terms_tab = warranty_terms
    #     if salient_features:
    #         self.salient_features_tab = salient_features

    @api.model
    def _generate_quotation_sequence(self, vals):
        now = datetime.now()
        current_month = now.month
        current_year = now.year
        year_str = now.strftime("%y")
        month_str = now.strftime("%m")

        sequence = self.env["ir.sequence"].sudo().search([("code", "=", "crm.commercial.quotation")], limit=1)
        if not sequence:
            raise ValidationError(_("Sequence 'crm.commercial.quotation' not found!"))

        step = getattr(sequence, "number_increment", 1) or 1
        loc = ""
        number = 1

        location_id = False
        if vals.get("work_center_id"):
            location_id = self.env["work.center.location"].browse(vals["work_center_id"])
        elif self and hasattr(self, "work_center_id") and self.work_center_id:
            location_id = self.work_center_id
        else:
            location_id = self._get_work_center(vals)

        if location_id and not vals.get("work_center_id"):
            vals["work_center_id"] = location_id.id

        if location_id:
            loc = location_id.code or (location_id.name[:3].upper() if location_id.name else "")

        date_range = False
        if sequence.use_date_range and getattr(sequence, "use_location_wise", False):
            if not location_id:
                raise ValidationError(
                    _("Work Center is required to generate the sequence number. Please select a Work Center or Warehouse.")
                )
            domain = [
                ("sequence_id", "=", sequence.id),
                ("date_from", "<=", now.date()),
                ("date_to", ">=", now.date()),
                ("work_center_id", "=", location_id.id),
            ]
            date_range = self.env["ir.sequence.date_range"].sudo().search(domain, limit=1)
            if not date_range:
                for dr in self.env["ir.sequence.date_range"].sudo().search([
                    ("sequence_id", "=", sequence.id),
                    ("work_center_id", "=", location_id.id),
                ]):
                    if dr.date_from and dr.date_to and dr.date_from.year == current_year and dr.date_from.month == current_month:
                        date_range = dr
                        break
            if not date_range:
                raise ValidationError(
                    _("No sequence date range configured for Work Center '%s' in sequence '%s'. "
                      "Please go to Settings > Sequences and add a line for '%s' with its Prefix (e.g. %s).")
                    % (location_id.name, sequence.name, location_id.name,
                       (location_id.name[:3].upper() if location_id.name else "JED"))
                )
            loc = date_range.location_code or loc
            number = date_range.number_next_actual
            date_range.sudo().write({"number_next_actual": number + step})

        elif sequence.use_date_range:
            domain = [
                ("sequence_id", "=", sequence.id),
                ("date_from", "<=", now.date()),
                ("date_to", ">=", now.date()),
            ]
            date_range = self.env["ir.sequence.date_range"].sudo().search(domain, limit=1)
            if not date_range:
                for dr in self.env["ir.sequence.date_range"].sudo().search([("sequence_id", "=", sequence.id)]):
                    if dr.date_from and dr.date_to and dr.date_from.year == current_year and dr.date_from.month == current_month:
                        date_range = dr
                        break
            if date_range:
                loc = date_range.location_code or loc
                number = date_range.number_next_actual
                date_range.sudo().write({"number_next_actual": number + step})
            else:
                number = sequence.number_next_actual
                sequence.sudo().write({"number_next_actual": number + step})

        else:
            number = sequence.number_next_actual
            sequence.sudo().write({"number_next_actual": number + step})

        raw_prefix = (sequence.prefix or "").strip()
        prefix, suffix = sequence._get_prefix_suffix()
        prefix = prefix or ""
        suffix = suffix or ""
        padding = sequence.padding
        has_date_tokens = "%(" in raw_prefix or "%(" in (sequence.suffix or "")
        include_loc = bool(date_range or getattr(sequence, "use_location_wise", False))
        loc_part = loc if include_loc else ""
        if prefix and loc_part and loc_part.startswith(prefix):
            loc_part = loc_part[len(prefix):]
        date_part = (
            ""
            if (has_date_tokens or (not sequence.use_date_range and not getattr(sequence, "use_location_wise", False)))
            else f"{year_str}{month_str}"
        )

        def _format_seq(num):
            return f"{prefix}{loc_part}{date_part}{str(num).zfill(padding)}{suffix}"

        seq = _format_seq(number)

        while self.sudo().search([("name", "=", seq)], limit=1):
            number += step
            if date_range:
                date_range.sudo().write({"number_next_actual": number + step})
            else:
                sequence.sudo().write({"number_next_actual": number + step})
            seq = _format_seq(number)

        return seq

    @api.model_create_multi
    def create(self, vals_list):
        ICP = self.env["ir.config_parameter"].sudo()
        header = ICP.get_param("crm_commercial.terms_header_notes", default="")
        paragraph = ICP.get_param(
            "crm_commercial.quotation_intro_paragraph", default=""
        )
        footer = ICP.get_param("crm_commercial.terms_footer_notes", default="")
        combined_settings = (header or "") + (paragraph or "") + (footer or "")

        user_region = (
            self.env.user.crm_commercial_region_id
            if not self.env.su and not self.env.context.get("ignore_region_filter")
            else False
        )
        for vals in vals_list:
            if user_region:
                vals["region_id"] = user_region.id
            if vals.get("dsi_type") in ("zero", "original"):
                vals["dsi_percent"] = 0.0

            if vals.get("name", _("New")) == _("New"):
                vals["name"] = self._generate_quotation_sequence(vals)

            if not vals.get("settings_tab") and combined_settings.strip():
                vals["settings_tab"] = combined_settings

            if vals.get("state") == "approved":
                today = fields.Date.context_today(self)
                if not vals.get("approved_date"):
                    vals["approved_date"] = today
                days = self._get_quotation_expiry_days()
                if days > 0:
                    if not vals.get("expected_confirmation_date"):
                        new_exp_conf = today + timedelta(days=days)
                        vals["expected_confirmation_date"] = new_exp_conf
                    else:
                        new_exp_conf = fields.Date.to_date(vals["expected_confirmation_date"])
                    if not vals.get("expiry_date"):
                        new_expiry = new_exp_conf + timedelta(days=days)
                        vals["expiry_date"] = new_expiry
                    else:
                        new_expiry = fields.Date.to_date(vals["expiry_date"])
                    if not vals.get("project_expected_closure_date"):
                        vals["project_expected_closure_date"] = new_expiry + timedelta(days=days)

            # Auto-create / link res.partner when phone or email is provided
            # but no partner_id is explicitly set on the record.
            if not vals.get("partner_id") and (vals.get("phone") or vals.get("email")):
                phone = (vals.get("phone") or "").strip()
                email = (vals.get("email") or "").strip()
                to_name = (vals.get("to_name") or "").strip()

                if phone:
                    domain = [("mobile", "=", phone)]
                else:
                    domain = [("email", "=", email)]

                existing_partner = self.env["res.partner"].search(domain, limit=1)

                if existing_partner:
                    vals["partner_id"] = existing_partner.id
                elif to_name:
                    partner_vals = {
                        "name": to_name,
                        "email": email or False,
                        "mobile": phone or False,
                        "street": vals.get("street") or False,
                        "street2": vals.get("street2") or False,
                        "zip": vals.get("zip") or False,
                        "state_id": vals.get("state_id") or False,
                        "country_id": vals.get("country_id") or False,
                        "partner_type_hhs": "customer",
                        "sub_partner_type": "project",
                        "user_id": vals.get("assigned_id") or self.env.user.id,
                    }
                    if vals.get("city_id"):
                        partner_vals["customer_city_id"] = vals["city_id"]
                    if vals.get("district"):
                        partner_vals["district_id"] = vals["district"]
                    if vals.get("region_id"):
                        partner_vals["region_id"] = vals["region_id"]

                    new_partner = self.env["res.partner"].create(partner_vals)
                    vals["partner_id"] = new_partner.id

        records = super(CrmCommercialQuotation, self).create(vals_list)
        if not self.env.context.get("skip_validation") and not self.env.context.get("approval_flow"):
            records._check_required_product_lines()
        for rec in records:
            if rec.is_approval and rec.suggested_ids and rec.state == "draft":
                ordered_approvals = rec.suggested_ids.sorted(
                    key=lambda l: (l.minimum_amount or 0.0, l.id)
                )
                if not rec.quotation_approval_ids:
                    rec.with_context(approval_flow=True, skip_auto_submit=True).write({
                        "quotation_approval_ids": [(6, 0, ordered_approvals.ids)],
                    })
                if not rec.quotation_approval_id:
                    rec.with_context(approval_flow=True, skip_auto_submit=True).write({
                        "quotation_approval_id": ordered_approvals[0].id,
                    })
            rec._distribute_dsi()
            rec._distribute_supplier_support()
            rec._log_audit(
                "Quotation Created",
                f"Created initial quotation record with status {rec.state}.",
            )
            if rec.assigned_id and rec.assigned_id.quotation_auto_approval:
                rec.state = "approved"
            # elif (
            #         rec.state == "draft"
            #         and rec._is_quotation_approval_required()
            #         and rec.line_ids.filtered(lambda l: not l.display_type)
            #         and not self.env.context.get("skip_auto_submit")
            #         and not self.env.context.get("approval_flow")
            # ):
            #     rec.with_context(approval_flow=True).action_submit_for_approval()
        return records

    def _update_partner_company_details(self):
        for rec in self:
            if not rec.partner_id:
                continue

            partner_vals = {
                "is_company": True,
            }

            if rec.company_name:
                partner_vals["company_name"] = rec.company_name

            if rec.phone_number:
                partner_vals["phone"] = rec.phone_number

            rec.partner_id.write(partner_vals)

    def write(self, vals):
        if (
                "region_id" in vals
                and not self.env.su
                and not self.env.context.get("ignore_region_filter")
                and self.env.user.crm_commercial_region_id
        ):
            vals = dict(vals, region_id=self.env.user.crm_commercial_region_id.id)
        if vals.get("dsi_type") in ("zero", "original"):
            vals["dsi_percent"] = 0.0
        elif "dsi_percent" in vals and "dsi_type" not in vals:
            for rec in self:
                if rec.dsi_type in ("zero", "original"):
                    vals["dsi_percent"] = 0.0
                    break

        if vals.get("state") == "approved":
            today = fields.Date.context_today(self)
            if "approved_date" not in vals:
                vals["approved_date"] = today
            days = self._get_quotation_expiry_days()
            if days > 0:
                if "expected_confirmation_date" not in vals:
                    new_exp_conf = today + timedelta(days=days)
                    vals["expected_confirmation_date"] = new_exp_conf
                else:
                    new_exp_conf = fields.Date.to_date(vals["expected_confirmation_date"])
                if "expiry_date" not in vals:
                    new_expiry = new_exp_conf + timedelta(days=days)
                    vals["expiry_date"] = new_expiry
                else:
                    new_expiry = fields.Date.to_date(vals["expiry_date"])
                if "project_expected_closure_date" not in vals:
                    vals["project_expected_closure_date"] = new_expiry + timedelta(days=days)

        if "state" in vals:
            for rec in self:
                rec._log_audit(
                    "Status Changed",
                    f'Status updated from {rec.state} to {vals.get("state")}.',
                )
        if vals.get("state") == "approved" and not self.env.context.get("approval_flow"):
            for rec in self:
                if rec.state != "approved" and rec.approval_required:
                    raise UserError(_('Quotation %s needs approval. Use "Send for Approval".') % rec.name)

        had_approval = {
            rec.id: bool(rec.quotation_approval_ids or rec.quotation_approval_id)
            for rec in self
        }
        res = super(CrmCommercialQuotation, self).write(vals)
        for rec in self:
            if not (rec.quotation_approval_ids or rec.quotation_approval_id) and had_approval.get(rec.id):
                if rec.is_approval and rec.suggested_ids and rec.state == "draft":
                    ordered_approvals = rec.suggested_ids.sorted(
                        key=lambda l: (l.minimum_amount or 0.0, l.id)
                    )
                    rec.with_context(approval_flow=True, skip_auto_submit=True).write({
                        "quotation_approval_ids": [(6, 0, ordered_approvals.ids)],
                        "quotation_approval_id": ordered_approvals[0].id,
                    })
        if not self.env.context.get("skip_distribute_dsi"):
            if any(k in vals for k in ("line_ids", "dsi_type", "dsi_percent")):
                self.with_context(skip_distribute_dsi=True)._distribute_dsi()
            if any(k in vals for k in ("line_ids", "supplier_support_recording")):
                self._distribute_supplier_support()

        if not self.env.context.get("approval_flow") and not self.env.context.get("skip_validation"):
            # self._check_required_project_fields()
            self._check_required_product_lines()

        if not self.env.context.get("approval_flow") and not self.env.context.get("skip_auto_submit"):
            for rec in self:
                if (
                        rec.state == "draft"
                        and rec.assigned_id
                        and rec.assigned_id.quotation_auto_approval
                        and rec._is_quotation_approval_required()
                        and rec.line_ids.filtered(lambda l: not l.display_type)
                ):
                    rec.state = "approved"
        if vals.get("attachment_ids"):
            rec.attachment_ids.write({"public": True})

        return res

    def _log_audit(self, title, notes):
        for rec in self:
            self.env["crm.commercial.quotation.audit"].create(
                {
                    "quotation_id": rec.id,
                    "user_id": self.env.user.id,
                    "title": title,
                    "notes": notes,
                    "state": rec.state,
                }
            )

    @api.constrains(
        "line_ids",
        "line_ids.sale_price",
        "line_ids.unit_cost",
        "line_ids.discount_percent",
        "line_ids.display_type",
    )
    def _check_sales_price_below_cost(self):
        for rec in self:
            below_cost_items = []
            for line in rec.line_ids.filtered(lambda l: not l.display_type):
                effective_price = line.sale_price * (
                        1.0 - (line.discount_percent / 100.0)
                )
                if line.unit_cost > 0 and effective_price < line.unit_cost:
                    below_cost_items.append(
                        f"{line.product_id.display_name} (Price: {effective_price:.2f}, Cost: {line.unit_cost:.2f})"
                    )
            if below_cost_items:
                raise ValidationError(
                    _(
                        "Cost Validation Failed! Sales price after discount cannot be less than unit cost for items:\n- "
                    )
                    + "\n- ".join(below_cost_items)
                )

    @api.onchange("line_ids")
    def _onchange_line_ids_smc(self):
        self._onchange_salesman_commission_percent()

    @api.onchange("salesman_commission_percent")
    def _onchange_salesman_commission_percent(self):
        for rec in self:
            for line in rec.line_ids.filtered(lambda l: not l.display_type):
                new_smc = round(
                    (line.qty or 0.0)
                    * (line.sale_price or 0.0)
                    * (rec.salesman_commission_percent or 0.0)
                    / 100.0,
                    2,
                )
                if round(line.smc or 0.0, 2) != new_smc:
                    line.smc = new_smc

    @api.onchange("line_ids")
    def _onchange_line_ids_dsi(self):
        self._distribute_dsi()

    @api.onchange("dsi_type", "dsi_percent")
    def _onchange_dsi_mode_and_percent(self):
        for rec in self:
            if rec.dsi_type in ("zero", "original"):
                rec.dsi_percent = 0.0
            rec._distribute_dsi()

    def _distribute_dsi(self):
        for rec in self:
            product_lines = rec.line_ids.filtered(lambda l: not l.display_type)
            if not product_lines:
                continue

            total_selling = sum((l.qty or 0.0) * (l.sale_price or 0.0) for l in product_lines)

            if rec.dsi_type == "zero":
                rec.dsi_percent = 0.0
                for line in product_lines:
                    if line.dsi != 0.0:
                        line.dsi = 0.0
            elif rec.dsi_type == "original":
                rec.dsi_percent = 0.0
                for line in product_lines:
                    new_dsi = round(
                        ((line.product_id.dsi_amount or 0.0) if line.product_id else 0.0)
                        * (line.qty or 0.0),
                        2,
                    )
                    if round(line.dsi or 0.0, 2) != new_dsi:
                        line.dsi = new_dsi
            else:
                total_dsi = total_selling * ((rec.dsi_percent or 0.0) / 100.0)

                if not total_selling or not total_dsi:
                    for line in product_lines:
                        if line.dsi != 0.0:
                            line.dsi = 0.0
                else:
                    allocated = 0.0
                    for line in product_lines[:-1]:
                        line_selling = (line.qty or 0.0) * (line.sale_price or 0.0)
                        new_dsi = round((total_dsi / total_selling) * line_selling, 2)
                        if round(line.dsi or 0.0, 2) != new_dsi:
                            line.dsi = new_dsi
                        allocated += new_dsi
                    last_dsi = round(total_dsi - allocated, 2)
                    if round(product_lines[-1].dsi or 0.0, 2) != last_dsi:
                        product_lines[-1].dsi = last_dsi

    @api.onchange("line_ids")
    def _onchange_line_ids_support(self):
        self._distribute_supplier_support()

    @api.onchange("supplier_support_recording")
    def _onchange_supplier_support_recording(self):
        self._distribute_supplier_support()

    def _distribute_supplier_support(self):
        for rec in self:
            lines = rec.line_ids.filtered(lambda l: not l.display_type)
            if not lines:
                continue
            total_amount = sum((l.qty or 0.0) * (l.sale_price or 0.0) for l in lines)
            if not total_amount:
                for l in lines:
                    if l.special_support:
                        l.special_support = 0.0
                continue
            allocated = 0.0
            for l in lines[:-1]:
                line_amount = (l.qty or 0.0) * (l.sale_price or 0.0)
                value = round(
                    (rec.supplier_support_recording or 0.0) * line_amount / total_amount, 2
                )
                if round(l.special_support or 0.0, 2) != value:
                    l.special_support = value
                allocated += value
            last_val = round((rec.supplier_support_recording or 0.0) - allocated, 2)
            if round(lines[-1].special_support or 0.0, 2) != last_val:
                lines[-1].special_support = last_val

    @api.depends(
        "line_ids",
        "line_ids.amount",
        "line_ids.qty",
        "line_ids.sale_price",
        "line_ids.unit_cost",
        "line_ids.vat_amount",
        "line_ids.display_type",
        "line_ids.product_id",
        "line_ids.product_id.dsi_amount",
        "line_ids.dsi",
        "supplier_support_recording",
        "dsi_type",
        "dsi_percent",
        "salesman_commission_percent",
        "promotion_percent",
    )
    def _compute_costing_summary(self):
        for rec in self:
            product_lines = rec.line_ids.filtered(lambda l: not l.display_type)
            a = sum((line.qty or 0.0) * (line.sale_price or 0.0) for line in product_lines)
            b = sum((line.qty or 0.0) * (line.unit_cost or 0.0) for line in product_lines)
            s = rec.supplier_support_recording or 0.0
            if rec.dsi_type == "zero":
                c = 0.0
            else:
                c = sum((line.dsi or 0.0) for line in product_lines)
            d = a * ((rec.salesman_commission_percent or 0.0) / 100.0)  # old logic
            e = a * ((rec.promotion_percent or 0.0) / 100.0)
            # 20261030 As Per Mr.Raju sir instruction S - special price support (special price support - net price)
            x = a + e - c - d - s
            gm = x - (b - s)
            # Per formula sheet: Gross Margin (%) = ((X - B - S)) / X
            gm_pct = ((x - b - s) / x * 100.0) if x else 0.0

            vat = 0.0
            tot = 0.0
            for line in product_lines:
                if line.amount or line.vat_amount:
                    vat += line.vat_amount or 0.0
                    tot += line.amount or 0.0
                else:
                    disc = (line.discount_percent or 0.0) / 100.0
                    vat_pct = (line.vat_percent or 15.0) / 100.0
                    subtotal = (line.qty or 0.0) * (line.sale_price or 0.0) * (1.0 - disc)
                    line_vat = subtotal * vat_pct
                    vat += line_vat
                    tot += subtotal + line_vat

            rec.total_selling_price = a
            rec.total_cost = b
            rec.total_supplier_support = s
            rec.total_dsi = c
            rec.total_smc = d
            rec.total_promo = e
            rec.net_price = x
            rec.gross_margin = gm
            rec.gross_margin_percent = gm_pct
            rec.total_vat = vat
            rec.total_amount = tot
            rec.total_project_value = tot

    # @api.depends(
    #     "line_ids",
    #     "line_ids.amount",
    #     "line_ids.unit_cost",
    #     "supplier_support_recording",
    #     "dsi_percent",
    #     "salesman_commission_percent",
    #     "promotion_percent",
    #     "line_ids.display_type",
    # )
    # def _compute_costing_summary(self):
    #     for rec in self:
    #         product_lines = rec.line_ids.filtered(lambda l: not l.display_type)
    #         a = sum(line.qty * line.sale_price for line in product_lines)
    #         b = sum(line.qty * line.unit_cost for line in product_lines)
    #         s = rec.supplier_support_recording
    #         c = a * (rec.dsi_percent / 100.0) if rec.dsi_type != "zero" else 0.0
    #         d = a * (rec.salesman_commission_percent / 100.0)
    #         e = a * (rec.promotion_percent / 100.0)
    #         x = a + e - c - d
    #         gm = x - (b - s)
    #         gm_pct = (gm / x * 100.0) if x else 0.0
    #         vat = sum(line.vat_amount for line in product_lines)
    #         tot = sum(line.amount for line in product_lines)
    #
    #         rec.total_selling_price = a
    #         rec.total_cost = b
    #         rec.total_supplier_support = s
    #         rec.total_dsi = c
    #         rec.total_smc = d
    #         rec.total_promo = e
    #         rec.net_price = x
    #         rec.gross_margin = gm
    #         rec.gross_margin_percent = gm_pct
    #         rec.total_vat = vat
    #         rec.total_amount = tot
    #         rec.total_project_value = tot
    #         # print("+++11111111111111111",self.total_amount,self.supplier_support_recording)
    #         # if (rec.supplier_support_recording):
    #         #     total = line.sale_price
    #         #     self.total_amount = (self.supplier_support_recording / total) * self.qty
    #         #     print("++++++++++++++++++++++++",total)
    #         #     print("!!!!!!!!!!!!!!!!!!",self.total_amount)
    #         # vat=self.total_vat
    #         # self.total_vat = (self.supplier_support_recording * vat) / 100
    #         # total_selling=self.total_selling_price
    #         # self.total_selling_price = (self.supplier_support_recording * total_selling) / 100

    @api.depends("total_project_value", "delivered_value")
    def _compute_balance_value(self):
        for rec in self:
            rec.balance_value = rec.total_project_value - rec.delivered_value

    def action_recalculate(self):
        for rec in self:
            if rec.dsi_type in ("zero", "original"):
                rec.dsi_percent = 0.0
            for line in rec.line_ids:
                line._compute_pricing()
                line._compute_smc()
            rec._distribute_supplier_support()
            rec._onchange_salesman_commission_percent()
            rec._distribute_dsi()
            rec._compute_costing_summary()
            # if (
            #         rec.state == "draft"
            #         and rec._is_quotation_approval_required()
            #         and rec.line_ids.filtered(lambda l: not l.display_type)
            #         and not self.env.context.get("skip_auto_submit")
            #         and not self.env.context.get("approval_flow")
            # ):
            #     rec.with_context(approval_flow=True).action_submit_for_approval()

    def action_refresh_cost(self):
        for rec in self:
            for line in rec.line_ids:
                if line.product_id:
                    line.unit_cost = line.product_id.standard_price
                    line.sale_price = line.product_id.lst_price
            rec.action_recalculate()

    # -------------------------------------------------------------------------
    # PDF Report Helper Methods added by Ramesh 16-10-2026
    # -------------------------------------------------------------------------
    def _get_pdf_payment_terms(self):
        """Return payment terms from the quotation tab or enabled product categories."""
        self.ensure_one()

        # Prefer payment terms entered directly on the quotation.
        if self.payment_terms_tab and self.payment_terms_tab.strip():
            return self.payment_terms_tab

        # Otherwise, find payment terms from the product category hierarchy.
        for line in self.line_ids:
            cat = line.product_category_id or (
                line.product_id.categ_id if line.product_id else False
            )

            while cat:
                if cat.enable_payment_terms_pdf and cat.payment_terms_content:
                    return cat.payment_terms_content
                cat = cat.parent_id

        return False

    def _get_pdf_warranty_terms(self):
        """Return warranty terms from the quotation tab or enabled product categories."""
        self.ensure_one()

        # Prefer warranty terms entered directly on the quotation.
        if self.warranty_terms_tab and self.warranty_terms_tab.strip():
            return self.warranty_terms_tab

        # Otherwise, find warranty terms from the product category hierarchy.
        for line in self.line_ids:
            cat = line.product_category_id or (
                line.product_id.categ_id if line.product_id else False
            )

            while cat:
                if cat.enable_warranty_terms_pdf and cat.warranty_terms_content:
                    return cat.warranty_terms_content
                cat = cat.parent_id

        return False

    def _get_pdf_category_details(self):
        """Returns structured details of categories used on lines for PDF rendering."""
        self.ensure_one()
        cat_map = {}
        for line in self.line_ids:
            cat = line.product_category_id or (
                line.product_id.categ_id if line.product_id else False
            )
            while cat:

                if cat.id not in cat_map:
                    p_terms = (
                        cat.payment_terms_content
                        if cat.enable_payment_terms_pdf
                        else False
                    )
                    w_terms = (
                        cat.warranty_terms_content
                        if cat.enable_warranty_terms_pdf
                        else False
                    )
                    s_features = (
                        cat.salient_features_content
                        if cat.enable_salient_features_pdf
                        else False
                    )
                    if p_terms or w_terms or s_features:
                        cat_map[cat.id] = {
                            "id": cat.id,
                            "category": cat,
                            "name": cat.name,
                            "payment_terms": p_terms,
                            "warranty_terms": w_terms,
                            "salient_features": s_features,
                        }

                if cat.id not in cat_map and (
                        cat.payment_terms_content
                        or cat.warranty_terms_content
                        or cat.salient_features_content
                ):
                    cat_map[cat.id] = {
                        "id": cat.id,
                        "category": cat,
                        "name": cat.name,
                        "payment_terms": cat.payment_terms_content,
                        "warranty_terms": cat.warranty_terms_content,
                        "salient_features": cat.salient_features_content,
                    }
                cat = cat.parent_id
        return list(cat_map.values())

    def _pdf_has_content(self, content):
        """Check if an HTML field has meaningful visible content (not just empty tags)."""
        if not content:
            return False
        content_str = str(content)
        if "<img" in content_str:
            return True
        cleaned = re.sub(r"<[^>]*>", "", content_str)
        cleaned = cleaned.replace("&nbsp;", " ").replace("\xa0", " ").strip()
        return bool(cleaned)

    def _pdf_needs_heading(self, content, term_type):
        """Determine if a heading is needed above the term content."""
        if not content:
            return False
        text = re.sub(r"<[^>]*>", "", str(content)).strip().lower()
        if term_type == "payment":
            return "payment" not in text[:50]
        elif term_type == "warranty":
            return "warranty" not in text[:50]
        return True

    def _get_pdf_feature_sections(self):
        """Return sections of features and highlights based on categories in lines."""
        self.ensure_one()
        sections = []
        seen_cats = set()

        for line in self.line_ids:
            cat = line.product_category_id or (
                line.product_id.categ_id if line.product_id else False
            )
            while cat:
                if (
                        cat.id not in seen_cats
                        and cat.enable_salient_features_pdf
                        and cat.salient_features_content
                        and self._pdf_has_content(cat.salient_features_content)
                ):
                    seen_cats.add(cat.id)
                    sections.append({
                        "name": cat.name or "",
                        "content": cat.salient_features_content,
                    })
                cat = cat.parent_id

        # Fallback to salient_features_tab if no category features were found
        if not sections and self.salient_features_tab and self._pdf_has_content(self.salient_features_tab):
            sections.append({
                "name": "",
                "content": self.salient_features_tab,
            })

        return sections

    def _pdf_keep_headings(self, content):
        """Format HTML content for PDF rendering and prevent orphaned headings."""
        if not content:
            return Markup("")
        html = re.sub(
            r'(<h[1-6][^>]*>.*?</h[1-6]>)',
            r'<div class="o_keep">\1</div>',
            str(content),
            flags=re.DOTALL | re.IGNORECASE,
        )
        return Markup(html)

    def action_open_import_material_list(self):
        return {
            "type": "ir.actions.act_window",
            "name": "Import Material List",
            "res_model": "crm.commercial.import.material.list.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_quotation_id": self.id},
        }

    def action_copy_quotation(self):
        self.ensure_one()
        line_commands = []
        for line in self.line_ids:
            line_commands.append(
                (
                    0,
                    0,
                    {
                        "product_group_id": (
                            line.product_group_id.id if line.product_group_id else False
                        ),
                        "product_category_ids": (
                            line.product_category_ids.id
                            if line.product_category_ids
                            else False
                        ),
                        "sale_type_id": (
                            line.sale_type_id.id if line.sale_type_id else False
                        ),
                        "product_id": line.product_id.id if line.product_id else False,
                        "qty": line.qty,
                        "unit_cost": line.unit_cost,
                        "sale_price": line.sale_price,
                        "discount_percent": line.discount_percent,
                        "special_support": line.special_support,
                        "vat_percent": line.vat_percent,
                    },
                )
            )

        country_rec = self._default_country_id()

        ctx = dict(self.env.context)
        ctx.update(
            {
                "default_state": "draft",
                "default_quotation_type_id": (
                    self.quotation_type_id.id if self.quotation_type_id else False
                ),
                "default_assigned_id": (
                    self.assigned_id.id if self.assigned_id else False
                ),
                "default_project_category_id": (
                    self.project_category_id.id if self.project_category_id else False
                ),
                "default_product_category_id": (
                    self.product_category_id.id if self.product_category_id else False
                ),
                "default_project_name": self.project_name,
                "default_expected_confirmation_date": self.expected_confirmation_date,
                "default_date": fields.Date.context_today(self),
                "default_expiry_date": self.expiry_date,
                "default_project_expected_closure_date": self.project_expected_closure_date,
                "default_developer": self.developer,
                "default_possibility_percent": self.possibility_percent,
                "default_project_status_id": (
                    self.project_status_id.id if self.project_status_id else False
                ),
                "default_project_detail_status_id": (
                    self.project_detail_status_id.id
                    if self.project_detail_status_id
                    else False
                ),
                "default_consultant_id": (
                    self.consultant_id.id if self.consultant_id else False
                ),
                "default_tag_ids": (
                    [(6, 0, self.tag_ids.ids)] if self.tag_ids else False
                ),
                "default_ignore_for_reporting": self.ignore_for_reporting,
                "default_show_vat_row_wise": self.show_vat_row_wise,
                "default_supplier_support_recording": self.supplier_support_recording,
                "default_dsi_type": self.dsi_type,
                "default_dsi_percent": self.dsi_percent,
                "default_salesman_commission_percent": self.salesman_commission_percent,
                "default_additional_discount_percent": self.additional_discount_percent,
                "default_promotion_percent": self.promotion_percent,
                "default_payment_terms_tab": self.payment_terms_tab,
                "default_warranty_terms_tab": self.warranty_terms_tab,
                "default_salient_features_tab": self.salient_features_tab,
                "default_settings_tab": self.settings_tab,
                "default_line_ids": line_commands,
                "default_warehouse_id": self.warehouse_id.id if self.warehouse_id else self._default_warehouse_id(),
                "default_partner_id": False,
                "default_to_name": False,
                "default_email": False,
                "default_phone": False,
                "default_street": False,
                "default_street2": False,
                "default_city_id": False,
                "default_city": False,
                "default_district": False,
                "default_region_id": self.env.user.crm_commercial_region_id.id or False,
                "default_state_id": False,
                "default_country_id": country_rec.id if country_rec else False,
                "default_zip": False,
            }
        )

        return {
            "type": "ir.actions.act_window",
            "name": _("Commercial Quotation"),
            "res_model": "crm.commercial.quotation",
            "view_mode": "form",
            "target": "current",
            "context": ctx,
        }

    def action_revision(self):
        self.ensure_one()
        self.state = "cancelled"
        self._log_audit(
            "Quotation Revised",
            f"Quotation cancelled due to new revision #{self.revision_number + 1}.",
        )
        revised = self.with_context(skip_auto_submit=True).copy(
            {
                "name": f"{self.name.split('-R')[0]}-R{self.revision_number + 1}",
                "revision_number": self.revision_number + 1,
                "parent_quotation_id": self.id,
                "state": "draft",
                "date": fields.Date.context_today(self),
            }
        )
        return {
            "type": "ir.actions.act_window",
            "name": _("Revised Quotation"),
            "res_model": "crm.commercial.quotation",
            "res_id": revised.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_confirm(self):
        last_so = False
        for rec in self:
            if not self.env.su and (not rec.create_uid or rec.create_uid.id != self.env.uid):
                raise UserError(
                    _("Only the quotation creator (%s) can confirm this quotation.")
                    % (rec.create_uid.name or _("Unknown"))
                )
            if rec.state in ("draft", "waiting", "rejected") and rec.approval_required:
                raise UserError(
                    _("Quotation %s must be approved before it can be confirmed.") % rec.name
                )
            if not rec.partner_id:
                raise ValidationError(_("Customer No is mandatory to confirm quotation."))
            if not (rec.partner_id.ref or "").strip():
                raise ValidationError(
                    _("Please create the customer in the Penygon Application and enter the same customer code here")
                )
            if not rec.expiry_date:
                raise ValidationError(_("Expiry Date is mandatory to confirm quotation."))

            rec.expected_gross_margin = rec.gross_margin_percent
            rec.state = "confirmed"

            # Check if Sale Order already exists
            existing_so = self.env["crm.commercial.sale.order"].search(
                [("quotation_id", "=", rec.id)], limit=1
            )
            if existing_so:
                last_so = existing_so
                continue

            # Create Sale Order with ALL information from quotation screen
            so = self.env["crm.commercial.sale.order"].create(
                {
                    "quotation_id": rec.id,
                    "quotation_no": rec.name,
                    "quotation_type_id": (
                        rec.quotation_type_id.id if rec.quotation_type_id else False
                    ),
                    "partner_id": rec.partner_id.id,
                    "to_name": rec.to_name,
                    "email": rec.email,
                    "phone": rec.phone,
                    # Address fields
                    "street": rec.street,
                    "street2": rec.street2,
                    "city_id": rec.city_id.id if rec.city_id else False,
                    "city": rec.city,
                    "district": rec.district.id if rec.district else False,
                    "region_id": (
                        rec.region_id.id
                        if (rec.region_id and getattr(rec.region_id, '_name', '') == 'res.region')
                        else (
                            rec.city_id.region_id.id
                            if (rec.city_id and getattr(rec.city_id, 'region_id', False) and getattr(
                                rec.city_id.region_id, '_name', '') == 'res.region')
                            else False
                        )
                    ),
                    "state_id": rec.state_id.id if rec.state_id else False,
                    "country_id": rec.country_id.id if rec.country_id else False,
                    "zip": rec.zip,
                    # Header & commercial details
                    "warehouse_id": rec.warehouse_id.id,
                    "work_center_id": rec.work_center_id.id if rec.work_center_id else False,
                    "assigned_id": rec.assigned_id.id,
                    "project_category_id": (
                        rec.project_category_id.id if rec.project_category_id else False
                    ),
                    "project_name": rec.project_name,
                    "consultant_id": (
                        rec.consultant_id.id if rec.consultant_id else False
                    ),
                    "developer": rec.developer,
                    "project_status_id": (
                        rec.project_status_id.id if rec.project_status_id else False
                    ),
                    "project_detail_status_id": (
                        rec.project_detail_status_id.id
                        if rec.project_detail_status_id
                        else False
                    ),
                    "tag_ids": [(6, 0, rec.tag_ids.ids)],
                    "date_order": rec.date or fields.Date.context_today(rec),
                    "expiry_date": rec.expiry_date,
                    "expected_gross_margin": rec.gross_margin_percent,
                    "actual_gross_margin": rec.gross_margin_percent,
                    # Costing totals
                    "total_selling_price": rec.total_selling_price,
                    "total_cost": rec.total_cost,
                    "total_supplier_support": rec.total_supplier_support,
                    "total_dsi": rec.total_dsi,
                    "total_smc": rec.total_smc,
                    "total_promo": rec.total_promo,
                    "net_price": rec.net_price,
                    "total_vat": rec.total_vat,
                    "total_amount": rec.total_amount,
                    # Terms tabs
                    "payment_terms_tab": rec.payment_terms_tab,
                    "warranty_terms_tab": rec.warranty_terms_tab,
                    "salient_features_tab": rec.salient_features_tab,
                    "settings_tab": rec.settings_tab,
                }
            )

            # Create Order Items and Delivery Schedule for each product line
            for line in rec.line_ids.filtered(
                    lambda l: not l.display_type and l.product_id
            ):
                so_line = self.env["crm.commercial.sale.order.line"].create(
                    {
                        "order_id": so.id,
                        "quotation_line_id": line.id,
                        "name": line.name or line.product_id.name,
                        "product_group_id": (
                            line.product_group_id.id if line.product_group_id else False
                        ),
                        "product_category_id": (
                            line.product_category_id.id
                            if line.product_category_id
                            else False
                        ),
                        "product_id": line.product_id.id,
                        "qty": line.qty,
                        "unit_cost": line.unit_cost,
                        "sale_price": line.sale_price,
                        "discount_percent": line.discount_percent,
                        "vat_amount": line.vat_amount,
                        "amount": line.amount,
                    }
                )
                self.env["crm.commercial.delivery.schedule"].create(
                    {
                        "order_id": so.id,
                        "order_line_id": so_line.id,
                        "scheduled_date": rec.date or fields.Date.context_today(rec),
                        "qty_to_deliver": line.qty,
                        "delivered_qty": 0.0,
                        "status": "yet_to_deliver",
                    }
                )

            so._log_audit(
                title="Sale Order Created from Quotation",
                notes=f"Sale Order {so.name} generated from confirmed Quotation {rec.name}. "
                      f"Imported {len(so.line_ids)} item(s) and {len(so.delivery_schedule_ids)} delivery schedule line(s).",
            )

            rec._log_audit(
                "Quotation Confirmed",
                f"Quotation confirmed and Sale Order {so.name} created.",
            )
            last_so = so

        if len(self) == 1 and last_so:
            return self.action_view_sale_order()

    # oct 14 2026
    show_product_category = fields.Boolean(
        string="Show Product Category",
        compute="_compute_show_product_category",
    )

    @api.depends_context("uid")
    def _compute_show_product_category(self):
        value = self._is_show_product_category()
        for record in self:
            record.show_product_category = value

    def action_close_quotation(self):
        for rec in self:
            if rec.state != 'confirmed':
                continue

            rec.write({
                'state': 'closed',
            })
    # show_product_category = fields.Boolean(
    #     string="Show Product Category",
    #     compute="_compute_show_product_category",
    # )

    # @api.depends_context("uid")
    # def _compute_show_product_category(self):
    #     value = (
    #             self.env["ir.config_parameter"]
    #             .sudo()
    #             .get_param(
    #                 "crm_commerical.show_crm_commerical_product_category",
    #                 default="no",
    #             )
    #             .strip()
    #             .lower() == "yes"
    #     )
    #
    #     for record in self:
    #         record.show_product_category = value

    # @api.depends()
    # def _compute_show_product_category(self):
    #     ICP = self.env["ir.config_parameter"].sudo()
    #     show_category = ICP.get_param(
    #         "crm_commercial.show_crm_commerical_product_category",
    #         default="no",
    #     )
    #     value = show_category == "yes"
    #
    #     for record in self:
    #         record.show_product_category = value

    # @api.depends("creation_date", "product_category_id")
    # def _compute_crm_product_category_ids(self):
    #     ICP = self.env["ir.config_parameter"].sudo()
    #
    #     show_product_category = ICP.get_param(
    #         "crm_commercial.show_crm_commerical_product_category",
    #     )
    #
    #     configured_category_id = ICP.get_param(
    #         "crm_commercial.crm_product_category_id",
    #         default="",
    #     )
    #
    #     for rec in self:
    #         rec.crm_product_category_ids = False
    #
    #         if show_product_category == "yes" and configured_category_id:
    #             try:
    #                 configured_category_id = int(configured_category_id)
    #             except (ValueError, TypeError):
    #                 configured_category_id = False
    #
    #             configured_category = (
    #                 self.env["product.category"].browse(configured_category_id).exists()
    #                 if configured_category_id
    #                 else self.env["product.category"]
    #             )
    #
    #             root_categories = self.env["product.category"].search(
    #                 [
    #                     ("parent_id", "=", False),
    #                 ]
    #             )
    #
    #             categories = configured_category | root_categories
    #             rec.crm_product_category_ids = [(6, 0, categories.ids)]
    #
    #         else:
    #             mda_category = self.env["product.category"].search(
    #                 [("code", "=", "MDA")],
    #                 limit=1,
    #             )
    #             rec.crm_product_category_ids = [(6, 0, mda_category.ids)]


class CrmCommercialQuotationLine(models.Model):
    _name = "crm.commercial.quotation.line"
    _description = "CRM Commercial Quotation Line"
    _order = "quotation_id, sequence, id"

    quotation_id = fields.Many2one(
        "crm.commercial.quotation", string="Quotation", ondelete="cascade", index=True
    )
    sequence = fields.Integer(string="Sequence", default=10)
    display_type = fields.Selection(
        [("line_section", "Section"), ("line_note", "Note")], default=False
    )
    name = fields.Text(string="Description / Section Name")

    product_group_id = fields.Many2one(
        "product.category",
        string="Product Category",
        related="quotation_id.category_id",
        store=True,
    )
    product_category_id = fields.Many2one(
        "product.category",
        string="Product Group",
    )
    header_products_category_ids = fields.Many2many(
        "product.category",
        related="quotation_id.product_category_ids",
        string="Header Product Categories",
    )
    delivered_qty=fields.Integer(string="Delivered Qty")


    def _resolve_capacity_ids(self, capacity_value, quotation=False):
        """Resolve a product Char capacity (or quotation capacity) to crm.commercial.capacity IDs."""
        Capacity = self.env["crm.commercial.capacity"]
        cap_ids = []
        if capacity_value and isinstance(capacity_value, str):
            tokens = [t.strip() for t in re.split(r"[,/]+", capacity_value) if t.strip()]
            for token in tokens:
                rec = Capacity.search(
                    ["|", ("name", "=ilike", token), ("code", "=ilike", token)],
                    limit=1,
                )
                if rec and rec.id not in cap_ids:
                    cap_ids.append(rec.id)
        if not cap_ids and quotation and quotation.capacity:
            cap_ids = list(quotation.capacity.ids)
        return cap_ids

    def _default_line_capacity(self):
        q_id = self.env.context.get("default_quotation_id")
        if q_id:
            q = self.env["crm.commercial.quotation"].browse(q_id)
            if q.capacity:
                return [(6, 0, q.capacity.ids)]
        return False

    capacity = fields.Many2many(
        "crm.commercial.capacity",
        "crm_commercial_quotation_line_capacity_rel",
        "line_id",
        "capacity_id",
        string="Capacity",
        default=lambda self: self._default_line_capacity(),
    )

    # capacity = fields.Char(string="Capacity", default=lambda self: self._default_line_capacity())
    sale_type_id = fields.Many2one("crm.commercial.sale.type", string="Sale Type")
    product_id = fields.Many2one(
        "product.product",
        string="Part No / Product",
        index=True,
        domain="[('categ_id', 'child_of', product_category_id)] if product_category_id else []",
    )
    # unit_tag = fields.Char(
    #     string="Tag",
    #     related="product_id.unit_tag",
    #     readonly=True,
    # )
    is_warehouse_readonly = fields.Boolean(
        compute="_compute_readonly_fields",
    )
    is_description_readonly = fields.Boolean(
        compute="_compute_readonly_fields",
    )
    is_terms_readonly = fields.Boolean(
        compute="_compute_readonly_fields",
    )
    is_default_discount_readonly = fields.Boolean(
        compute="_compute_readonly_fields",
    )
    is_sales_price_readonly = fields.Boolean(
        compute="_compute_readonly_fields",
    )

    @api.depends("quotation_id.state", "quotation_id.name")
    @api.depends_context("uid")
    def _compute_readonly_fields(self):
        user = self.env.user

        allow_edit = user.allow_edit_quotation
        allow_edit_desc = user.allow_edit_quotation_desc
        allow_edit_terms = user.allow_edit_terms_features
        allow_edit_discount = user.allow_edit_default_discount
        allow_edit_sales_price = user.allow_edit_sale_price

        for line in self:
            quotation = line.quotation_id
            if quotation and quotation.state in QUOTATION_LOCKED_STATES:
                line.is_warehouse_readonly = True
                line.is_description_readonly = True
                line.is_terms_readonly = True
                line.is_default_discount_readonly = True
                line.is_sales_price_readonly = True
            else:
                is_draft_or_new = not quotation or (
                        quotation.state == "draft" or quotation.name == "New"
                )
                warehouse_ro = False if is_draft_or_new else not allow_edit
                line.is_warehouse_readonly = warehouse_ro
                # Section/note rows only have `name`, so allow typing them when lines are editable.
                line.is_description_readonly = (
                    warehouse_ro if line.display_type else not allow_edit_desc
                )
                line.is_terms_readonly = not allow_edit_terms
                line.is_default_discount_readonly = not allow_edit_discount
                line.is_sales_price_readonly = not allow_edit_sales_price

    qty = fields.Float(string="Qty", default=1.0)
    stock_qty = fields.Float(
        string="Stock", compute="_compute_stock_qty", readonly=True
    )

    unit_cost = fields.Float(string="Unit Cost")
    sale_price = fields.Float(string="Sale Price")
    discount_percent = fields.Float(string="Discount %", default=0.0)
    special_support = fields.Float(string="Spl Spt", default=0.0)

    dsi_amount = fields.Float(
        string="DSI Amount",
        related="product_id.dsi_amount",
        readonly=True,
    )
    # dsi = fields.Float(string="DSI", related="quotation_id.dsi_percent", readonly=True)
    dsi = fields.Float(string="DSI", default=0.0)

    @api.onchange("qty", "product_id", "sale_price", "unit_cost")
    def _onchange_dsi_line_values(self):
        for line in self:
            if line.quotation_id:
                if line.quotation_id.dsi_type == "original" and not line.display_type:
                    line.dsi = round(
                        ((line.product_id.dsi_amount or 0.0) if line.product_id else 0.0)
                        * (line.qty or 0.0),
                        2,
                    )
                line.quotation_id._distribute_dsi()

    # smc = fields.Float(
    #     string="SMC", related="quotation_id.salesman_commission_percent", readonly=True
    # )
    smc = fields.Float(string="SMC", compute="_compute_smc", store=True)

    @api.depends(
        "qty",
        "sale_price",
        "display_type",
        "quotation_id.salesman_commission_percent",
    )
    def _compute_smc(self):
        for line in self:
            quotation = line.quotation_id
            if line.display_type or not quotation:
                line.smc = 0.0
            else:
                line.smc = round(
                    (line.qty or 0.0)
                    * (line.sale_price or 0.0)
                    * (quotation.salesman_commission_percent or 0.0)
                    / 100.0,
                    2,
                )

    vat_percent = fields.Float(string="VAT %", default=15.0)
    vat_amount = fields.Float(string="VAT", compute="_compute_pricing", store=True)
    amount = fields.Float(string="Amount", compute="_compute_pricing", store=True)

    # show_product_category = fields.Boolean(
    #     related="quotation_id.show_product_category",
    #     store=False,
    # )
    # show_crm_commerical_product_category = fields.Boolean(
    #     compute="_compute_show_product_category",
    # )
    #
    # @api.depends()
    # def _compute_show_product_category(self):
    #     value = self.env["ir.config_parameter"].sudo().get_param(
    #         "crm_commercial.show_crm_commerical_product_category",
    #         default="False",
    #     )
    #
    #     show_category = value.lower() in ("true", "1")
    #
    #     for record in self:
    #         record.show_crm_commerical_product_category = show_category

    @api.onchange("product_group_id")
    def _onchange_product_group_id(self):
        """Reset product_category_id if product_group_id is cleared or changed."""
        if not self.product_group_id:
            self.product_category_id = False
        elif self.product_category_id:
            cat = self.product_category_id
            is_child = False
            while cat:
                if cat.id == self.product_group_id.id:
                    is_child = True
                    break
                cat = cat.parent_id
            if not is_child:
                self.product_category_id = False

    def _get_linked_product_for(self, product):
        if not product:
            return False
        rec = self.env["crm.commercial.linked.product"].search(
            [
                ("source_product_id", "=", product.id),
                ("status", "=", "active"),
                ("active", "=", True),
            ],
            limit=1,
        )
        if rec and rec.linked_product_id:
            return rec.linked_product_id
        rec2 = self.env["crm.commercial.linked.product"].search(
            [
                ("linked_product_id", "=", product.id),
                ("status", "=", "active"),
                ("active", "=", True),
            ],
            limit=1,
        )
        if rec2 and rec2.source_product_id:
            return rec2.source_product_id
        return False

    @api.onchange("product_id")
    def _onchange_product_id(self):
        if not self.product_id:
            return

        self.name = self.product_id.name
        self.unit_cost = self.product_id.standard_price
        self.sale_price = self.product_id.lst_price
        if not self.capacity:
            cap_ids = self._resolve_capacity_ids(
                self.product_id.capacity,
                self.quotation_id,
            )
            if cap_ids:
                self.capacity = [(6, 0, cap_ids)]
        self._onchange_dsi_line_values()

        prod_cat = (
                getattr(self.product_id, "product_group_id", False)
                or getattr(self.product_id, "product_category_ids", False)
                or self.product_id.categ_id
        )

        category_rec = False
        group_rec = False

        if prod_cat:
            cat = prod_cat
            while cat:

                if cat.use_for_crm_commercial:
                    if cat.parent_id and not category_rec:
                        category_rec = cat
                    if not cat.parent_id and not group_rec:
                        group_rec = cat
                if self.quotation_id:
                    if (

                            cat.payment_terms_content
                            and not self.quotation_id.payment_terms_tab and

                            cat.enable_payment_terms_pdf
                            and cat.payment_terms_content
                            and not self.quotation_id.payment_terms_tab
                    ):
                        self.quotation_id.payment_terms_tab = cat.payment_terms_content
                    if (
                            cat.enable_warranty_terms_pdf
                            and cat.warranty_terms_content
                            and not self.quotation_id.warranty_terms_tab and cat.payment_terms_content
                            and not self.quotation_id.payment_terms_tab
                    ):
                        self.quotation_id.payment_terms_tab = cat.payment_terms_content
                    if (
                            cat.warranty_terms_content
                            and not self.quotation_id.warranty_terms_tab
                    ):
                        self.quotation_id.warranty_terms_tab = (
                            cat.warranty_terms_content
                        )
                    if (

                            cat.salient_features_content
                            and not self.quotation_id.salient_features_tab and

                            cat.enable_salient_features_pdf
                            and cat.salient_features_content
                            and not self.quotation_id.salient_features_tab and
                            cat.salient_features_content
                            and not self.quotation_id.salient_features_tab

                    ):
                        self.quotation_id.salient_features_tab = (
                            cat.salient_features_content
                        )

                cat = cat.parent_id

        if (
                not category_rec
                and prod_cat
                and prod_cat.use_for_crm_commercial
        ):
            category_rec = prod_cat

        if not group_rec and category_rec and category_rec.parent_id:
            c = category_rec
            while c.parent_id:
                c = c.parent_id
            group_rec = c

        if category_rec:
            self.product_category_id = category_rec.id

            if category_rec.default_discount_percent:
                self.discount_percent = (
                    category_rec.default_discount_percent
                )

        if group_rec:
            self.product_group_id = group_rec.id

        # Update quotation terms using all current product lines.
        if self.quotation_id:
            self._update_quotation_category_terms()

        # Auto-add linked product if active.
        if (
                self.quotation_id
                and not self.env.context.get("skip_linked_product_addition")
        ):
            linked_prod = self._get_linked_product_for(self.product_id)

            if linked_prod:
                already_exists = self.quotation_id.line_ids.filtered(
                    lambda l: l.product_id.id == linked_prod.id
                )

                if not already_exists:
                    l_prod_cat = (
                            getattr(linked_prod, "product_group_id", False)
                            or getattr(linked_prod, "product_category_id", False)
                            or linked_prod.categ_id
                    )

                    l_cat_rec = False
                    l_grp_rec = False

                    if l_prod_cat:
                        c = l_prod_cat
                        while c:
                            if c.use_for_crm_commercial:
                                if c.parent_id and not l_cat_rec:
                                    l_cat_rec = c
                                if not c.parent_id and not l_grp_rec:
                                    l_grp_rec = c
                            c = c.parent_id

                    if (
                            not l_cat_rec
                            and l_prod_cat
                            and l_prod_cat.use_for_crm_commercial
                    ):
                        l_cat_rec = l_prod_cat

                    if (
                            not l_grp_rec
                            and l_cat_rec
                            and l_cat_rec.parent_id
                    ):
                        c = l_cat_rec
                        while c.parent_id:
                            c = c.parent_id
                        l_grp_rec = c

                    l_disc = (
                        l_cat_rec.default_discount_percent
                        if l_cat_rec
                           and l_cat_rec.default_discount_percent
                        else 0.0
                    )

                    line_vals = {
                        "quotation_id": (
                                self.quotation_id._origin.id
                                or self.quotation_id.id
                        ),
                        "product_group_id": (
                            l_grp_rec.id if l_grp_rec else False
                        ),
                        # "product_category_ids": (
                        #     l_cat_rec.id if l_cat_rec else False
                        # ),
                        "product_id": linked_prod.id,
                        "qty": self.qty or 1.0,
                        "unit_cost": linked_prod.standard_price,
                        "sale_price": linked_prod.lst_price,
                        "discount_percent": l_disc,
                    }

                    if self.quotation_id._origin.id:
                        self.env[
                            "crm.commercial.quotation.line"
                        ].with_context(
                            skip_linked_product_addition=True
                        ).create(line_vals)
                    else:
                        self.quotation_id.line_ids = [
                            (0, 0, line_vals)
                        ]

                    # Recompute terms after adding the linked product.
                    self._update_quotation_category_terms()

    def _update_quotation_category_terms(self):
        """Combine terms from all quotation lines, including the current onchange line."""

        for line in self:
            quotation = line.quotation_id
            if not quotation:
                continue

            # Include all existing lines plus the current unsaved line.
            quotation_lines = quotation.line_ids | line

            categories = self.env["product.category"]

            for quotation_line in quotation_lines:
                product = quotation_line.product_id

                category = (
                        quotation_line.product_category_id
                        or quotation_line.product_group_id
                        or (
                            getattr(product, "product_group_id", False)
                            if product else False
                        )
                        or (
                            getattr(product, "product_category_id", False)
                            if product else False
                        )
                        or (product.categ_id if product else False)
                )

                while category:
                    if category not in categories:
                        categories |= category
                    category = category.parent_id

            payment_terms = []
            warranty_terms = []
            salient_features = []

            for category in categories:
                if (
                        category.payment_terms_content
                        and category.payment_terms_content not in payment_terms
                ):
                    payment_terms.append(category.payment_terms_content)

                if (
                        category.warranty_terms_content
                        and category.warranty_terms_content not in warranty_terms
                ):
                    warranty_terms.append(category.warranty_terms_content)

                if (
                        category.salient_features_content
                        and category.salient_features_content not in salient_features
                ):
                    salient_features.append(category.salient_features_content)

            quotation.payment_terms_tab = "\n".join(payment_terms)
            quotation.warranty_terms_tab = "\n".join(warranty_terms)
            quotation.salient_features_tab = "\n".join(salient_features)

    @api.onchange("product_category_id")
    def _onchange_product_category_id_terms(self):
        """When Product Category is selected on a grid line, auto-populate terms in quotation tabs and default discount if empty."""
        cat = self.product_category_id
        if cat:
            if cat.default_discount_percent and not self.discount_percent:
                self.discount_percent = cat.default_discount_percent
            while cat:
                if self.quotation_id:
                    if cat.payment_terms_content:
                        self.quotation_id.payment_terms_tab = cat.payment_terms_content
                    if cat.warranty_terms_content:
                        self.quotation_id.warranty_terms_tab = (
                            cat.warranty_terms_content
                        )
                    if cat.salient_features_content:
                        self.quotation_id.salient_features_tab = (
                            cat.salient_features_content
                        )
                cat = cat.parent_id

    def _get_effective_discount_limit(self):
        """Return max allowed discount % for the current user without blocking the category default."""
        self.ensure_one()
        user_limit = self.env.user.discount_limit_percent or 0.0
        categ_limit = (
            self.product_category_id.default_discount_percent
            if self.product_category_id
            else 0.0
        )
        if user_limit > 0 and categ_limit > 0:
            return max(user_limit, categ_limit)
        return user_limit if user_limit > 0 else categ_limit

    @api.onchange("discount_percent")
    def _onchange_discount_percent_limit(self):
        for line in self:
            if line.display_type:
                continue
            entered_disc = line.discount_percent or 0.0
            if entered_disc < 0 or entered_disc > 100:
                return {
                    "warning": {
                        "title": _("Invalid Discount %"),
                        "message": _(
                            "Discount %% must be between 0%% and 100%%. You entered %s%%."
                        )
                        % entered_disc,
                    }
                }
            limit = line._get_effective_discount_limit()
            if limit > 0 and entered_disc > limit:
                user_limit = self.env.user.discount_limit_percent or 0.0
                if user_limit > 0 and limit == user_limit:
                    return {
                        "warning": {
                            "title": _("User Discount Limit Exceeded"),
                            "message": _(
                                "Your maximum discount limit is %s%%. You entered %s%%."
                            )
                            % (limit, entered_disc),
                        }
                    }
                return {
                    "warning": {
                        "title": _("Category Discount Limit Exceeded"),
                        "message": _(
                            "Product Category (%s) discount limit is %s%%. You entered %s%%."
                        )
                        % (
                            line.product_category_id.name if line.product_category_id else "",
                            limit,
                            entered_disc,
                        ),
                    }
                }

    @api.constrains("discount_percent", "product_category_id", "display_type")
    def _check_discount_limit(self):
        for line in self:
            if line.display_type:
                continue
            entered_disc = line.discount_percent or 0.0
            if entered_disc < 0 or entered_disc > 100:
                raise ValidationError(
                    _("Discount %% must be between 0%% and 100%%. You entered %s%%.")
                    % entered_disc
                )
            limit = line._get_effective_discount_limit()
            if limit > 0 and entered_disc > limit:
                user_limit = self.env.user.discount_limit_percent or 0.0
                if user_limit > 0 and limit == user_limit:
                    raise ValidationError(
                        _("Your Discount Limit is %s%%. You entered %s%%.")
                        % (limit, entered_disc)
                    )
                raise ValidationError(
                    _("Product Category (%s) Discount Limit is %s%%. You entered %s%%.")
                    % (
                        line.product_category_id.name if line.product_category_id else "",
                        limit,
                        entered_disc,
                    )
                )

    @api.depends("product_id", "quotation_id.warehouse_id")
    def _compute_stock_qty(self):
        for line in self:
            if line.product_id and line.quotation_id.warehouse_id:
                line.stock_qty = line.product_id.with_context(
                    warehouse=line.quotation_id.warehouse_id.id
                ).qty_available
            elif line.product_id:
                line.stock_qty = line.product_id.qty_available
            else:
                line.stock_qty = 0.0

    @api.depends("qty", "sale_price", "discount_percent", "vat_percent", "display_type")
    def _compute_pricing(self):
        for line in self:
            if line.display_type:
                line.vat_amount = 0.0
                line.amount = 0.0
                continue
            discounted_unit_price = line.sale_price * (
                    1.0 - (line.discount_percent / 100.0)
            )
            subtotal = line.qty * discounted_unit_price
            vat = subtotal * (line.vat_percent / 100.0)
            line.vat_amount = vat
            line.amount = subtotal + vat

    def _add_linked_product_line(self):
        for line in self:
            if not line.quotation_id or not line.product_id:
                continue
            if self.env.context.get("skip_linked_product_addition"):
                continue
            linked_prod = self._get_linked_product_for(line.product_id)
            if linked_prod:
                already_exists = line.quotation_id.line_ids.filtered(
                    lambda l: l.product_id.id == linked_prod.id
                )
                if not already_exists:
                    prod_cat = (
                            getattr(linked_prod, "product_group_id", False)
                            or getattr(linked_prod, "product_category_id", False)
                            or linked_prod.categ_id
                    )
                    category_rec = False
                    group_rec = False
                    if prod_cat:
                        cat = prod_cat
                        while cat:
                            if cat.use_for_crm_commercial:
                                if cat.parent_id and not category_rec:
                                    category_rec = cat
                                if not cat.parent_id and not group_rec:
                                    group_rec = cat
                            cat = cat.parent_id
                    if (
                            not category_rec
                            and prod_cat
                            and prod_cat.use_for_crm_commercial
                    ):
                        category_rec = prod_cat
                    if not group_rec and category_rec and category_rec.parent_id:
                        c = category_rec
                        while c.parent_id:
                            c = c.parent_id
                        group_rec = c
                    line_discount = (
                        category_rec.default_discount_percent
                        if category_rec and category_rec.default_discount_percent
                        else 0.0
                    )

                    self.with_context(skip_linked_product_addition=True).create(
                        {
                            "quotation_id": line.quotation_id.id,
                            "product_group_id": group_rec.id if group_rec else False,
                            "product_category_id": (
                                category_rec.id if category_rec else False
                            ),
                            "product_id": linked_prod.id,
                            "qty": line.qty or 1.0,
                            "unit_cost": linked_prod.standard_price,
                            "sale_price": linked_prod.lst_price,
                            "discount_percent": line_discount,
                        }
                    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("display_type"):
                prod = False
                if vals.get("product_id"):
                    prod = self.env["product.product"].browse(vals["product_id"])
                    if prod.exists():
                        if not vals.get("name"):
                            vals["name"] = prod.name
                        if "sale_price" not in vals:
                            vals["sale_price"] = prod.lst_price
                if not vals.get("capacity"):
                    quotation = (
                        self.env["crm.commercial.quotation"].browse(vals["quotation_id"])
                        if vals.get("quotation_id")
                        else False
                    )
                    cap_ids = self._resolve_capacity_ids(
                        prod.capacity if prod and prod.exists() else False,
                        quotation,
                    )
                    if cap_ids:
                        vals["capacity"] = [(6, 0, cap_ids)]
        records = super(CrmCommercialQuotationLine, self).create(vals_list)
        if not self.env.context.get("skip_linked_product_addition"):
            records._add_linked_product_line()
        if not self.env.context.get("skip_distribute_dsi"):
            for quotation in records.mapped("quotation_id"):
                quotation.with_context(skip_distribute_dsi=True)._distribute_dsi()
        return records

    def write(self, vals):
        if "product_id" in vals and vals.get("product_id") and "name" not in vals and not vals.get("display_type"):
            prod = self.env["product.product"].browse(vals["product_id"])
            if prod.exists():
                vals["name"] = prod.name
        res = super(CrmCommercialQuotationLine, self).write(vals)
        if not self.env.context.get("skip_distribute_dsi"):
            if any(k in vals for k in ("qty", "sale_price", "product_id", "display_type")):
                for quotation in self.mapped("quotation_id"):
                    quotation.with_context(skip_distribute_dsi=True)._distribute_dsi()
        return res

    def unlink(self):
        if not self.env.su and not self.env.context.get("skip_edit_rights_check"):
            for line in self:
                q = line.quotation_id
                if q and q.state != "cancelled" and q.is_warehouse_readonly:
                    raise UserError(
                        _("You do not have permission to delete lines from this quotation.")
                    )
        quotations = self.mapped("quotation_id")
        res = super(CrmCommercialQuotationLine, self).unlink()
        if not self.env.context.get("skip_distribute_dsi"):
            for quotation in quotations:
                quotation.with_context(skip_distribute_dsi=True)._distribute_dsi()
        return res


class CrmCommercialQuotationAudit(models.Model):
    _name = "crm.commercial.quotation.audit"
    _description = "Quotation Audit Log"
    _order = "create_date desc"

    quotation_id = fields.Many2one(
        "crm.commercial.quotation", string="Quotation", ondelete="cascade", index=True
    )
    user_id = fields.Many2one("res.users", string="User", readonly=True)
    title = fields.Char(string="Title", readonly=True)
    notes = fields.Text(string="Notes / Reason", readonly=True)
    state = fields.Char(string="Status", readonly=True)
