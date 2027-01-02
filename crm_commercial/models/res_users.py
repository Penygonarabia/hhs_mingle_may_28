# -*- coding: utf-8 -*-
from odoo import fields, models, api, _
from odoo.exceptions import ValidationError


class ResUsers(models.Model):
    _inherit = "res.users"

    is_crm_commercial_user = fields.Boolean(
        string="CRM Commercial User",
        default=False,
        index=True,
        help="Enables CRM Commercial menus and access for this user.",
    )
    crm_commercial_region_id = fields.Many2one(
        "res.region", string="Region", help="Default region assigned to user."
    )
    crm_commercial_city_id = fields.Many2one(
        "res.city",
        string="City",
        domain="[('region_id', '=?', crm_commercial_region_id)]",
        help="Default city assigned to user.",
    )


    def _auto_init(self):
        # Ensure column types and constraints are compatible before ORM initializes fields
        self.env.cr.execute("""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'res_users' 
                      AND column_name = 'crm_commercial_city_id' 
                      AND data_type = 'character varying'
                ) THEN
                    ALTER TABLE res_users ALTER COLUMN crm_commercial_city_id TYPE integer USING NULL;
                END IF;
                IF EXISTS (
                    SELECT 1 FROM pg_constraint 
                    WHERE conname = 'res_users_crm_commercial_region_id_fkey'
                ) THEN
                    ALTER TABLE res_users DROP CONSTRAINT res_users_crm_commercial_region_id_fkey;
                END IF;
            END $$;
        """)
        return super(ResUsers, self)._auto_init()

    @api.onchange("crm_commercial_region_id")
    def _onchange_crm_commercial_region_id(self):
        if self.crm_commercial_region_id:
            if (
                self.crm_commercial_city_id
                and self.crm_commercial_city_id.region_id
                and self.crm_commercial_city_id.region_id != self.crm_commercial_region_id
            ):
                self.crm_commercial_city_id = False
            return {
                "domain": {
                    "crm_commercial_city_id": [
                        ("region_id", "=", self.crm_commercial_region_id.id)
                    ]
                }
            }
        return {"domain": {"crm_commercial_city_id": []}}

    @api.onchange("crm_commercial_city_id")
    def _onchange_crm_commercial_city_id(self):
        if self.crm_commercial_city_id and self.crm_commercial_city_id.region_id:
            self.crm_commercial_region_id = self.crm_commercial_city_id.region_id
    crm_commercial_default_warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Default Warehouse",
        domain="[('active', '=', True)]",
        help="Default active warehouse for user.",
    )
    reporting_manager_id = fields.Many2one(
        "res.users",
        string="Reporting Manager",
        domain="[('is_crm_commercial_user', '=', True)]",
        index=True,
        help="Reporting manager for approvals.",
    )

    # Permission Flags
    allow_cost_rights = fields.Boolean(
        string="Allow Cost Rights",
        help="Allows viewing original cost price from products and costing summaries.",
    )



    lead_auto_approval = fields.Boolean(
        string="Lead - Auto Approval", help="Automatically approves created leads."
    )
    quotation_auto_approval = fields.Boolean(
        string="Quotation - Auto Approval",
        help="Automatically approves created quotations on save.",
    )
    allow_edit_quotation = fields.Boolean(
        string="Allow to edit Quotation",
        help="Allows editing quotation regardless of status.",
    )
    allow_edit_quotation_desc = fields.Boolean(
        string="Allow to edit description in Quotation",
        help="Allows editing description field in quotation.",
    )
    allow_edit_terms_features = fields.Boolean(
        string="Allow to edit Payment / Warranty Terms & Salient Features",
        help="Allows editing terms and features tabs.",
    )
    allow_export_quotation = fields.Boolean(
        string="Allow export Quotation",
        help="Allows exporting quotation screen data to Excel.",
    )
    allow_edit_default_discount = fields.Boolean(
        string="Allow to edit Default Discount % (Product Category)",
        help="Allows editing discount % column in quotation grid.",
    )
    allow_edit_sale_price = fields.Boolean(
        string="Allow to Edit Sales Price in Quotation",
        help="Allows editing sales price column in quotation grid.",
    )
    discount_limit_percent = fields.Float(
        string="User Discount Limit %",
        default=0.0,
        help="Maximum discount percentage user is authorized to give (0-100).",
    )
    is_crm_lead_approver = fields.Boolean(
        string="CRM Lead Approver",
        compute="_compute_crm_approver_flags",
    )
    is_crm_quotation_approver = fields.Boolean(
        string="CRM Quotation Approver",
        compute="_compute_crm_approver_flags",
    )

    def _is_in_crm_approvals(self, approvals):
        """Return True when this user is configured on any line of the given approvals."""
        self.ensure_one()
        if not approvals:
            return False
        base_group = self.env.ref("base.group_user", raise_if_not_found=False)
        comm_user_group = self.env.ref(
            "crm_commercial.group_crm_commercial_user", raise_if_not_found=False
        )
        excluded_groups = {g.id for g in (base_group, comm_user_group) if g}
        effective_user_groups = set(self.groups_id.ids) - excluded_groups
        for line in approvals.sudo().mapped("approval_line_ids"):
            if self in line.user_ids or self in line.user_sequence_ids.mapped("user_id"):
                return True
            if line.group_ids and (set(line.group_ids.ids) & effective_user_groups):
                return True
        return False

    def _compute_crm_approver_flags(self):
        Lead = (
            self.env["crm.commercial.lead"].sudo()
            if "crm.commercial.lead" in self.env
            else None
        )
        Quote = (
            self.env["crm.commercial.quotation"].sudo()
            if "crm.commercial.quotation" in self.env
            else None
        )
        lead_approvals = (
            Lead._get_lead_approvals() if Lead is not None else self.env["approval.approval"]
        )
        quote_approvals = (
            Quote._get_quotation_approvals()
            if Quote is not None
            else self.env["approval.approval"]
        )
        for user in self:
            user.is_crm_lead_approver = user._is_in_crm_approvals(lead_approvals)
            user.is_crm_quotation_approver = user._is_in_crm_approvals(quote_approvals)

    @api.model
    def _sync_crm_approver_groups(self):
        """Keep internal Lead/Quotation approver menu groups in sync with approval rules."""
        if self.env.context.get("skip_approver_group_sync"):
            return
        Lead = (
            self.env["crm.commercial.lead"].sudo()
            if "crm.commercial.lead" in self.env
            else None
        )
        Quote = (
            self.env["crm.commercial.quotation"].sudo()
            if "crm.commercial.quotation" in self.env
            else None
        )
        base_group = self.env.ref("base.group_user", raise_if_not_found=False)
        comm_user_group = self.env.ref(
            "crm_commercial.group_crm_commercial_user", raise_if_not_found=False
        )
        excluded_ids = {g.id for g in (base_group, comm_user_group) if g}

        mapping = [
            (
                "crm_commercial.group_crm_lead_approver",
                Lead._get_lead_approvals() if Lead is not None else self.env["approval.approval"],
            ),
            (
                "crm_commercial.group_crm_quotation_approver",
                Quote._get_quotation_approvals() if Quote is not None else self.env["approval.approval"],
            ),
        ]
        for xmlid, approvals in mapping:
            grp = self.env.ref(xmlid, raise_if_not_found=False)
            if not grp:
                continue
            target_users = self.env["res.users"]
            for line in approvals.sudo().mapped("approval_line_ids"):
                target_users |= line.user_ids
                target_users |= line.user_sequence_ids.mapped("user_id")
                for app_grp in line.group_ids:
                    if app_grp.id not in excluded_ids:
                        target_users |= app_grp.users
            target_ids = sorted(set(target_users.filtered("active").ids))
            if sorted(grp.sudo().users.ids) != target_ids:
                grp.sudo().with_context(skip_approver_group_sync=True).write(
                    {"users": [(6, 0, target_ids)]}
                )

    is_locked_by_cron = fields.Boolean(
        string="Locked Due to Inactivity",
        default=False,
        readonly=True,
        help="Indicates if the user account was locked by the system due to pipeline inactivity.",
    )
    locked_date = fields.Datetime(string="Lockout Date", readonly=True)
    lock_reason = fields.Char(string="Lockout Reason", readonly=True)

    def action_unlock_user(self):
        for user in self:
            current_user = self.env.user
            is_manager = (
                user.reporting_manager_id
                and current_user.id == user.reporting_manager_id.id
            )
            is_admin = current_user.has_group(
                "crm_commercial.group_crm_commercial_manager"
            ) or current_user.has_group("base.group_system")
            if not (is_manager or is_admin):
                mgr_name = (
                    user.reporting_manager_id.name
                    if user.reporting_manager_id
                    else "Reporting Manager"
                )
                raise ValidationError(
                    _(
                        "Only the reporting manager (%s) or a CRM Commercial Manager can unlock this user account."
                    )
                    % mgr_name
                )

            user.write(
                {
                    "active": True,
                    "is_locked_by_cron": False,
                    "locked_date": False,
                    "lock_reason": False,
                }
            )
            if user.partner_id:
                user.partner_id.message_post(
                    body=_("User account unlocked by %s.") % current_user.name,
                    subject=_("Account Unlocked"),
                    message_type="notification",
                )

    @api.model_create_multi
    def create(self, vals_list):
        users = super(ResUsers, self).create(vals_list)
        group = self.env.ref(
            "crm_commercial.group_crm_commercial_user", raise_if_not_found=False
        )
        export_group = self.env.ref(
            "crm_commercial.group_allow_export_quotation", raise_if_not_found=False
        )

        for user in users:
            if group and user.is_crm_commercial_user:
                group.sudo().write({"users": [(4, user.id)]})
            if export_group and user.allow_export_quotation:
                export_group.sudo().write({"users": [(4, user.id)]})

        return users

    def write(self, vals):
        res = super(ResUsers, self).write(vals)

        if "is_crm_commercial_user" in vals:
            group = self.env.ref(
                "crm_commercial.group_crm_commercial_user", raise_if_not_found=False
            )
            if group:
                if vals.get("is_crm_commercial_user"):
                    group.sudo().write({"users": [(4, u.id) for u in self]})
                else:
                    manager_group = self.env.ref(
                        "crm_commercial.group_crm_commercial_manager",
                        raise_if_not_found=False,
                    )
                    for u in self:
                        group.sudo().write({"users": [(3, u.id)]})
                        if manager_group:
                            manager_group.sudo().write({"users": [(3, u.id)]})

        if "allow_export_quotation" in vals:
            export_group = self.env.ref(
                "crm_commercial.group_allow_export_quotation", raise_if_not_found=False
            )
            if export_group:
                if vals.get("allow_export_quotation"):
                    export_group.sudo().write({"users": [(4, u.id) for u in self]})
                else:
                    export_group.sudo().write({"users": [(3, u.id) for u in self]})
        if not self.env.context.get("skip_approver_group_sync") and any(
                k in ("groups_id", "active", "is_crm_commercial_user")
                or k.startswith(("sel_groups_", "in_group_"))
                for k in vals
        ):
            self._sync_crm_approver_groups()

        return res
