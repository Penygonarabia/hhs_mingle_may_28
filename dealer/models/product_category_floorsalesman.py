from odoo import fields, models


class ProductCategoryFloorSalesman(models.Model):
    _inherit = 'product.category'

    allowed_group_is_floorsalesman = fields.Boolean(
        string="Use for Floor Salesman",
        default=False,
    )