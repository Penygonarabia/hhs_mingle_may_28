# -*- coding: utf-8 -*-
from datetime import datetime
from lxml import etree
from odoo import fields, models, api, _
from odoo.osv import expression
from odoo.exceptions import ValidationError


class CrmCommercialSaleOrder(models.Model):
    _name = 'crm.commercial.sale.order'
    _description = 'CRM Commercial Sale Order'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(
        string='Order No',
        required=True,
        readonly=True,
        default=lambda self: _('New'),
        copy=False,
        index=True
    )
    quotation_id = fields.Many2one('crm.commercial.quotation', string='Quotation', readonly=True, index=True)
    quotation_no = fields.Char(string='Quotation No', readonly=True)
    quotation_type_id = fields.Many2one('crm.commercial.quotation.type', string='Quotation Type', readonly=True)
    company_name=fields.Char(string='Company', readonly=True)

    @api.model
    def get_view(self, view_id=None, view_type='form', **options):
        res = super().get_view(view_id=view_id, view_type=view_type, **options)
        if view_type == 'form' and res.get('arch'):
            doc = etree.fromstring(res['arch'])
            for node in doc.xpath("//page[@name='items_tab']//field[@name='product_id']"):
                node.set('context', "{'crm_commercial_code': True}")
            for node in doc.xpath("//page[@name='costing_summary_tab']"):
                node.set("invisible", "not allow_cost_rights")
                if not doc.xpath("//field[@name='allow_cost_rights']"):
                    notebook = node.getparent()
                    if notebook is not None and notebook.getparent() is not None:
                        sheet = notebook.getparent()
                        sheet.insert(
                            list(sheet).index(notebook),
                            etree.Element("field", name="allow_cost_rights", invisible="1"),
                        )
            res['arch'] = etree.tostring(doc, encoding='unicode')
        return res

    @api.model
    def _get_partner_domain(self):
        if (
            self.env["res.config.settings"]._is_customer_restricted_by_salesman()
            and self.env.user.is_salesman
        ):
            return [("user_id", "=", self.env.user.id)]
        return []

    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        index=True,
        domain=lambda self: self._get_partner_domain(),
    )
    to_name = fields.Char(string='To', readonly=True)
    email = fields.Char(string='Email', readonly=True)
    phone = fields.Char(string='Phone', readonly=True)
    phone_number = fields.Char(string="Phone Number",readonly=True)


    # 20261121 Gokul Region
    def _auto_init(self):
        # Drop legacy FK constraints if region_id was previously pointing to res_country_state
        # and convert column district to integer if it was character varying
        try:
            self.env.cr.execute(r"""
                DO $$
                BEGIN
                    IF EXISTS (
                        SELECT 1 FROM pg_constraint
                        WHERE conname = 'crm_commercial_sale_order_region_id_fkey'
                    ) THEN
                        ALTER TABLE crm_commercial_sale_order DROP CONSTRAINT crm_commercial_sale_order_region_id_fkey;
                    END IF;
                    IF EXISTS (
                        SELECT 1 FROM pg_constraint
                        WHERE conname = 'crm_commercial_sale_order_line_region_id_fkey'
                    ) THEN
                        ALTER TABLE crm_commercial_sale_order_line DROP CONSTRAINT crm_commercial_sale_order_line_region_id_fkey;
                    END IF;
                    IF EXISTS (
                        SELECT 1 FROM pg_constraint
                        WHERE conname = 'crm_commercial_delivery_schedule_region_id_fkey'
                    ) THEN
                        ALTER TABLE crm_commercial_delivery_schedule DROP CONSTRAINT crm_commercial_delivery_schedule_region_id_fkey;
                    END IF;

                    -- Convert column district in crm_commercial_sale_order to integer if it was character varying
                    IF EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'crm_commercial_sale_order'
                          AND column_name = 'district'
                          AND data_type = 'character varying'
                    ) THEN
                        ALTER TABLE crm_commercial_sale_order
                        ALTER COLUMN district TYPE integer
                        USING (
                            CASE
                                WHEN district ~ '^[0-9]+$' THEN district::integer
                                WHEN district ~ '[0-9]+' THEN (regexp_replace(district, '[^0-9]', '', 'g'))::integer
                                ELSE NULL
                            END
                        );
                    END IF;
                END $$;
            """)
        except Exception:
            pass

        res = super(CrmCommercialSaleOrder, self)._auto_init()

        try:
            self.env.cr.execute(r"""
                DO $$
                BEGIN
                    IF EXISTS (
                        SELECT 1 FROM information_schema.tables
                        WHERE table_name = 'res_state_district'
                    ) THEN
                        -- Clean up any district values that do not exist in res_state_district
                        UPDATE crm_commercial_sale_order
                        SET district = NULL
                        WHERE district IS NOT NULL AND district NOT IN (SELECT id FROM res_state_district);

                        -- Backfill district from quotation if NULL
                        UPDATE crm_commercial_sale_order so
                        SET district = q.district
                        FROM crm_commercial_quotation q
                        WHERE so.quotation_id = q.id
                          AND q.district IS NOT NULL
                          AND so.district IS NULL
                          AND q.district IN (SELECT id FROM res_state_district);
                    END IF;

                    IF EXISTS (
                        SELECT 1 FROM information_schema.tables
                        WHERE table_name = 'res_region'
                    ) THEN
                        -- Clean up any region_id values that do not exist in res_region
                        UPDATE crm_commercial_sale_order
                        SET region_id = NULL
                        WHERE region_id IS NOT NULL AND region_id NOT IN (SELECT id FROM res_region);

                        -- Backfill region_id from quotation if available
                        UPDATE crm_commercial_sale_order so
                        SET region_id = q.region_id
                        FROM crm_commercial_quotation q
                        WHERE so.quotation_id = q.id
                          AND q.region_id IS NOT NULL
                          AND q.region_id IN (SELECT id FROM res_region)
                          AND so.region_id IS NULL;
                    END IF;
                END $$;
            """)
        except Exception:
            pass
        return res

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
        if user.is_salesman:
            salesman_dom = [("partner_id.user_id", "=", user.id)]
            return expression.AND([dom, salesman_dom]) if dom else salesman_dom
        is_manager = user.has_group("crm_commercial.group_crm_commercial_manager") or user.has_group("base.group_system")
        if not is_manager:
            user_dom = [
                "|", "|",
                ("assigned_id", "=", user.id),
                ("assigned_id.reporting_manager_id", "=", user.id),
                ("create_uid", "=", user.id),
            ]
            dom = expression.AND([dom, user_dom]) if dom else user_dom
        return dom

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

    # Address fields from quotation
    street = fields.Char(string='Street 1', readonly=True)
    street2 = fields.Char(string='Street 2', readonly=True)
    city_id = fields.Many2one('res.city', string='City', readonly=True)
    city = fields.Char(string='City Name', readonly=True)
    district = fields.Many2one('res.state.district', string='District', readonly=True)

    region_id = fields.Many2one('res.region', string='Region', readonly=True)
    state_id = fields.Many2one('res.country.state', string='State', readonly=True)
    country_id = fields.Many2one('res.country', string='Country', readonly=True)
    zip = fields.Char(string='Zip Code', readonly=True)

    warehouse_id = fields.Many2one('stock.warehouse', string='Warehouse', required=True, index=True)
    work_center_id = fields.Many2one(
        'work.center.location',
        string='Work Center',
        compute='_compute_work_center_id',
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

    @api.depends('city_id', 'city_id.def_work_center_id', 'quotation_id', 'quotation_id.work_center_id', 'warehouse_id', 'partner_id')
    def _compute_work_center_id(self):
        for rec in self:
            city_wc = rec._get_city_work_center(rec.city_id)
            if city_wc:
                rec.work_center_id = city_wc
            elif not rec.work_center_id:
                rec.work_center_id = rec._get_work_center()
    assigned_id = fields.Many2one('res.users', string='Salesman', index=True, readonly=True)
    project_category_id = fields.Many2one('crm.commercial.project.category', string='Project Category', index=True,
                                          readonly=True)
    project_name = fields.Char(string='Project Name', index=True, readonly=True)

    consultant_id = fields.Many2one('crm.commercial.consultant', string='Consultant', readonly=True)
    developer = fields.Char(string='Developer', readonly=True)
    project_status_id = fields.Many2one('crm.commercial.project.status', string='Project Status', readonly=True)
    project_detail_status_id = fields.Many2one('crm.commercial.project.detail.status', string='Project Detail Status',
                                               readonly=True)
    tag_ids = fields.Many2many('crm.tag', string='Tags', readonly=True)

    date_order = fields.Date(string='Order Date', default=fields.Date.context_today, readonly=True)
    expiry_date = fields.Date(string='Expiry Date',index=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('confirmed', 'Confirmed'),
        ('partially_delivered', 'Partially Delivered'),
        ('delivered', 'Delivered'),
        ('cancelled', 'Cancelled')
    ], string='Status', default='confirmed', tracking=True, index=True)

    expected_gross_margin = fields.Float(string='Expected Gross Margin %', readonly=True)
    actual_gross_margin = fields.Float(string='Actual Gross Margin %', compute='_compute_actual_gross_margin',
                                       store=True)

    allow_cost_rights = fields.Boolean(
        string='Allow Cost Rights',
        compute='_compute_allow_cost_rights',
    )

    @api.depends('state')
    @api.depends_context('uid')
    def _compute_allow_cost_rights(self):
        allowed = bool(self.env.user.allow_cost_rights)
        for rec in self:
            rec.allow_cost_rights = allowed

    # Costing summary & totals from quotation
    total_selling_price = fields.Float(string='Total Selling Price (A)', readonly=True)
    total_cost = fields.Float(string='Total Cost (B)', readonly=True)
    total_supplier_support = fields.Float(string='Total Special Price Support (S)', readonly=True)
    total_dsi = fields.Float(string='Total DSI (C)', readonly=True)
    total_smc = fields.Float(string='Total SMC (D)', readonly=True)
    total_promo = fields.Float(string='Total Promo (E)', readonly=True)
    net_price = fields.Float(string='Net Price (X)', readonly=True)
    total_vat = fields.Float(string='Total VAT', readonly=True)
    total_amount = fields.Float(string='Total Amount', readonly=True)

    # Terms tabs from quotation
    payment_terms_tab = fields.Html(string='Payment Terms', readonly=True)
    warranty_terms_tab = fields.Html(string='Warranty Terms', readonly=True)
    salient_features_tab = fields.Html(string='Salient Features', readonly=True)
    settings_tab = fields.Html(string='Settings', readonly=True)

    line_ids = fields.One2many('crm.commercial.sale.order.line', 'order_id', string='Order Lines', readonly=True,
                               copy=True)
    delivery_schedule_ids = fields.One2many('crm.commercial.delivery.schedule', 'order_id', string='Delivery Schedules')
    audit_ids = fields.One2many('crm.commercial.sale.order.audit', 'order_id', string='Audit Log', readonly=True)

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
        quotation_id = vals.get("quotation_id") or (self and hasattr(self, "quotation_id") and self.quotation_id.id)
        if quotation_id:
            quo = self.env["crm.commercial.quotation"].browse(quotation_id)
            if hasattr(quo, "work_center_id") and quo.work_center_id:
                return quo.work_center_id
            if hasattr(quo, "lead_id") and quo.lead_id and hasattr(quo.lead_id, "work_center_id") and quo.lead_id.work_center_id:
                return quo.lead_id.work_center_id
            if hasattr(quo, "_get_work_center"):
                quo_wc = quo._get_work_center()
                if quo_wc:
                    return quo_wc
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
        partner_id = vals.get("partner_id") or (self and hasattr(self, "partner_id") and self.partner_id.id)
        if partner_id:
            partner = self.env["res.partner"].browse(partner_id)
            if hasattr(partner, "customer_city_id") and partner.customer_city_id:
                city_wc = self._get_city_work_center(partner.customer_city_id)
                if city_wc:
                    return city_wc
        if hasattr(self.env.user, "default_work_center_id") and self.env.user.default_work_center_id:
            return self.env.user.default_work_center_id[0]
        return False

    @api.model
    def _generate_sale_order_sequence(self, vals):
        now = datetime.now()
        current_month = now.month
        current_year = now.year
        year_str = now.strftime("%y")
        month_str = now.strftime("%m")

        sequence = self.env['ir.sequence'].sudo().search([('code', '=', 'crm.commercial.sale.order')], limit=1)
        if not sequence:
            raise ValidationError(_("Sequence 'crm.commercial.sale.order' not found!"))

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

        while self.sudo().search([('name', '=', seq)], limit=1):
            number += step
            if date_range:
                date_range.sudo().write({'number_next_actual': number + step})
            else:
                sequence.sudo().write({'number_next_actual': number + step})
            seq = _format_seq(number)

        return seq

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            for k, v in list(vals.items()):
                if hasattr(v, '_name') and hasattr(v, 'id'):
                    vals[k] = v.id if v else False
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self._generate_sale_order_sequence(vals)
        return super(CrmCommercialSaleOrder, self).create(vals_list)

    def write(self, vals):
        for k, v in list(vals.items()):
            if hasattr(v, '_name') and hasattr(v, 'id'):
                vals[k] = v.id if v else False
        return super(CrmCommercialSaleOrder, self).write(vals)

    @api.depends('line_ids', 'line_ids.delivered_cost', 'line_ids.delivered_amount')
    def _compute_actual_gross_margin(self):
        for order in self:
            tot_delivered_rev = sum(line.delivered_amount for line in order.line_ids)
            tot_delivered_cost = sum(line.delivered_cost for line in order.line_ids)
            if tot_delivered_rev > 0:
                order.actual_gross_margin = ((tot_delivered_rev - tot_delivered_cost) / tot_delivered_rev) * 100.0
            else:
                order.actual_gross_margin = order.expected_gross_margin

    def _log_audit(self, title, notes):
        for rec in self:
            self.env['crm.commercial.sale.order.audit'].create({
                'order_id': rec.id,
                'user_id': self.env.user.id,
                'title': title,
                'notes': notes,
                'state': rec.state,
            })

    def _update_delivery_state(self):
        for order in self:
            if order.state == 'cancelled':
                continue
            schedules = order.delivery_schedule_ids
            if not schedules:
                target_state = 'confirmed'
            else:
                all_delivered = all(
                    s.status == 'delivered' or (s.qty_to_deliver > 0 and s.delivered_qty >= s.qty_to_deliver) for s in
                    schedules)
                any_delivered = any(s.status == 'delivered' or s.delivered_qty > 0 for s in schedules)
                if all_delivered:
                    target_state = 'delivered'
                elif any_delivered:
                    target_state = 'partially_delivered'
                else:
                    target_state = 'confirmed'

            if order.state != target_state:
                old_state = order.state
                order.state = target_state
                state_dict = dict(self._fields['state'].selection)
                order._log_audit(
                    title='Order Status Updated',
                    notes=f"Order status updated from {state_dict.get(old_state, old_state)} to {state_dict.get(target_state, target_state)} based on delivery schedules."
                )
                if order.quotation_id and order.quotation_id.state not in ('draft', 'rejected', 'cancelled', 'expired'):
                    if order.quotation_id.state != target_state:
                        order.quotation_id.state = target_state
                        order.quotation_id._log_audit(
                            'Quotation Status Updated',
                            f"Quotation status updated to {target_state} matching Sale Order {order.name} delivery progress."
                        )

    def action_extend_expiry(self, new_expiry_date, reason):
        self.ensure_one()
        old_date = self.expiry_date
        self.expiry_date = new_expiry_date
        self._log_audit(
            title='Expiry Date Extended',
            notes=f'Expiry extended from {old_date} to {new_expiry_date}. Reason: {reason}'
        )

    def action_open_expiry_extension(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'Extend Expiry Date',
            'res_model': 'crm.commercial.expiry.extension.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_order_id': self.id},
        }


