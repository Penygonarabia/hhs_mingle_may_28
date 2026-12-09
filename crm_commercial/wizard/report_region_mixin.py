# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ReportRegionMixin(models.AbstractModel):
    """Region selection shared by the CRM Commercial report wizards.

    CRM Commercial users with a region can pick only that region. Everyone
    else (and commercial users without a region) can pick any region.
    """
    _name = 'crm.commercial.report.region.mixin'
    _description = 'CRM Commercial Report Region Mixin'

    region_id = fields.Many2one(
        'res.region', string='Region',
        # Evaluated on the server for the current user
        domain=lambda self: self._get_region_domain(),
        default=lambda self: self._get_user_restricted_region())

    restrict_customer_salesman_id = fields.Many2one(
        'res.users',
        string='Restricted Customer Salesman',
        compute='_compute_restrict_customer_salesman_id',
        default=lambda self: self._default_restrict_customer_salesman_id(),
    )

    @api.model
    def _default_restrict_customer_salesman_id(self):
        if (
            self.env['res.config.settings']._is_customer_restricted_by_salesman()
            and self.env.user.is_salesman
        ):
            return self.env.user.id
        return False

    @api.depends_context('uid')
    def _compute_restrict_customer_salesman_id(self):
        restricted = (
            self.env['res.config.settings']._is_customer_restricted_by_salesman()
            and self.env.user.is_salesman
        )
        for wizard in self:
            wizard.restrict_customer_salesman_id = self.env.user.id if restricted else False

    @api.model
    def _get_user_restricted_region(self):
        """Region the current user is limited to; empty when unrestricted."""
        user = self.env.user
        if user.is_crm_commercial_user:
            return user.crm_commercial_region_id
        return self.env['res.region']

    @api.model
    def _get_region_domain(self):
        restricted = self._get_user_restricted_region()
        return [('id', '=', restricted.id)] if restricted else []

    @api.model
    def _get_restricted_partner_domain(self, base_domain):
        domain = list(base_domain)
        if (
            self.env['res.config.settings']._is_customer_restricted_by_salesman()
            and self.env.user.is_salesman
        ):
            domain.append(('user_id', '=', self.env.user.id))
        return domain

    @api.constrains('region_id')
    def _check_region_allowed(self):
        restricted = self._get_user_restricted_region()
        for wizard in self:
            if restricted and wizard.region_id and wizard.region_id != restricted:
                raise ValidationError(
                    _('You can only run this report for the region %s.') % restricted.display_name)
