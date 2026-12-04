from odoo import models, fields

class SalesmanType(models.Model):
    _name = 'salesman.type'
    _description = 'Salesman Type'
    _rec_name = 'name1'

    _sql_constraints = [
        ('reference_uniq', 'unique (reference)', 'The Reference must be unique!')
    ]

    reference = fields.Char(string='Reference', required=True)
    name1 = fields.Char(string='Name1', required=True)
    name2 = fields.Char(string='Name2')