class CrmCommercialSaleOrderLine(models.Model):
    _name = 'crm.commercial.sale.order.line'
    _description = 'CRM Commercial Sale Order Line'

    order_id = fields.Many2one('crm.commercial.sale.order', string='Order', ondelete='cascade', index=True)
    quotation_line_id = fields.Many2one('crm.commercial.quotation.line', string='Quotation Line', readonly=True)
    name = fields.Text(string='Description / Part Name', readonly=True)

    product_group_id = fields.Many2one(
        'product.category',
        string='Product Category',
        readonly=True
    )
    product_category_id = fields.Many2one(
        'product.category',
        string='Product Group',
        readonly=True
    )
    sale_type_id = fields.Many2one(
        'crm.commercial.sale.type',
        string='Sale Type',
        related='quotation_line_id.sale_type_id',
        store=True,
        readonly=True,
    )
    delivered_qty=fields.Integer(string="Delivered Qty")
    product_id = fields.Many2one('product.product', string='Product', required=True, index=True, readonly=True)
    qty = fields.Float(string='Ordered Qty', default=1.0, required=True, readonly=True)

    delivered_qty = fields.Float(string='Delivered Qty', compute='_compute_delivered_qty', store=True)
    pending_qty = fields.Float(string='Pending Qty', compute='_compute_pending_qty', store=True)

    unit_cost = fields.Float(string='Unit Cost', readonly=True)
    sale_price = fields.Float(string='Sale Price', readonly=True)
    discount_percent = fields.Float(string='Discount %', readonly=True)
    vat_amount = fields.Float(string='VAT', readonly=True)
    amount = fields.Float(string='Amount', readonly=True)

    delivered_cost = fields.Float(string='Actual Delivered Cost', default=0.0)
    delivered_amount = fields.Float(string='Actual Delivered Amount', default=0.0)

    schedule_ids = fields.One2many('crm.commercial.delivery.schedule', 'order_line_id', string='Schedules')

    @api.depends('schedule_ids', 'schedule_ids.delivered_qty')
    def _compute_delivered_qty(self):
        for line in self:
            line.delivered_qty = sum(sched.delivered_qty for sched in line.schedule_ids)

    @api.depends('qty', 'delivered_qty')
    def _compute_pending_qty(self):
        for line in self:
            line.pending_qty = line.qty - line.delivered_qty

    delivered_entry_ids = fields.One2many(
        'crm.commercial.delivered.qty', 'order_line_id', string='Delivery Schedule Entries')

    def action_open_deliver_wizard(self):
        self.ensure_one()
        view = self.env.ref('crm_commercial.view_crm_commercial_sale_order_line_delivery_form')
        return {
            'name': _('Schedule Delivery'),
            'type': 'ir.actions.act_window',
            'res_model': 'crm.commercial.sale.order.line',
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(view.id, 'form')],
            'target': 'new',
        }

    scheduled_total = fields.Float(string='Scheduled Qty', compute='_compute_scheduled_total')
    schedule_balance = fields.Float(string='Balance to Schedule', compute='_compute_scheduled_total')
    over_scheduled = fields.Boolean(compute='_compute_scheduled_total')

    @api.depends('qty', 'delivered_entry_ids.qty')
    def _compute_scheduled_total(self):
        for line in self:
            total = sum(line.delivered_entry_ids.mapped('qty'))
            line.scheduled_total = total
            line.schedule_balance = line.qty - total
            line.over_scheduled = total > line.qty


