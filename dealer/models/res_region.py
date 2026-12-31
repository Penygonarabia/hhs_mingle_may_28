from odoo import models, fields

class ResRegion(models.Model):
    _inherit = 'res.region'

    # translate=True, matching base_territory's definition of this same
    # model. THREE modules declare res.region -- base_territory (OCA),
    # dealer and promoter -- and Odoo stores a translated Char as jsonb.
    # While the three disagreed, the column's TYPE was decided by whichever
    # module was upgraded last, and flipping it cascade-dropped every view
    # reading res_region.name (v_pbi_sales_sman_fact among them).
    name = fields.Char(string='Region Name', required=True, translate=True)
    code = fields.Char(string='Region Code')
    description = fields.Text(string='Description')
    partner_id = fields.Many2one('res.partner', string='Partner')
