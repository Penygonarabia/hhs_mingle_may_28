# -*- coding: utf-8 -*-
from datetime import datetime
from lxml import etree
from odoo import fields, models, api, _
from odoo.osv import expression
from odoo.exceptions import ValidationError, UserError
import re

LEAD_APPROVAL_SUMMARY = 'Lead approval required'


class CrmCommercialLead(models.Model):
    _name = "crm.commercial.lead"
    _description = "CRM Commercial Lead"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"
    _rec_name = "lead_no"

    @api.model
    def _register_hook(self):
        super()._register_hook()
        try:
            if 'hhs.project.leads.wizard' in self.env:
                self.env['hhs.project.leads.wizard']._ensure_action_and_menu()
        except Exception:
            pass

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
            for node in doc.xpath("//page[@name='dynamic_approval']"):
                node.set("invisible", "1")
            res["arch"] = etree.tostring(doc, encoding="unicode")
        return res

    def action_print_leads_xlsx(self):
        """Return the Excel report action for these leads (all rows, with headings)."""
        return self.env.ref('crm_commercial.action_report_lead_list_xlsx').report_action(self)

    lead_no = fields.Char(
        string="Lead No",
        required=True,
        readonly=True,
        default=lambda self: _("New"),
        copy=False,
        index=True,
    )
    commercial_registration_number=fields.Char(string="CR Number")
    creation_date = fields.Date(
        string="Creation Date",
        default=fields.Date.context_today,
        required=True,
        readonly=True,
    )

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

    @api.depends("city_id", "city_id.def_work_center_id", "warehouse_id", "partner_id")
    def _compute_work_center_id(self):
        for rec in self:
            city_wc = rec._get_city_work_center(rec.city_id)
            if city_wc:
                rec.work_center_id = city_wc
            elif not rec.work_center_id:
                rec.work_center_id = rec._get_work_center()


    @api.model
    def _default_warehouse_id(self):
        return self.env.user.crm_commercial_default_warehouse_id.id or False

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
            my_waiting_dom = [
                ("state", "=", "waiting"),
                "|",
                ("user_ids", "in", [user.id]),
                ("group_ids", "in", user.groups_id.ids),
            ]
            return expression.AND([dom, my_waiting_dom]) if dom else my_waiting_dom
        if user._is_in_crm_approvals(self._get_lead_approvals()):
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
            salesman_dom = [
                "|",
                ("partner_id.user_id", "=", user.id),
                "&",
                ("partner_id", "=", False),
                ("existing_partner_id.user_id", "=", user.id),
            ]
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
    def _apply_lead_search_domain(self, domain):
        """Apply user scope and dropdown-only confirmed lead filtering, skipping ID lookups."""
        is_id_search = any(
            isinstance(term, (list, tuple)) and len(term) >= 3 and term[0] == "id" and term[1] in ("=", "in")
            for term in domain
        )
        if is_id_search:
            return domain
        region_city_dom = self._get_user_region_city_domain()
        if region_city_dom:
            domain = expression.AND([region_city_dom, list(domain)])
        if self.env.context.get("filter_confirmed_leads"):
            confirmed_quotes = self.env["crm.commercial.quotation"].sudo().search([
                ("lead_id", "!=", False),
                ("state", "in", ["confirmed", "partially_delivered", "delivered"]),
            ])
            confirmed_lead_ids = confirmed_quotes.mapped("lead_id").ids
            if confirmed_lead_ids:
                domain = expression.AND([[("id", "not in", confirmed_lead_ids)], list(domain)])
        return domain

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None):
        domain = self._apply_lead_search_domain(domain)
        return super()._search(domain, offset=offset, limit=limit, order=order)

    # 20261121 Gokul Region
    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        domain = self._apply_lead_search_domain(domain)

    # @api.model
    # def _search(self, domain, offset=0, limit=None, order=None):
    #     region_city_dom = self._get_user_region_city_domain()
    #     if region_city_dom:
    #         is_id_search = any(
    #             isinstance(term, (list, tuple)) and len(term) >= 3 and term[0] == "id" and term[1] in ("=", "in")
    #             for term in domain
    #         )
    #         if not is_id_search:
    #             domain = expression.AND([region_city_dom, list(domain)])
    #     if self.env.context.get("filter_confirmed_leads"):
    #         confirmed_quotes = self.env["crm.commercial.quotation"].sudo().search([
    #             ("lead_id", "!=", False),
    #             ("state", "in", ["confirmed", "partially_delivered", "delivered"]),
    #         ])
    #         confirmed_lead_ids = confirmed_quotes.mapped("lead_id").ids
    #         if confirmed_lead_ids:
    #             domain = expression.AND([[("id", "not in", confirmed_lead_ids)], list(domain)])
    #     return super()._search(domain, offset=offset, limit=limit, order=order)

    # 20261121 Gokul Region
    # @api.model
    # def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
    #     region_city_dom = self._get_user_region_city_domain()
        # if region_city_dom:
        #     is_id_search = any(
        #         isinstance(term, (list, tuple)) and len(term) >= 3 and term[0] == "id" and term[1] in ("=", "in")
        #         for term in domain
        #     )
        #     if not is_id_search:
        #         domain = expression.AND([region_city_dom, list(domain)])
        # if self.env.context.get("filter_confirmed_leads"):
        #     confirmed_quotes = self.env["crm.commercial.quotation"].sudo().search([
        #         ("lead_id", "!=", False),
        #         ("state", "in", ["confirmed", "partially_delivered", "delivered"]),
        #     ])
        #     confirmed_lead_ids = confirmed_quotes.mapped("lead_id").ids
        #     if confirmed_lead_ids:
        #         domain = expression.AND([[("id", "not in", confirmed_lead_ids)], list(domain)])
        # return super()._read_group(
        #     domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        # )

    # date oct 7 2026
    warehouse_ids = fields.Many2many(
        "stock.warehouse",
        compute="_compute_warehouse_id",
        string="Warehouses",
        default=lambda self: self.env.user.available_warehouse_ids,
    )

    def _compute_warehouse_id(self):
        # self.warehouse_ids = False
        user_warehouses = self.env.user.available_warehouse_ids
        self.warehouse_ids = [(6, 0, user_warehouses.ids)]

    customer_type_id = fields.Many2one(
        "crm.commercial.customer.type",
        string="Customer Type",
        required=True,
        index=True,
    )
    # added by vengatesh sep 22
    # partner_id ,
    # custom_partner,
    # is_customer_type,
    # @api.depends("customer_type_id"),
    # @api.onchange("customer_type_id")
    @api.model
    def _default_restrict_customer_salesman_id(self):
        if (
            self.env["res.config.settings"]._is_customer_restricted_by_salesman()
            and self.env.user.is_salesman
        ):
            return self.env.user.id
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
        string="Restricted Customer Salesman",
        compute="_compute_restrict_customer_salesman_id",
        default=lambda self: self._default_restrict_customer_salesman_id(),
    )
    partner_id = fields.Many2one(
        "res.partner",
        string="Customer/Lead",
        domain=lambda self: self._get_partner_domain(),
        # required=True,
    )

    custom_partner = fields.Char(string="Customer/Lead")

    customer_partner_name = fields.Char(
        string="Customer / Lead Name",
        compute="_compute_customer_partner_name",
        store=True,
        index=True,
    )

    @api.model
    def _is_customer_type_record(self, ctype):
        """Return True when the Customer Type master represents an existing Customer."""
        if not ctype:
            return False
        name_l = (ctype.name or "").strip().lower()
        code_l = (ctype.code or "").strip().lower()
        return "customer" in name_l or "customer" in code_l or code_l == "01"

    @api.model
    def _is_lead_customer_type_record(self, ctype):
        """Return True when the Customer Type master represents a new Lead."""
        if not ctype:
            return False
        name_l = (ctype.name or "").strip().lower()
        code_l = (ctype.code or "").strip().lower()
        return "lead" in name_l or "lead" in code_l or code_l == "02"

    @api.model
    def _get_customer_type_record(self):
        """Resolve the 'Customer' Customer Type dynamically regardless of master code."""
        CType = self.env["crm.commercial.customer.type"].sudo()
        return (
                CType.search([("name", "=ilike", "customer")], order="id asc", limit=1)
                or CType.search([("name", "ilike", "customer")], order="id asc", limit=1)
                or CType.search([("code", "ilike", "customer")], order="id asc", limit=1)
                or CType.search([("code", "=", "01")], order="id asc", limit=1)
        )

    @api.depends(
        "customer_type_id",
        "customer_type_id.name",
        "customer_type_id.code",
        "partner_id",
        "partner_id.name",
        "custom_partner",
        "company_name",
    )
    def _compute_customer_partner_name(self):
        for rec in self:
            if rec._is_customer_type_record(rec.customer_type_id):
                rec.customer_partner_name = rec.partner_id.name or ""
            else:
                rec.customer_partner_name = (
                        (rec.custom_partner or "").strip()
                        or (rec.company_name or "").strip()
                        or ""
                )

    is_customer_type = fields.Boolean(
        compute="_compute_is_customer_type",
        store=False,
    )

    # 20261010 Gokul
    # def read(self, fields=None, load='_classic_read'):
    #     if self.env.user.company_id.dynamic_approval:
    #         data = self.search([]).filtered(lambda l: l.is_approval_reject_button)
    #         data._compute_is_approval_reject_button()
    #     return super(CrmCommercialLead, self).read(fields=fields, load=load)
    #
    # @api.model
    # def default_get(self, fields):
    #     res = super(CrmCommercialLead, self).default_get(fields)
    #     if self.env.user.company_id.dynamic_approval:
    #         model_approval_id = self.env['model.approval'].sudo().search([
    #             ('model_id', '=', 'crm.commercial.lead'),
    #             ('active', '=', True)
    #         ])
    #         if model_approval_id and model_approval_id.mapped('approval_ids') and not res.get('suggested_ids'):
    #             res['suggested_ids'] = model_approval_id.mapped('approval_ids')
    #     return res
    #
    # def _prepare_approved_line(self, line):
    #     """Copy approval line template into a service.sale.order.approved row,
    #     preserving the admin-defined user sequence order.
    #     """
    #     if not line:
    #         return {}
    #     user_sequence_vals = [
    #         (0, 0, {'user_id': s.user_id.id, 'sequence': s.sequence})
    #         for s in line.user_sequence_ids.sorted('sequence')
    #     ]
    #     return {
    #         'approval_level': line.level,
    #         'user_ids': line.user_ids.ids if line.user_ids else [],
    #         'group_ids': line.group_ids.ids if line.group_ids else [],
    #         'user_sequence_ids': user_sequence_vals,
    #     }

    @api.depends("customer_type_id", "customer_type_id.name", "customer_type_id.code")
    def _compute_is_customer_type(self):
        for rec in self:
            rec.is_customer_type = rec._is_customer_type_record(rec.customer_type_id)

    # @api.onchange("customer_type_id")
    # def _onchange_customer_type_id(self):
    #     for rec in self:
    #         rec.partner_id = False
    #         rec.custom_partner = False

    # @api.onchange("partner_id")
    # def _onchange_partner_id(self):
    #     if self.customer_type_id.name == "Customer" and self.partner_id:
    #         self.phone = self.partner_id.mobile
    #         self.email = self.partner_id.email
    #         self.street = self.partner_id.street
    #         self.street2 = self.partner_id.street2
    #         self.city_id = self.partner_id.customer_city_id
    #         self.state_id = self.partner_id.state_id
    #         self.region_id = self.partner_id.region_id
    #         self.country_id = self.partner_id.country_id
    #         self.zip = self.partner_id.zip
    #     else:
    #         self.phone = False
    #         self.email = False
    #         self.street = False
    #         self.street2 = False
    #         self.city_id = False
    #         self.state_id = False
    #         self.region_id = False
    #         self.country_id = self.country_id
    #         self.zip = False
    #         self.existing_partner_id = False

    # sep 28 2026  Added by vengatesh
    @api.onchange("customer_type_id")
    def _onchange_customer_type_id(self):
        if self.customer_type_id and not self._is_customer_type_record(self.customer_type_id):
            self.partner_id = False
            self.existing_partner_id = False
            self.phone = False
            self.email = False
            self.street = False
            self.street2 = False
            self.city_id = False
            self.city = False
            self.state_id = False
            self.district = False
            self.region_id = self.env.user.crm_commercial_region_id or False
            # self.country_id = False
            self.zip = False
            self.custom_partner = False
        self._compute_is_customer_type()


    def _validate_not_blocked_customer(self, partner):
        if partner and getattr(partner, "blocked_customer", False):
            if getattr(partner, "blocked_reason", False):
                raise ValidationError(
                    _("%s is Blocked Customer.The reason is '%s'.")
                    % (partner.name, partner.blocked_reason)
                )
            raise ValidationError(_("%s is Blocked Customer.") % partner.name)

    def _find_blocked_customer_by_phone(self, phone):
        phone = phone.strip() if phone else False
        if not phone:
            return self.env["res.partner"]
        Partner = self.env["res.partner"].sudo().with_context(active_test=False)
        blocked = Partner.search([
            ("blocked_customer", "=", True),
            "|",
            ("mobile", "=", phone),
            ("phone", "=", phone),
        ], limit=1)
        if blocked:
            return blocked

        digits = re.sub(r"\D", "", phone)
        if not digits:
            return self.env["res.partner"]

        all_blocked = Partner.search([
            ("blocked_customer", "=", True),
            "|",
            ("mobile", "!=", False),
            ("phone", "!=", False),
        ])
        for partner in all_blocked:
            for val in (partner.mobile, partner.phone):
                if not val:
                    continue
                p_digits = re.sub(r"\D", "", val)
                if not p_digits:
                    continue
                if p_digits == digits or (
                    len(digits) >= 9 and len(p_digits) >= 9 and p_digits[-9:] == digits[-9:]
                ):
                    return partner
        return self.env["res.partner"]

    @api.onchange("partner_id")
    def _onchange_partner_id(self):
        if self.partner_id:
            self._validate_not_blocked_customer(self.partner_id)
            self.phone = self.partner_id.mobile or self.partner_id.phone
            self.email = self.partner_id.email
            self.street = self.partner_id.street
            self.street2 = self.partner_id.street2
            self.city_id = self.partner_id.customer_city_id
            city_wc = self._get_city_work_center(self.city_id)
            if city_wc:
                self.work_center_id = city_wc
            self.state_id = self.partner_id.state_id
            user_region = self.env.user.crm_commercial_region_id
            self.region_id = (
                user_region
                or self.partner_id.region_id
                or self.region_id
                or False
            )
            self.country_id = self.partner_id.country_id
            self.zip = self.partner_id.zip
            if hasattr(self.partner_id, "district_id") and self.partner_id.district_id:
                self.district = self.partner_id.district_id
            if hasattr(self.partner_id, "company_name") and self.partner_id.company_name and not self.company_name:
                self.company_name = self.partner_id.company_name
            if hasattr(self.partner_id, "phone") and self.partner_id.phone and not self.phone_number:
                self.phone_number = self.partner_id.phone
            self.existing_partner_id = self.partner_id

            customer_type = self._get_customer_type_record()

            if customer_type:
                self.customer_type_id = customer_type
                self.is_customer_type = True

        else:
            self.existing_partner_id = False

    @api.onchange("phone", "email")
    def _onchange_phone_email_check_partner(self):
        if not self.phone and not self.email:
            return

        phone = self.phone.strip() if self.phone else False
        email = self.email.strip() if self.email else False

        if phone:
            blocked_partner = self._find_blocked_customer_by_phone(phone)
            if blocked_partner:
                self._validate_not_blocked_customer(blocked_partner)

        # If partner_id is already selected, check if phone/email belongs to this same partner
        if self.partner_id:
            self._validate_not_blocked_customer(self.partner_id)
            partner_mobile = (self.partner_id.mobile or "").strip()
            partner_phone = (self.partner_id.phone or "").strip()
            partner_email = (self.partner_id.email or "").strip()
            phone_matches = (not phone) or (phone == partner_mobile) or (phone == partner_phone)
            email_matches = (not email) or (email == partner_email)
            if phone_matches and email_matches:
                # Same customer already selected; no need to show popup
                return

        # Search res.partner for another customer with matching mobile/phone first, then email
        base_domain = [
            ("partner_type_hhs", "in", ["customer", "both"]),
            ("sub_partner_type", "in", ["crm_lead", "project"]),
        ]
        if self.env["res.config.settings"]._is_customer_restricted_by_salesman():
            salesman_id = self.assigned_id.id or (self.env.user.id if self.env.user.is_salesman else False)
            if salesman_id:
                base_domain.append(("user_id", "=", salesman_id))
        if self.partner_id:
            base_domain = [("id", "!=", self.partner_id.id)] + base_domain

        partner = self.env["res.partner"]
        matched_by_phone = False
        if phone:
            partner = self.env["res.partner"].search(
                base_domain + ["|", ("mobile", "=", phone), ("phone", "=", phone)],
                limit=1,
            )
            if partner:
                matched_by_phone = True
        if not partner and email:
            partner = self.env["res.partner"].search(
                base_domain + [("blocked_customer", "=", False), ("email", "=", email)],
                limit=1,
            )

        if partner:
            if matched_by_phone:
                self._validate_not_blocked_customer(partner)
            self.existing_partner_id = partner.id

            # If partner is not already set on lead, set it and auto-fill details
            if not self.partner_id:
                customer_type = self._get_customer_type_record()


                if customer_type:
                    self.customer_type_id = customer_type
                    self.is_customer_type = True

                self.partner_id = partner
                self.phone = partner.mobile or partner.phone or self.phone
                self.email = partner.email or self.email
                self.street = partner.street
                self.street2 = partner.street2
                self.city_id = partner.customer_city_id
                city_wc = self._get_city_work_center(self.city_id)
                if city_wc:
                    self.work_center_id = city_wc
                self.state_id = partner.state_id
                user_region = self.env.user.crm_commercial_region_id
                self.region_id = (
                    user_region
                    or partner.region_id
                    or self.region_id
                    or False
                )
                self.country_id = partner.country_id
                self.zip = partner.zip
                if hasattr(partner, "district_id") and partner.district_id:
                    self.district = partner.district_id
                if hasattr(partner, "company_name") and partner.company_name:
                    self.company_name = partner.company_name
                if hasattr(partner, "phone") and partner.phone:
                    self.phone_number = partner.phone

            phone_disp = partner.mobile or partner.phone or ""
            email_disp = partner.email or ""
            return {
                "warning": {
                    "title": _("Existing Customer Found"),
                    "message": _(
                        "Matching customer record found: %s (Phone: %s, Email: %s). Record linked to existing customer."
                    )
                    % (partner.name, phone_disp, email_disp),
                }
            }
        else:
            if not self.partner_id:
                self.existing_partner_id = False

    name = fields.Char(string="Lead/Project Name", required=True, index=True)
    probability = fields.Float(string="Probability (%)",required=True,default=10)
    position = fields.Char(string="Position")

    crm_product_category_ids = fields.Many2many(
        # added by vengatesh sep 21
        "product.category",
        "crm_commercial_lead_product_category_rel",
        "lead_id",
        "category_id",
        string="CRM Product Category",
        compute="_compute_crm_product_category_ids",
    )
    product_category_ids = fields.Many2many(
        "product.category",
        string="Product Groups",
        domain="[('use_for_crm_commercial', '=', True), ('exclude_category', '=', False), ('parent_id', 'child_of', product_group_id), ('id', '!=', product_group_id)] if product_group_id else [('id', '=', False)]",
        index=True,
        required=True,
    )

    company_name = fields.Char(string="Company Name")
    phone_number = fields.Char(string="Phone Number", required=True)

    @api.constrains("customer_type_id", "company_name", "custom_partner")
    def _check_lead_company_or_name(self):
        for rec in self:
            if (
                    rec.customer_type_id
                    and rec._is_lead_customer_type_record(rec.customer_type_id)
                    and not (rec.company_name or "").strip()
                    and not (rec.custom_partner or "").strip()
            ):
                raise ValidationError(
                    _(
                        "Please enter either "
                        "Company Name or Customer/Lead Name."
                    )
                )

    show_product_group = fields.Boolean(
        default=lambda self: (
                self.env["ir.config_parameter"].sudo().get_param(
                    "crm_commercial.show_crm_commerical_product_category",
                    default="no",
                ) == "yes"
        ),
    )

    project_category_id = fields.Many2one(
        "crm.commercial.project.category", string="Project Category", index=True, required=True,
    )
    product_group_id = fields.Many2one(
        "product.category",
        string="Product Group",
        index=True,
        default=lambda self: self._default_category_id(),
    )

    @api.model
    def _default_category_id(self):
        ICP = self.env["ir.config_parameter"].sudo()

        category_id = ICP.get_param(
            "crm_commercial.crm_product_category_id",
            default=False,
        )
        return int(category_id) if category_id else False

    @api.depends("product_group_id")
    def _compute_show_product_group(self):
        for rec in self:
            rec.show_product_group = (
                rec.product_group_id.code != "MDA" if rec.product_group_id else False
            )

    # @api.model
    # def _default_product_group_id(self):
    #     ICP = self.env["ir.config_parameter"].sudo()
    #
    #     show_product_category = ICP.get_param(
    #         "crm_commercial.show_crm_commerical_product_category",
    #         default="False",
    #     )
    #     configured_category_id = ICP.get_param(
    #         "crm_commercial.crm_product_category_id",
    #         default="",
    #     )
    #     if str(show_product_category).strip().lower() in ("true", "1", "yes"):
    #         try:
    #             category_id = int(configured_category_id)
    #         except (ValueError, TypeError):
    #             category_id = False
    #
    #         if category_id:
    #             category = self.env["product.category"].browse(
    #                 category_id
    #             ).exists()
    #
    #             if category:
    #                 return category.id
    #
    #     mda_category = self.env["product.category"].search(
    #         [("code", "=", "MDA")],
    #         limit=1,
    #     )
    #
    #     return mda_category.id if mda_category else False

    # added by vengatesh sep 21
    @api.depends("creation_date", "product_category_ids")
    def _compute_crm_product_category_ids(self):
        ICP = self.env["ir.config_parameter"].sudo()

        show_product_category = ICP.get_param(
            "crm_commercial.show_crm_commerical_product_category",
            default="False",
        )

        configured_category_id = ICP.get_param(
            "crm_commercial.crm_product_category_id",
            default="",
        )

        show_configured_category = (
                str(show_product_category).strip().lower()
                in ("true", "1", "yes")
        )

        configured_category = self.env["product.category"]

        if show_configured_category:
            try:
                category_id = int(configured_category_id)
            except (ValueError, TypeError):
                category_id = False

            if category_id:
                configured_category = self.env[
                    "product.category"
                ].browse(category_id).exists()

        if show_configured_category and configured_category:
            root_categories = self.env["product.category"].search([
                ("parent_id", "=", False),
            ])

            available_categories = configured_category | root_categories

            for rec in self:
                rec.crm_product_category_ids = [
                    (6, 0, available_categories.ids)
                ]
        else:
            mda_category = self.env["product.category"].search(
                [("code", "=", "MDA")],
                limit=1,
            )

            for rec in self:
                rec.crm_product_category_ids = [
                    (6, 0, mda_category.ids)
                ] if mda_category else [(5, 0, 0)]

    # @api.depends("creation_date", "product_category_ids")
    # def _compute_crm_product_category_ids(self):
    #     ICP = self.env["ir.config_parameter"].sudo()
    #
    #     show_product_category = ICP.get_param(
    #         "crm_commercial.show_crm_commerical_product_category",
    #         default="",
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
    #         if show_product_category == "True" and configured_category_id:
    #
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
    #             # Get all root categories
    #             product_categories = self.env["product.category"].search(
    #                 [
    #                     ("parent_id", "=", False),
    #                 ]
    #             )
    #
    #             # Configured category + all other root categories
    #             product_categories = configured_category | product_categories
    #
    #             rec.crm_product_category_ids = [(6, 0, product_categories.ids)]
    #
    #         else:
    #             mda_category = self.env["product.category"].search(
    #                 [("code", "=", "MDA")],
    #                 limit=1,
    #             )
    #
    #             rec.crm_product_category_ids = [(6, 0, mda_category.ids)]

    @api.onchange("product_group_id")
    def _onchange_product_group_id(self):
        if not self.product_group_id:
            self.product_category_ids = False
        elif self.product_category_ids:
            cat = self.product_category_ids
            is_child = False
            while cat:
                if cat.id == self.product_group_id.id:
                    is_child = True
                    break
                cat = cat.parent_id
            if not is_child:
                self.product_category_ids = False

    # capacity = fields.Char(string="Capacity",required=True)
    capacity = fields.Many2many(
        "crm.commercial.capacity",
        "crm_commercial_lead_capacity_rel",
        "lead_id",
        "capacity_id",
        string="Capacity",
        required=True,
    )
    email = fields.Char(string="Email", required=True, index=True)
    lead_value = fields.Float(string="Lead Value", required=True, default=0.0)
    expected_confirmation_date = fields.Date(string="Expected Confirmation Date",required=True)
    phone = fields.Char(string="Mobile Number", index=True)
    description = fields.Text(string="Description")

    @api.constrains("expected_confirmation_date")
    def _check_expected_confirmation_date(self):
        for record in self:
            if (
                    record.expected_confirmation_date
                    and record.create_date
                    and record.expected_confirmation_date <= record.create_date.date()
            ):
                raise ValidationError(
                    "Expected Confirmation Date must be greater than Creation Date."
                )

    def _default_country_id(self):
        return self.env.ref("base.sa", raise_if_not_found=False) or self.env[
            "res.country"
        ].search([("code", "=", "SA")], limit=1)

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
    #20261121 GOkul Region
    region_id = fields.Many2one(
        "res.region",
        string="Region",
        required=True,
        default=lambda self: self.env.user.crm_commercial_region_id.id or False,
    )
    country_id = fields.Many2one(
        "res.country", string="Country", default=_default_country_id,required=True
    )
    zip = fields.Char(string="Zip Code",required=True)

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

    # added in vengatesh sep 22 2026
    @api.onchange("city_id")
    def _onchange_city_id(self):
        if self.city_id:
            self.city = self.city_id.name
            self.state_id = self.city_id.state_id
            # self.country_id = self.city_id.country_id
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

    @api.onchange("warehouse_id")
    def _onchange_warehouse_id_work_center(self):
        if self.warehouse_id and not self._get_city_work_center(self.city_id):
            if hasattr(self.warehouse_id, "work_center_id") and self.warehouse_id.work_center_id:
                self.work_center_id = self.warehouse_id.work_center_id
            elif hasattr(self.warehouse_id, "work_center_ids") and self.warehouse_id.work_center_ids:
                self.work_center_id = self.warehouse_id.work_center_ids[0]
            elif self.warehouse_id.name:
                for w in self.env["work.center.location"].search([]):
                    if w.name and w.name.lower() in self.warehouse_id.name.lower():
                        self.work_center_id = w
                        break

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

    source_id = fields.Many2one(
        "utm.source", string="Source", required=True, index=True
    )
    website = fields.Char(string="Website")
    assigned_id = fields.Many2one(
        "res.users",
        string="Assigned Salesman",
        domain="[('is_salesman', '=', True)]",  # added in vengatesh sep 22 2026
        default=lambda self: self.env.user if self.env.user.is_salesman else False,
        index=True,
        required=True
    )
    tag_ids = fields.Many2many("crm.tag", string="Tags")
    existing_partner_id = fields.Many2one(
        "res.partner", string="Matching Existing Customer", readonly=True
    )
    # existing_quotation_type_id=fields.Many2one("crm.commercial.quotation.type",string="Existing Quotation")
    # quotation_type_id=fields.Many2one("crm.commercial.quotation.type",string="Existing Quotation")

    quotation_ids = fields.One2many(
        "crm.commercial.quotation",
        "lead_id",
        string="Quotations",
    )
    is_confirmed = fields.Boolean(
        string="Is Confirmed",
        compute="_compute_is_confirmed",
        search="_search_is_confirmed",
    )

    @api.depends("quotation_ids.state")
    def _compute_is_confirmed(self):
        for rec in self:
            rec.is_confirmed = any(
                q.state in ("confirmed", "partially_delivered", "delivered")
                for q in rec.quotation_ids
            )

    def _search_is_confirmed(self, operator, value):
        if operator not in ("=", "!="):
            return []
        target_confirmed = (value and operator == "=") or (not value and operator == "!=")
        confirmed_quotes = self.env["crm.commercial.quotation"].sudo().search([
            ("lead_id", "!=", False),
            ("state", "in", ["confirmed", "partially_delivered", "delivered"]),
        ])
        confirmed_lead_ids = confirmed_quotes.mapped("lead_id").ids
        if target_confirmed:
            return [("id", "in", confirmed_lead_ids or [0])]
        else:
            return [("id", "not in", confirmed_lead_ids)]

    state = fields.Selection(
        [
            ("draft", "New"),
            ("waiting", "Waiting For Approval"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
            ("converted", "Converted"),
        ],
        string="Status",
        default="draft",
        tracking=True,
        index=True,
    )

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
    lead_approval_id = fields.Many2one(
        "approval.approval",
        string="Approval Level",
        copy=False,
        compute="_compute_lead_approval_id",
        store=True,
        readonly=False,
    )
    approval_required = fields.Boolean(compute="_compute_approval_required")

    user_ids = fields.Many2many(
        "res.users",
        "crm_lead_waiting_user_rel",
        "lead_id",
        "user_id",
        string="Waiting Users",
        copy=False,
    )
    group_ids = fields.Many2many(
        "res.groups",
        "crm_lead_waiting_group_rel",
        "lead_id",
        "group_id",
        string="Waiting Groups",
        copy=False,
    )
    approved_user_ids = fields.Many2many(
        "res.users",
        "crm_lead_approved_user_rel",
        "lead_id",
        "user_id",
        string="Approved Users",
        copy=False,
    )
    next_approval_level = fields.Char(copy=False)
    current_waiting_approval_line_id = fields.Many2one(
        "crm.commercial.lead.approved", copy=False
    )
    approved_line_ids = fields.One2many(
        "crm.commercial.lead.approved",
        "lead_id",
        string="Approval Details",
        copy=False,
    )
    is_approval_reject_button = fields.Boolean(
        compute="_compute_is_approval_reject_button"
    )
    can_convert_to_quotation = fields.Boolean(
        compute="_compute_can_convert_to_quotation"
    )
    is_rejected = fields.Boolean(copy=False)
    reject_date = fields.Datetime(copy=False)
    rejected_user_id = fields.Many2one(
        "res.users", string="Rejected By", copy=False
    )
    reject_reason = fields.Text(copy=False)

    def _get_approval_company(self):
        self.ensure_one()
        for comp in [self.company_id, self.warehouse_id.company_id, self.env.company]:
            if comp and comp.dynamic_approval:
                return comp
        return self.company_id or self.warehouse_id.company_id or self.env.company

    def _get_approval_amount(self):
        self.ensure_one()
        return self.lead_value or 0.0

    def _get_lead_approvals(self):
        ModelApproval = self.env["model.approval"].sudo().with_context(active_test=False)
        ir_model = self.env["ir.model"].sudo().search(
            [("model", "=", "crm.commercial.lead")], limit=1
        )
        domain = [
            "|", "|", "|",
            ("model_id", "=", "crm.commercial.lead"),
            ("model_id.model", "=", "crm.commercial.lead"),
            ("model_id", "=", ir_model.id if ir_model else 0),
            ("model_id.name", "=", "CRM Commercial Lead"),
        ]
        records = ModelApproval.search(domain)
        if not records and ir_model:
            records = ModelApproval.search([("model_id", "=", ir_model.id)])
        approvals = records.mapped("approval_ids")
        if not approvals:
            all_configs = ModelApproval.search([])
            for conf in all_configs:
                if conf.model_id and (
                    conf.model_id.model == "crm.commercial.lead"
                    or conf.model_id.name == "CRM Commercial Lead"
                ):
                    approvals |= conf.approval_ids
        return approvals

    @api.depends("company_id", "warehouse_id")
    @api.depends_context("company")
    def _compute_is_approval(self):
        for rec in self:
            rec.is_approval = bool(rec._get_approval_company().dynamic_approval)

    @api.depends("company_id", "warehouse_id")
    @api.depends_context("company")
    def _compute_suggested_ids(self):
        approvals = self._get_lead_approvals()
        for rec in self:
            rec.suggested_ids = approvals if rec.is_approval else False

    @api.depends("lead_value", "company_id", "warehouse_id")
    def _compute_lead_approval_id(self):
        for rec in self:
            company = rec._get_approval_company()
            if not company.dynamic_approval:
                rec.lead_approval_id = False
                continue
            amount = rec._get_approval_amount()
            approvals = rec.suggested_ids or self._get_lead_approvals()
            levels = approvals.filtered(lambda a: (a.minimum_amount or 0.0) <= amount)
            rec.lead_approval_id = (
                levels.sorted("minimum_amount", reverse=True)[:1] or False
            )

    def _is_lead_approval_required(self):
        self.ensure_one()
        company = self._get_approval_company()
        if not company.dynamic_approval:
            return False
        if (self.assigned_id and self.assigned_id.lead_auto_approval) or self.env.user.lead_auto_approval:
            return True
        amount = self._get_approval_amount()
        approvals = self._get_lead_approvals()
        matching_levels = approvals.filtered(
            lambda a: (a.minimum_amount or 0.0) <= amount
        )
        return bool(matching_levels)

    @api.depends("lead_approval_id", "is_approval", "assigned_id.lead_auto_approval", "lead_value")
    @api.depends_context("uid")
    def _compute_approval_required(self):
        for rec in self:
            rec.approval_required = rec._is_lead_approval_required()

    @api.depends("user_ids", "group_ids", "state")
    @api.depends_context("uid")
    def _compute_is_approval_reject_button(self):
        user = self.env.user
        for rec in self:
            allowed = False
            if rec.state == "waiting":
                if rec.user_ids and user in rec.user_ids:
                    allowed = True
                elif rec.group_ids and bool(set(rec.group_ids.ids) & set(user.groups_id.ids)):
                    allowed = True
            rec.is_approval_reject_button = allowed

    @api.depends("state", "create_uid")
    @api.depends_context("uid")
    def _compute_can_convert_to_quotation(self):
        current_uid = self.env.uid
        for rec in self:
            rec.can_convert_to_quotation = (
                rec.state == "approved"
                and bool(rec.create_uid)
                and rec.create_uid.id == current_uid
            )

    @api.onchange("lead_approval_id")
    def _onchange_lead_approval_id(self):
        if self.lead_approval_id and (self.lead_approval_id.minimum_amount or 0.0) > self._get_approval_amount():
            return {
                "warning": {
                    "title": _("Warning"),
                    "message": _("Selected approval is not proper as per your lead value!"),
                }
            }

    def _clear_approval_activities(self):
        for rec in self:
            try:
                rec.activity_ids.filtered(
                    lambda a: a.summary == LEAD_APPROVAL_SUMMARY
                ).sudo().unlink()
            except Exception:
                pass

    def _notify_approvers(self):
        self.ensure_one()
        self._clear_approval_activities()
        users = self.user_ids
        if not users and self.group_ids:
            group_ids_set = set(self.group_ids.ids)
            users = self.group_ids[0].users.filtered(
                lambda u: u.active and bool(group_ids_set & set(u.groups_id.ids))
            )
        for user in users:
            try:
                self.activity_schedule(
                    "mail.mail_activity_data_todo",
                    user_id=user.id,
                    summary=LEAD_APPROVAL_SUMMARY,
                    note=_("Lead %s needs your approval (level %s).")
                    % (self.lead_no or self.name, self.next_approval_level),
                )
            except Exception:
                pass

    def _notify_salesman(self, body):
        self.ensure_one()
        if self.assigned_id:
            self.message_post(
                body=body,
                partner_ids=self.assigned_id.partner_id.ids,
                subtype_xmlid="mail.mt_comment",
            )

    def action_submit_for_approval(self):
        for rec in self:
            if (rec.assigned_id and rec.assigned_id.lead_auto_approval) or self.env.user.lead_auto_approval:
                if rec.state == "draft":
                    rec.state = "approved"
                if rec.state == "approved":
                    continue
            if rec.state != "draft":
                raise UserError(_("Only new leads can be sent for approval."))
            if not rec._is_lead_approval_required():
                raise UserError(_("This lead does not need approval."))
            approval = rec.lead_approval_id
            if not approval:
                approvals = rec._get_lead_approvals()
                amount = rec._get_approval_amount()
                levels = approvals.filtered(
                    lambda a: (a.minimum_amount or 0.0) <= amount
                )
                approval = levels.sorted("minimum_amount", reverse=True)[:1]
            if not approval or not approval.approval_line_ids:
                raise ValidationError(_("No approval level found!"))
            rec.approved_line_ids.unlink()

            approval_lines_vals = []
            for line in approval.approval_line_ids.sorted("level"):
                if line.group_approve == "user":
                    if line.user_sequence_ids:
                        for s_idx, s in enumerate(line.user_sequence_ids.sorted("sequence"), start=1):
                            approval_lines_vals.append((0, 0, {
                                "approval_level": line.level,
                                "sequence": s_idx,
                                "user_ids": [(6, 0, [s.user_id.id])],
                                "group_ids": [(5, 0, 0)],
                            }))
                    elif line.user_ids:
                        for seq_idx, u in enumerate(line.user_ids, start=1):
                            approval_lines_vals.append((0, 0, {
                                "approval_level": line.level,
                                "sequence": seq_idx,
                                "user_ids": [(6, 0, [u.id])],
                                "group_ids": [(5, 0, 0)],
                            }))
                    else:
                        approval_lines_vals.append((0, 0, {
                            "approval_level": line.level,
                            "sequence": 1,
                            "user_ids": [(5, 0, 0)],
                            "group_ids": [(5, 0, 0)],
                        }))
                elif line.group_approve == "group":
                    approval_lines_vals.append((0, 0, {
                        "approval_level": line.level,
                        "sequence": 1,
                        "user_ids": [(5, 0, 0)],
                        "group_ids": [(6, 0, line.group_ids.ids)],
                    }))
                else:
                    if line.user_sequence_ids:
                        for s_idx, s in enumerate(line.user_sequence_ids.sorted("sequence"), start=1):
                            approval_lines_vals.append((0, 0, {
                                "approval_level": line.level,
                                "sequence": s_idx,
                                "user_ids": [(6, 0, [s.user_id.id])],
                                "group_ids": [(5, 0, 0)],
                            }))
                    elif line.user_ids:
                        for seq_idx, u in enumerate(line.user_ids, start=1):
                            approval_lines_vals.append((0, 0, {
                                "approval_level": line.level,
                                "sequence": seq_idx,
                                "user_ids": [(6, 0, [u.id])],
                                "group_ids": [(5, 0, 0)],
                            }))
                    elif line.group_ids:
                        approval_lines_vals.append((0, 0, {
                            "approval_level": line.level,
                            "sequence": 1,
                            "user_ids": [(5, 0, 0)],
                            "group_ids": [(6, 0, line.group_ids.ids)],
                        }))
                    else:
                        approval_lines_vals.append((0, 0, {
                            "approval_level": line.level,
                            "sequence": 1,
                            "user_ids": [(5, 0, 0)],
                            "group_ids": [(5, 0, 0)],
                        }))

            rec.with_context(approval_flow=True).write({
                "lead_approval_id": approval.id,
                "approved_line_ids": approval_lines_vals,
                "approved_user_ids": [(5, 0, 0)],
                "is_rejected": False,
            })
            rec.message_post(body=_("Sent for Approval (%s).") % approval.display_name)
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
                "state": "approved",
                "user_ids": [(5, 0, 0)],
                "group_ids": [(5, 0, 0)],
                "current_waiting_approval_line_id": False,
                "next_approval_level": False,
            })
            self._clear_approval_activities()
            self._notify_salesman(
                _("Lead %s has been fully approved.") % (self.lead_no or self.name)
            )
            return

        active_line = pending[0]
        rec.write({
            "state": "waiting",
            "current_waiting_approval_line_id": active_line.id,
            "next_approval_level": str(active_line.approval_level),
            "user_ids": [(6, 0, active_line.user_ids.ids)],
            "group_ids": [(6, 0, active_line.group_ids.ids)],
        })
        self._notify_approvers()

    def action_approval_approve(self):
        for rec in self:
            if rec.state != "waiting" or not rec.is_approval_reject_button:
                raise UserError(_("You are not allowed to approve this lead."))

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
            if active_line.user_ids and current_user in active_line.user_ids:
                allowed = True
            elif active_line.group_ids and bool(set(active_line.group_ids.ids) & user_group_ids):
                allowed = True

            if not allowed:
                raise UserError(
                    _("You are not the designated approver for the current step (Level %s).")
                    % current_level
                )

            active_line.write({
                "state": True,
                "approved_date": fields.Datetime.now(),
                "approved_id": current_user.id,
            })
            rec.approved_user_ids = [(4, current_user.id)]
            rec.message_post(
                body=_("Level %s step approved by %s.") % (current_level, current_user.name)
            )
            rec._goto_next_approval_level()
        return True

    def action_approval_reject(self):
        self.ensure_one()
        if self.state != "waiting" or not self.is_approval_reject_button:
            raise UserError(_("You are not allowed to reject this lead."))
        return {
            "name": _("Reject Lead"),
            "type": "ir.actions.act_window",
            "view_mode": "form",
            "res_model": "crm.commercial.lead.reject",
            "target": "new",
            "context": {"default_lead_id": self.id},
        }

    def action_reset_approval(self):
        for rec in self:
            if rec.state != "rejected":
                continue
            rec.approved_line_ids.unlink()
            rec.with_context(approval_flow=True).write({
                "state": "draft",
                "user_ids": [(5, 0, 0)],
                "group_ids": [(5, 0, 0)],
                "current_waiting_approval_line_id": False,
                "next_approval_level": False,
            })
        return True

    @api.onchange("customer_type_id", "company_name")
    def _onchange_company_name_is_company(self):
        if self.customer_type_id and self._is_lead_customer_type_record(self.customer_type_id):
            partner = self.partner_id or self.existing_partner_id
            if partner:
                partner.is_company = bool(
                    (self.company_name or "").strip()
                )

    def _update_partner_company_details(self):
        for rec in self:
            partner = rec.partner_id or rec.existing_partner_id
            if not partner:
                continue
            is_lead = (
                rec.customer_type_id
                and rec._is_lead_customer_type_record(rec.customer_type_id)
            )
            partner_vals = {}
            if is_lead:
                company_name = (rec.company_name or "").strip()
                custom_partner = (rec.custom_partner or "").strip()
                partner_vals["is_company"] = bool(company_name)
                if company_name:
                    partner_vals["name"] = company_name
                elif custom_partner:
                    partner_vals["name"] = custom_partner
            if rec.company_name:
                partner_vals["company_name"] = rec.company_name
            if rec.phone_number:
                partner_vals["phone"] = rec.phone_number
            if partner_vals:
                partner.write(partner_vals)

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
        partner_id = vals.get("partner_id") or (self and hasattr(self, "partner_id") and self.partner_id.id)
        if partner_id:
            partner = self.env["res.partner"].browse(partner_id)
            if hasattr(partner, "customer_city_id") and partner.customer_city_id:
                city_wc = self._get_city_work_center(partner.customer_city_id)
                if city_wc:
                    return city_wc
        warehouse_id = vals.get("warehouse_id") or (self and hasattr(self, "warehouse_id") and self.warehouse_id.id)
        if warehouse_id:
            warehouse = self.env["stock.warehouse"].browse(warehouse_id)
            if hasattr(warehouse, "work_center_id") and warehouse.work_center_id:
                return warehouse.work_center_id
            elif hasattr(warehouse, "work_center_ids") and warehouse.work_center_ids:
                return warehouse.work_center_ids[0]
            elif warehouse.name:
                for w in self.env["work.center.location"].search([]):
                    if w.name and w.name.lower() in warehouse.name.lower():
                        return w
        if hasattr(self.env.user, "default_work_center_id") and self.env.user.default_work_center_id:
            return self.env.user.default_work_center_id[0]
        return False

    @api.model
    def _generate_lead_sequence(self, vals):
        now = datetime.now()
        current_month = now.month
        current_year = now.year
        year_str = now.strftime("%y")
        month_str = now.strftime("%m")

        sequence = self.env['ir.sequence'].sudo().search([('code', '=', 'crm.commercial.lead')], limit=1)
        if not sequence:
            raise ValidationError(_("Sequence 'crm.commercial.lead' not found!"))

        step = getattr(sequence, 'number_increment', 1) or 1
        loc = ""
        number = 1

        location_id = False
        if vals.get('work_center_id'):
            location_id = self.env['work.center.location'].browse(vals['work_center_id'])
        elif self and hasattr(self, 'work_center_id') and self.work_center_id:
            location_id = self.work_center_id
        else:
            location_id = self._get_work_center(vals)

        if location_id and not vals.get('work_center_id'):
            vals['work_center_id'] = location_id.id

        if location_id:
            loc = location_id.code or (location_id.name[:3].upper() if location_id.name else "")

        date_range = False
        if sequence.use_date_range and getattr(sequence, 'use_location_wise', False):
            if not location_id:
                raise ValidationError(_("Work Center is required to generate the sequence number. Please select a Work Center or Warehouse."))
            domain = [
                ('sequence_id', '=', sequence.id),
                ('date_from', '<=', now.date()),
                ('date_to', '>=', now.date()),
                ('work_center_id', '=', location_id.id)
            ]
            date_range = self.env['ir.sequence.date_range'].sudo().search(domain, limit=1)
            if not date_range:
                for dr in self.env['ir.sequence.date_range'].sudo().search([
                    ('sequence_id', '=', sequence.id),
                    ('work_center_id', '=', location_id.id)
                ]):
                    if dr.date_from and dr.date_to and dr.date_from.year == current_year and dr.date_from.month == current_month:
                        date_range = dr
                        break
            if not date_range:
                raise ValidationError(
                    _("No sequence date range configured for Work Center '%s' in sequence '%s'. "
                      "Please go to Settings > Sequences and add a line for '%s' with its Prefix (e.g. %s).")
                    % (location_id.name, sequence.name, location_id.name, (location_id.name[:3].upper() if location_id.name else "JED"))
                )
            loc = date_range.location_code or loc
            number = date_range.number_next_actual
            date_range.sudo().write({'number_next_actual': number + step})

        elif sequence.use_date_range:
            domain = [
                ('sequence_id', '=', sequence.id),
                ('date_from', '<=', now.date()),
                ('date_to', '>=', now.date())
            ]
            date_range = self.env['ir.sequence.date_range'].sudo().search(domain, limit=1)
            if not date_range:
                for dr in self.env['ir.sequence.date_range'].sudo().search([('sequence_id', '=', sequence.id)]):
                    if dr.date_from and dr.date_to and dr.date_from.year == current_year and dr.date_from.month == current_month:
                        date_range = dr
                        break
            if date_range:
                loc = date_range.location_code or loc
                number = date_range.number_next_actual
                date_range.sudo().write({'number_next_actual': number + step})
            else:
                number = sequence.number_next_actual
                sequence.sudo().write({'number_next_actual': number + step})

        else:
            number = sequence.number_next_actual
            sequence.sudo().write({'number_next_actual': number + step})

        raw_prefix = (sequence.prefix or "").strip()
        prefix, suffix = sequence._get_prefix_suffix()
        prefix = prefix or ""
        suffix = suffix or ""
        padding = sequence.padding
        has_date_tokens = "%(" in raw_prefix or "%(" in (sequence.suffix or "")
        include_loc = bool(date_range or getattr(sequence, 'use_location_wise', False))
        loc_part = loc if include_loc else ""
        if prefix and loc_part and loc_part.startswith(prefix):
            loc_part = loc_part[len(prefix):]
        date_part = (
            ""
            if (has_date_tokens or (not sequence.use_date_range and not getattr(sequence, 'use_location_wise', False)))
            else f"{year_str}{month_str}"
        )

        def _format_seq(num):
            return f"{prefix}{loc_part}{date_part}{str(num).zfill(padding)}{suffix}"

        seq = _format_seq(number)

        while self.sudo().search([('lead_no', '=', seq)], limit=1):
            number += step
            if date_range:
                date_range.sudo().write({'number_next_actual': number + step})
            else:
                sequence.sudo().write({'number_next_actual': number + step})
            seq = _format_seq(number)

        return seq

    @api.model_create_multi
    def create(self, vals_list):
        user_region = (
            self.env.user.crm_commercial_region_id
            if not self.env.su and not self.env.context.get("ignore_region_filter")
            else False
        )
        for vals in vals_list:
            if user_region:
                vals["region_id"] = user_region.id
            if vals.get("lead_no", _("New")) == _("New"):
                vals["lead_no"] = self._generate_lead_sequence(vals)

        records = super(CrmCommercialLead, self).create(vals_list)

        Partner = self.env["res.partner"]

        for rec in records:
            partner = rec.partner_id or rec.existing_partner_id

            # For Lead type, create a partner if one is not already linked.
            if not partner and rec._is_lead_customer_type_record(rec.customer_type_id):
                company_name = (rec.company_name or "").strip()
                custom_partner = (rec.custom_partner or "").strip()
                partner = Partner.create({
                    "name": company_name or custom_partner or rec.name,
                    "company_name": rec.company_name or False,
                    "phone": rec.phone_number or False,
                    "is_company": bool(company_name),
                    "customer_city_id": rec.city_id.id or False,
                    "street": rec.street or False,
                    "street2": rec.street2 or False,
                    "district_id": rec.district.id or False,
                    "state_id": rec.state_id.id or False,
                    "zip": rec.zip or False,
                    "region_id": rec.region_id.id or False,
                    "mobile": rec.phone or False,
                    "email": rec.email or False,
                    "partner_type_hhs": "customer",
                    "sub_partner_type": "crm_lead",
                    "country_id": rec.country_id.id or False,
                    "user_id": rec.assigned_id.id if rec.assigned_id else self.env.user.id,
                })

                rec.existing_partner_id = partner

            # Update company details for an existing or newly created partner.
            rec._update_partner_company_details()

            if (rec.assigned_id and rec.assigned_id.lead_auto_approval) or self.env.user.lead_auto_approval:
                rec.state = "approved"
            # elif (
            #     rec.state == "draft"
            #     and rec._is_lead_approval_required()
            #     and not self.env.context.get("skip_auto_submit")
            #     and not self.env.context.get("approval_flow")
            # ):
            #     rec.with_context(approval_flow=True).action_submit_for_approval()

        return records

    def write(self, vals):
        if (
                "region_id" in vals
                and not self.env.su
                and not self.env.context.get("ignore_region_filter")
                and self.env.user.crm_commercial_region_id
        ):
            vals = dict(vals, region_id=self.env.user.crm_commercial_region_id.id)
        res = super(CrmCommercialLead, self).write(vals)
        if any(
                field in vals
                for field in (
                        "company_name",
                        "custom_partner",
                        "phone_number",
                        "partner_id",
                        "existing_partner_id",
                        "customer_type_id",
                )
        ):
            self._update_partner_company_details()
        return res

    # @api.model_create_multi
    # def create(self, vals_list):
    #     for vals in vals_list:
    #         if vals.get("lead_no", _("New")) == _("New"):
    #             vals["lead_no"] = self.env["ir.sequence"].next_by_code(
    #                 "crm.commercial.lead"
    #             ) or _("New")
    #     records = super(CrmCommercialLead, self).create(vals_list)
    #
    #     # added in vengatesh sep 22 2026
    #     if vals.get("customer_type_id"):
    #         customer_type_search = self.env["crm.commercial.customer.type"].search(
    #             [("id", "=", vals.get("customer_type_id"))], limit=1
    #         )
    #         if customer_type_search.name == "Lead":
    #             vals = {
    #                 "name": vals.get("custom_partner"),
    #                 "customer_city_id": self.env["res.city"]
    #                 .search([("id", "=", vals.get("city_id"))], limit=1)
    #                 .id,
    #                 "street": vals.get("street"),
    #                 "street2": vals.get("street2"),
    #                 "district_id": vals.get("district"),
    #                 "state_id": vals.get("state_id"),
    #                 "zip": vals.get("zip"),
    #                 "region_id": vals.get("region_id"),
    #                 "mobile": vals.get("phone"),
    #                 "email": vals.get("email"),
    #                 "partner_type_hhs": "customer",
    #                 "sub_partner_type": "crm_lead",
    #                 "country_id": self.env["res.country"]
    #                 .search([("id", "=", vals.get("country_id"))], limit=1)
    #                 .id,
    #             }
    #             partner = self.env["res.partner"].create(vals)
    #
    #
    #     for rec in records:
    #         if rec.assigned_id and rec.assigned_id.lead_auto_approval:
    #             rec.state = "approved"
    #
    #     return records

    @api.constrains("phone")
    def _check_phone_format(self):
        for rec in self:
            if rec.phone:
                digits_only = re.sub(r"\D", "", rec.phone)
                if len(digits_only) != 10:
                    raise ValidationError(
                        _("Phone number must contain exactly 10 digits.")
                    )

    @api.constrains("partner_id", "existing_partner_id", "phone", "phone_number")
    def _check_blocked_customer(self):
        for rec in self:
            rec._validate_not_blocked_customer(rec.partner_id)
            if rec.existing_partner_id and rec.existing_partner_id != rec.partner_id:
                rec._validate_not_blocked_customer(rec.existing_partner_id)
            for num in (rec.phone, rec.phone_number):
                if num:
                    blocked_partner = rec._find_blocked_customer_by_phone(num)
                    if blocked_partner:
                        rec._validate_not_blocked_customer(blocked_partner)


    def action_approve(self):
        self.write({"state": "approved"})

    def action_reject(self):
        self.write({"state": "rejected"})

    def _get_lead_quotation_type(self):
        """Resolve the Quotation Type dynamically without hardcoding a specific code."""
        QType = self.env["crm.commercial.quotation.type"].sudo()
        qtype = (
                QType.search([("name", "=ilike", "lead")], order="id asc", limit=1)
                or QType.search([("name", "ilike", "lead")], order="id asc", limit=1)
                or QType.search([("code", "ilike", "lead")], order="id asc", limit=1)
                or QType.search([("code", "=", "01")], order="id asc", limit=1)
                or QType.search([], order="id asc", limit=1)
        )
        if not qtype:
            raise UserError(
                _(
                    "No active Quotation Type found. Please create at least one "
                    "Quotation Type under Configuration > CRM Commercial Masters > Quotation Types."
                )
            )
        return qtype

    def action_convert_to_quotation(self):
        self.ensure_one()
        if not self.create_uid or self.create_uid.id != self.env.uid:
            raise UserError(
                _("Only the lead creator (%s) can convert this lead to a quotation.")
                % (self.create_uid.name or _("Unknown"))
            )
        existing_confirmed = self.env["crm.commercial.quotation"].sudo().search([
            ("lead_id", "=", self.id),
            ("state", "in", ["confirmed", "partially_delivered", "delivered"]),
        ], limit=1)
        if existing_confirmed:
            raise UserError(
                _("Lead %s already has a confirmed quotation (%s). You cannot create another quotation record for this lead.")
                % (self.lead_no or self.name, existing_confirmed.name)
            )
        partner = self.existing_partner_id
        # if not partner:
        #     partner = self.env["res.partner"].create(
        #         {
        #             "name": self.name,
        #             "email": self.email,
        #             "phone": self.phone,
        #             "street": self.street,
        #             "street2": self.street2,
        #             "city": self.city,
        #             "state_id": self.state_id.id if self.state_id else False,
        #             "zip": self.zip,
        #             "country_id": self.country_id.id if self.country_id else False,
        #         }
        #     )
        #     self.existing_partner_id = partner.id
        # oct 09 2026
        if not partner:
            Partner = self.env["res.partner"]

            domain = []
            if self.email:
                domain.append(("email", "=", self.email))
            if self.phone:
                domain.append(("mobile", "=", self.phone))

            existing_partner = False

            if self.email and self.phone:
                existing_partner = Partner.search(
                    [
                        "|",
                        ("email", "=", self.email),
                        ("mobile", "=", self.phone),
                    ],
                    limit=1,
                )
            elif self.email:
                existing_partner = Partner.search([("email", "=", self.email)], limit=1)
            elif self.phone:
                existing_partner = Partner.search(
                    [("mobile", "=", self.phone)], limit=1
                )

            if existing_partner:
                partner = existing_partner
            else:
                company_name = (self.company_name or "").strip()
                custom_partner = (self.custom_partner or "").strip()
                partner = Partner.create(
                    {
                        "name": self.partner_id.name if self.partner_id else (company_name or custom_partner or self.name),
                        "company_name": self.company_name or False,
                        "is_company": bool(company_name),
                        "phone": self.phone or False,
                        "email": self.email,
                        "mobile": self.phone_number,
                        "street": self.street,
                        "street2": self.street2,
                        "customer_city_id": self.city_id.id if self.city_id else False,
                        "city": self.city,
                        "district_id": self.district.id if self.district else False,
                        "region_id": self.region_id.id if self.region_id else False,
                        "state_id": self.state_id.id if self.state_id else False,
                        "zip": self.zip,
                        "country_id": self.country_id.id if self.country_id else False,
                        "partner_type_hhs": "customer",
                        "sub_partner_type": "crm_lead",
                        "user_id": self.assigned_id.id if self.assigned_id else self.env.user.id,
                    }
                )

            self.existing_partner_id = partner.id
        # vals = {
        #     'quotation_type_id': self.lead_no,
        #     'lead_id': self.id,
        # }
        quotation_type = self._get_lead_quotation_type()
        quotation = (
            self.env["crm.commercial.quotation"]
            .with_context(skip_validation=True)
            .create(
                {
                    "quotation_type_id": quotation_type.id,
                    "lead_id": self.id,
                    "lead_no": self.lead_no,
                    "partner_id": partner.id,
                    "to_name": (self.custom_partner or "").strip() or partner.name,
                    "email": self.email,
                    "phone": self.phone,
                    "street": self.street,
                    "street2": self.street2,
                    "city_id": self.city_id.id if self.city_id else False,
                    "city": self.city,
                    "state_id": self.state_id.id if self.state_id else False,
                    # "district": self.district,
                    "district": self.district.id if self.district else False,
                    "region_id": self.region_id.id if self.region_id else False,
                    "country_id": self.country_id.id if self.country_id else False,
                    "zip": self.zip,
                    "warehouse_id": self.warehouse_id.id,
                    "work_center_id": (
                        self._get_city_work_center(self.city_id).id
                        if self._get_city_work_center(self.city_id)
                        else (self.work_center_id.id if self.work_center_id else False)
                    ),
                    "assigned_id": self.assigned_id.id,
                    "expected_confirmation_date": self.expected_confirmation_date,
                    "capacity": [(6, 0, self.capacity.ids)] if self.capacity else False,
                    "category_id": self.product_group_id.id if self.product_group_id else False,
                    "product_category_ids": [(6, 0, self.product_category_ids.ids)] if self.product_category_ids else False,
                    "project_category_id": self.project_category_id.id if self.project_category_id else False,
                    "company_name": self.company_name if self.company_name else False,
                    "phone_number": self.phone_number if self.phone_number else False,
                    # "project_category_id": (
                    #     self.project_category_id.id
                    #     if self.project_category_id
                    #     else False
                    # ),
                    "project_name": self.name,
                    "tag_ids": [(6, 0, self.tag_ids.ids)],
                }
            )
        )
        # project_category_id = self.env["crm.commercial.lead"].search(
        #     [("product_category_id", "=", self.project_category_id.id)],
        #     limit=1,
        # )
        # project_category_id.update({"product_category_id":project_category_id})
        # print("==============================", self.product_category_id)
        # print("==============================", self.project_category_id)
        # quotation_type_id = self.env['crm.commercial.quotation.type'].search([('code', '=', '01')], limit=1)
        # quotation.update({"quotation_type_id": quotation_type_id, })
        self.state = "converted"
        return {
            "type": "ir.actions.act_window",
            "name": _("Commercial Quotation"),
            "res_model": "crm.commercial.quotation",
            "res_id": quotation.id,
            "view_mode": "form",
            "target": "current",
        }
