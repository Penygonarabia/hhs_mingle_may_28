# -*- coding: utf-8 -*-
from odoo import fields, models, api, _
from odoo.exceptions import UserError


class ApprovalCacheInvalidationMixin(models.AbstractModel):
    _name = 'crm.approval.rule.cache.mixin'
    _description = 'Invalidate ir.rule caches when approval config changes'

    def _refresh_approval_security(self):
        self.env['ir.rule'].clear_caches()
        if 'res.users' in self.env:
            self.env['res.users'].sudo()._sync_crm_approver_groups()

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self._refresh_approval_security()
        return records

    def write(self, vals):
        res = super().write(vals)
        self._refresh_approval_security()
        return res

    def unlink(self):
        res = super().unlink()
        self._refresh_approval_security()
        return res

class ModelApprovalInherit(models.Model):
    _name = 'model.approval'
    _inherit = ['model.approval', 'crm.approval.rule.cache.mixin']

    model_id = fields.Many2one(
        'ir.model',
        string='Model',
        domain="[('model', 'in', ['sale.order', 'purchase.order', 'account.move', 'account.payment', 'service.sale.order', 'crm.commercial.lead', 'crm.commercial.quotation','loyalty.points.activation','loyalty.points.deactivate'])]",
        required=True,
        ondelete='cascade'
    )

class ApprovalCacheSync(models.Model):
    _name = 'approval.approval'
    _inherit = ['approval.approval', 'crm.approval.rule.cache.mixin']


class ApprovalLineCacheSync(models.Model):
    _name = 'approval.approval.line'
    _inherit = ['approval.approval.line', 'crm.approval.rule.cache.mixin']


# class ApprovalLineUserCacheSync(models.Model):
#     _name = 'approval.approval.line.user'
#     _inherit = ['approval.approval.line.user', 'crm.approval.rule.cache.mixin']

class CrmCommercialQuotationApprovedUserSequence(models.Model):
    """Runtime user sequence copied from approval.approval.line for a quotation level."""
    _name = 'crm.commercial.quotation.approved.user.sequence'
    _description = 'Quotation Approval Line User Sequence'
    _order = 'sequence, id'

    approved_line_id = fields.Many2one(
        'crm.commercial.quotation.approved',
        string='Approval Line',
        required=True,
        ondelete='cascade',
    )
    user_id = fields.Many2one('res.users', string='User', required=True, ondelete='cascade')
    sequence = fields.Integer(string='Sequence', default=1)


class CrmCommercialQuotationApproved(models.Model):
    _name = 'crm.commercial.quotation.approved'
    _description = 'Quotation Approval Line'
    _order = 'approval_level, sequence, id'

    quotation_id = fields.Many2one('crm.commercial.quotation', ondelete='cascade', required=True)
    approval_level = fields.Integer(string='Level')
    quotation_approval_id = fields.Many2one('approval.approval', string='Quotation Approval')
    sequence = fields.Integer(string='Sequence', default=1)
    user_ids = fields.Many2many('res.users', 'crm_quot_appr_line_user_rel', 'line_id', 'user_id', string='Allowed Users')
    group_ids = fields.Many2many('res.groups', 'crm_quot_appr_line_group_rel', 'line_id', 'group_id', string='Allowed Groups')
    approved_user_ids = fields.Many2many(
        'res.users',
        'crm_quot_appr_line_approved_user_rel',
        'approved_line_id',
        'user_id',
        string='Users Who Approved',
        copy=False,
    )
    user_sequence_ids = fields.One2many(
        'crm.commercial.quotation.approved.user.sequence',
        'approved_line_id',
        string='User Approval Order',
    )
    state = fields.Boolean('Approved', default=False)
    approved_date = fields.Datetime(string='Approved Date')
    approved_id = fields.Many2one('res.users', string='Approved By')


class CrmCommercialQuotationReject(models.TransientModel):
    _name = 'crm.commercial.quotation.reject'
    _description = 'Quotation Reject Wizard'

    quotation_id = fields.Many2one('crm.commercial.quotation', required=True)
    reason = fields.Text(required=True)

    def action_reject(self):
        self.ensure_one()
        quotation = self.quotation_id
        if not quotation.is_approval_reject_button:
            raise UserError(_('You are not allowed to reject this quotation.'))
        quotation.with_context(approval_flow=True).write({
            'state': 'rejected',
            'is_rejected': True,
            'reject_date': fields.Datetime.now(),
            'rejected_user_id': self.env.user.id,
            'reject_reason': self.reason,
            'user_ids': [(5, 0, 0)],
            'group_ids': [(5, 0, 0)],
            'current_waiting_approval_line_id': False,
            'next_approval_level': False,
        })
        quotation._clear_approval_activities()
        quotation._log_audit('Quotation Rejected',
                             _('Rejected by %s. Reason: %s') % (self.env.user.name, self.reason))
        quotation._notify_salesman(_('Quotation %s was rejected by %s.<br/>Reason: %s')
                                   % (quotation.name, self.env.user.name, self.reason))
        return {'type': 'ir.actions.act_window_close'}


class CrmCommercialLeadApproved(models.Model):
    _name = 'crm.commercial.lead.approved'
    _description = 'Lead Approval Line'
    _order = 'approval_level, sequence, id'

    lead_id = fields.Many2one('crm.commercial.lead', ondelete='cascade', required=True)
    approval_level = fields.Integer(string='Level')
    sequence = fields.Integer(string='Sequence', default=1)
    user_ids = fields.Many2many('res.users', 'crm_lead_appr_line_user_rel', 'line_id', 'user_id', string='Allowed Users')
    group_ids = fields.Many2many('res.groups', 'crm_lead_appr_line_group_rel', 'line_id', 'group_id', string='Allowed Groups')
    state = fields.Boolean('Approved', default=False)
    approved_date = fields.Datetime(string='Approved Date')
    approved_id = fields.Many2one('res.users', string='Approved By')


class CrmCommercialLeadReject(models.TransientModel):
    _name = 'crm.commercial.lead.reject'
    _description = 'Lead Reject Wizard'

    lead_id = fields.Many2one('crm.commercial.lead', required=True)
    reason = fields.Text(required=True)

    def action_reject(self):
        self.ensure_one()
        lead = self.lead_id
        if not lead.is_approval_reject_button:
            raise UserError(_('You are not allowed to reject this lead.'))
        lead.with_context(approval_flow=True).write({
            'state': 'rejected',
            'is_rejected': True,
            'reject_date': fields.Datetime.now(),
            'rejected_user_id': self.env.user.id,
            'reject_reason': self.reason,
            'user_ids': [(5, 0, 0)],
            'group_ids': [(5, 0, 0)],
        })
        lead._clear_approval_activities()
        lead._notify_salesman(
            _('Lead %s was rejected by %s.<br/>Reason: %s')
            % (lead.lead_no or lead.name, self.env.user.name, self.reason)
        )
        return {'type': 'ir.actions.act_window_close'}