class CrmCommercialDeliverySchedule(models.Model):
    _name = 'crm.commercial.delivery.schedule'
    _description = 'Delivery Schedule'
    _order = 'scheduled_date, id'

    # def _auto_init(self):
    #     try:
    #         self.env.cr.execute("""
    #             DO $$
    #             BEGIN
    #                 IF EXISTS (
    #                     SELECT 1 FROM pg_constraint
    #                     WHERE conname = 'crm_commercial_delivery_schedule_region_id_fkey'
    #                 ) THEN
    #                     ALTER TABLE crm_commercial_delivery_schedule DROP CONSTRAINT crm_commercial_delivery_schedule_region_id_fkey;
    #                 END IF;
    #                 IF EXISTS (
    #                     SELECT 1 FROM information_schema.tables
    #                     WHERE table_name = 'res_region'
    #                 ) THEN
    #                     UPDATE crm_commercial_delivery_schedule
    #                     SET region_id = NULL
    #                     WHERE region_id IS NOT NULL AND region_id NOT IN (SELECT id FROM res_region);
    #                 END IF;
    #             END $$;
    #         """)
    #     except Exception:
    #         pass
    #     return super(CrmCommercialDeliverySchedule, self)._auto_init()

    order_id = fields.Many2one('crm.commercial.sale.order', string='Order', ondelete='cascade', index=True)
    order_line_id = fields.Many2one('crm.commercial.sale.order.line', string='Order Item', ondelete='cascade',
                                    required=True, index=True, readonly=True)
    product_id = fields.Many2one('product.product', related='order_line_id.product_id', string='Product', readonly=True,
                                 store=True)

    # Reporting & Analysis Dimensions (related to Order, Order Line, and Quotation)
    partner_id = fields.Many2one('res.partner', related='order_id.partner_id', string='Customer Name', readonly=True,
                                 store=True, index=True)
    customer_no = fields.Char(related='order_id.partner_id.ref', string='Customer No', readonly=True, store=True,
                              index=True)
    quotation_id = fields.Many2one('crm.commercial.quotation', related='order_id.quotation_id', string='Quotation',
                                   readonly=True, store=True, index=True)
    quotation_type_id = fields.Many2one('crm.commercial.quotation.type', related='order_id.quotation_type_id',
                                        string='Quotation Type', readonly=True, store=True, index=True)
    assigned_id = fields.Many2one('res.users', related='order_id.assigned_id', string='Salesman', readonly=True,
                                  store=True, index=True)
    warehouse_id = fields.Many2one('stock.warehouse', related='order_id.warehouse_id', string='Warehouse',
                                   readonly=True, store=True, index=True)
    region_id = fields.Many2one(
        'res.region',
        string='Region',
        compute='_compute_region_id',
        store=True,
        readonly=True,
        index=True,
    )

    @api.depends('order_id', 'order_id.region_id', 'order_id.city_id', 'order_id.quotation_id')
    def _compute_region_id(self):
        for rec in self:
            reg_id = False
            order = rec.order_id
            if order:
                order_reg = order.region_id
                if order_reg:
                    if getattr(order_reg, '_name', '') == 'res.region':
                        reg_id = order_reg.id
                    elif getattr(order_reg, '_name', '') == 'res.country.state':
                        city_reg = getattr(order.city_id, 'region_id', False) if order.city_id else False
                        quo_reg = getattr(order.quotation_id, 'region_id', False) if order.quotation_id else False
                        if city_reg and getattr(city_reg, '_name', '') == 'res.region':
                            reg_id = city_reg.id
                        elif quo_reg and getattr(quo_reg, '_name', '') == 'res.region':
                            reg_id = quo_reg.id
                        else:
                            found = self.env['res.region'].search([('name', '=ilike', order_reg.name)], limit=1)
                            if found:
                                reg_id = found.id
                if not reg_id and order.city_id and getattr(order.city_id, 'region_id', False):
                    city_reg = order.city_id.region_id
                    if getattr(city_reg, '_name', '') == 'res.region':
                        reg_id = city_reg.id
                if not reg_id and order.quotation_id and getattr(order.quotation_id, 'region_id', False):
                    quo_reg = order.quotation_id.region_id
                    if getattr(quo_reg, '_name', '') == 'res.region':
                        reg_id = quo_reg.id
            rec.region_id = reg_id
    city_id = fields.Many2one('res.city', related='order_id.city_id', string='City', readonly=True, store=True,
                              index=True)
    city_name = fields.Char(related='order_id.city', string='City Name', readonly=True, store=True)

    product_group_id = fields.Many2one('product.category', related='order_line_id.product_group_id', string='Group',
                                       readonly=True, store=True, index=True)
    product_category_id = fields.Many2one('product.category', related='order_line_id.product_category_id',
                                          string='Category', readonly=True, store=True, index=True)

    quotation_state = fields.Selection(related='order_id.quotation_id.state', string='Quotation Status', readonly=True,
                                       store=True, index=True)
    sale_order_state = fields.Selection(related='order_id.state', string='Sales Order Status', readonly=True,
                                        store=True, index=True)

    scheduled_date = fields.Date(string='Scheduled Date', required=True, index=True)
    qty_to_deliver = fields.Float(string='Qty to Deliver', required=True)
    delivered_qty = fields.Float(string='Delivered Qty', default=0.0)
    pending_qty = fields.Float(string='Pending Qty', compute='_compute_pending', store=True, readonly=True)
    status = fields.Selection([
        ('yet_to_deliver', 'Yet To Deliver'),
        ('delivered', 'Delivered')
    ], string='Status', default='yet_to_deliver', required=True, index=True)

    @api.depends('qty_to_deliver', 'delivered_qty')
    def _compute_pending(self):
        for rec in self:
            rec.pending_qty = rec.qty_to_deliver - rec.delivered_qty

    @api.onchange('delivered_qty', 'qty_to_deliver')
    def _onchange_delivered_qty(self):
        if self.delivered_qty >= self.qty_to_deliver and self.qty_to_deliver > 0:
            self.status = 'delivered'
        elif self.status == 'delivered' and self.delivered_qty < self.qty_to_deliver:
            self.status = 'yet_to_deliver'

    @api.onchange('status')
    def _onchange_status(self):
        if self.status == 'delivered' and self.delivered_qty < self.qty_to_deliver:
            self.delivered_qty = self.qty_to_deliver
        elif self.status == 'yet_to_deliver' and self.delivered_qty >= self.qty_to_deliver and self.qty_to_deliver > 0:
            self.delivered_qty = 0.0

    @api.model_create_multi
    def create(self, vals_list):
        records = super(CrmCommercialDeliverySchedule, self).create(vals_list)
        for rec in records:
            if rec.order_id:
                prod_name = rec.product_id.display_name or (
                        rec.order_line_id and rec.order_line_id.product_id.display_name) or 'Item'
                status_label = dict(rec._fields['status'].selection).get(rec.status, rec.status)
                rec.order_id._log_audit(
                    title='Delivery Schedule Added',
                    notes=f"Added delivery schedule for {prod_name}:\n"
                          f"- Scheduled Date: {rec.scheduled_date}\n"
                          f"- Qty to Deliver: {rec.qty_to_deliver}\n"
                          f"- Delivered Qty: {rec.delivered_qty}\n"
                          f"- Status: {status_label}"
                )
        records.mapped('order_id')._update_delivery_state()
        return records

    def write(self, vals):
        if len(self) == 1 and 'delivered_qty' not in vals:
            if vals.get('status') == 'delivered' and self.delivered_qty < self.qty_to_deliver:
                vals['delivered_qty'] = self.qty_to_deliver
            elif vals.get(
                    'status') == 'yet_to_deliver' and self.delivered_qty >= self.qty_to_deliver and self.qty_to_deliver > 0:
                vals['delivered_qty'] = 0.0

        for rec in self:
            changes = []
            if 'scheduled_date' in vals and str(vals['scheduled_date']) != str(rec.scheduled_date):
                changes.append(f"- Scheduled Date: {rec.scheduled_date} -> {vals['scheduled_date']}")
            if 'qty_to_deliver' in vals and vals['qty_to_deliver'] != rec.qty_to_deliver:
                changes.append(f"- Qty to Deliver: {rec.qty_to_deliver} -> {vals['qty_to_deliver']}")
            if 'delivered_qty' in vals and vals['delivered_qty'] != rec.delivered_qty:
                changes.append(f"- Delivered Qty: {rec.delivered_qty} -> {vals['delivered_qty']}")
            if 'status' in vals and vals['status'] != rec.status:
                old_status = dict(rec._fields['status'].selection).get(rec.status, rec.status)
                new_status = dict(rec._fields['status'].selection).get(vals['status'], vals['status'])
                changes.append(f"- Status: {old_status} -> {new_status}")

            if changes and rec.order_id:
                prod_name = rec.product_id.display_name or (
                        rec.order_line_id and rec.order_line_id.product_id.display_name) or 'Item'
                rec.order_id._log_audit(
                    title='Delivery Schedule Updated',
                    notes=f"Item: {prod_name}\n" + "\n".join(changes)
                )
        res = super(CrmCommercialDeliverySchedule, self).write(vals)
        self.mapped('order_id')._update_delivery_state()
        return res

    def unlink(self):
        orders = self.mapped('order_id')
        for rec in self:
            if rec.order_id:
                prod_name = rec.product_id.display_name or (
                        rec.order_line_id and rec.order_line_id.product_id.display_name) or 'Item'
                rec.order_id._log_audit(
                    title='Delivery Schedule Removed',
                    notes=f"Removed delivery schedule for item: {prod_name} (Scheduled: {rec.scheduled_date}, Qty: {rec.qty_to_deliver})"
                )
        res = super(CrmCommercialDeliverySchedule, self).unlink()
        orders._update_delivery_state()
        return res


class CrmCommercialSaleOrderAudit(models.Model):
    _name = 'crm.commercial.sale.order.audit'
    _description = 'Sale Order Audit Log'
    _order = 'create_date desc'

    order_id = fields.Many2one('crm.commercial.sale.order', string='Order', ondelete='cascade', index=True)
    user_id = fields.Many2one('res.users', string='User', readonly=True)
    title = fields.Char(string='Title', readonly=True)
    notes = fields.Text(string='Notes / Reason', readonly=True)
    state = fields.Char(string='Status', readonly=True)
