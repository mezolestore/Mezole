from odoo import fields, models


class StockValuationLayer(models.Model):
    _inherit = 'stock.valuation.layer'

    date_done = fields.Datetime(
        string='Effective Date',
        related='stock_move_id.picking_id.date_done',
        store=True,
        index=True,
        readonly=True,
        help='Effective (validation) date of the transfer that created this valuation layer.',
    )
