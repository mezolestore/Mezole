from odoo import _, fields, models
from odoo.exceptions import UserError


class SellThroughReportLine(models.TransientModel):
    _name = 'sell.through.report.line'
    _description = 'Sell-Through Report Line'
    _order = 'rank, sku, id'
    _rec_name = 'product_id'

    wizard_id = fields.Many2one('sell.through.wizard', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='wizard_id.company_id')
    currency_id = fields.Many2one(related='wizard_id.currency_id')

    product_id = fields.Many2one('product.product', string='Product', readonly=True)
    sku = fields.Char(string='SKU', readonly=True)
    internal_reference = fields.Char(string='Internal Reference', readonly=True)
    category = fields.Char(string='Category', readonly=True)
    sub_category = fields.Char(string='Sub Category', readonly=True)
    vendor_id = fields.Many2one('res.partner', string='Vendor', readonly=True)

    purchased_qty = fields.Float(string='Purchased Qty (Period)', digits='Product Unit of Measure', readonly=True)
    sold_qty = fields.Float(string='Sold Qty', digits='Product Unit of Measure', readonly=True)
    stock_qty = fields.Float(string='Current Stock', digits='Product Unit of Measure', readonly=True)
    last_purchase_date = fields.Date(string='Last Purchase Date', readonly=True, aggregator='max')
    estimated_remaining = fields.Float(
        string='Estimated Remaining', digits='Product Unit of Measure', readonly=True,
        help='Purchased Qty in the period minus Sold Qty in the period (never below 0).')
    sell_through = fields.Float(
        string='Sell-Through %', readonly=True, aggregator='avg',
        help='Stored as a ratio (0.75 = 75%). Formula depends on the basis chosen in the wizard.')
    sales_per_day = fields.Float(string='Sales / Day', digits=(16, 2), readonly=True)
    rank = fields.Integer(string='Rank', readonly=True, aggregator='min')
    status = fields.Selection(
        [('fast', 'FAST'), ('medium', 'MEDIUM'), ('slow', 'SLOW')],
        string='Status', readonly=True)

    mrp = fields.Float(string='MRP', digits='Product Price', readonly=True, aggregator='avg')
    cost = fields.Float(string='Cost', digits='Product Price', readonly=True, aggregator='avg')
    sale_price = fields.Float(string='Sale Price', digits='Product Price', readonly=True, aggregator='avg')

    def action_export_xlsx(self):
        """Header button on the list view: export the report the user is looking at."""
        wizard = self.wizard_id[:1]
        if not wizard:
            wizard = self.env['sell.through.wizard'].browse(
                self.env.context.get('sell_through_wizard_id')).exists()
        if not wizard:
            raise UserError(_('Open the report from Inventory > Reporting > Sell-Through Report first.'))
        return wizard._action_download()
