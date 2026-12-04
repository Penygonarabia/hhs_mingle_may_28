from odoo import models, fields

class ResUsers(models.Model):
    _inherit = 'res.users'
    
    # salesman_type_id = fields.Many2one('salesman.type',  readonly=False, string="Salesman Type")

    salesman_type_id = fields.Many2one('salesman.type', related='partner_id.salesman_type_id', readonly=False, string="Salesman Type")
