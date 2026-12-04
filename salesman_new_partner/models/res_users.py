from odoo import fields, models


class ResUsers(models.Model):
    _inherit = "res.users"

    # A second, independent declaration of the field salesman_type resolves the
    # same way. Kept because staging has it; see this module's manifest for why
    # the dependency it implies has to be declared.
    salesman_type_id = fields.Many2one(
        "salesman.type",
        string="Salesman Type",
        related="partner_id.salesman_type_id",
        store=True,
        readonly=False,
    )
