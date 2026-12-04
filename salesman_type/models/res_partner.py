from odoo import models, fields

class ResPartner(models.Model):
    _inherit = 'res.partner'
    
    salesman_type_id = fields.Many2one('salesman.type', string="Salesman Type")
