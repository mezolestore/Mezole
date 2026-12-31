import io
from datetime import datetime, time, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.misc import xlsxwriter


class SellThroughWizard(models.TransientModel):
    _name = 'sell.through.wizard'
    _description = 'Sell-Through Report Wizard'

    def _default_date_from(self):
        return fields.Date.context_today(self) - timedelta(days=90)

    date_from = fields.Date(string='From', required=True, default=_default_date_from)
    date_to = fields.Date(string='To', required=True, default=fields.Date.context_today)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    warehouse_id = fields.Many2one(
        'stock.warehouse', string='Warehouse',
        domain="[('company_id', '=', company_id)]",
        help='Leave empty to include all warehouses of the company.')
    categ_ids = fields.Many2many(
        'product.category', string='Product Categories',
        help='Leave empty for all categories. Child categories are included.')
    product_scope = fields.Selection([
        ('purchased', 'Products received in the period'),
        ('moved', 'Products received or sold in the period'),
    ], string='Products', required=True, default='purchased')
    sell_through_basis = fields.Selection([
        ('stock', 'Sold / (Sold + Current Stock)'),
        ('purchased', 'Sold / Purchased in period'),
    ], string='Sell-Through Formula', required=True, default='stock')
    fast_threshold = fields.Float(string='FAST from (%)', default=75.0)
    medium_threshold = fields.Float(string='MEDIUM from (%)', default=50.0)
    line_ids = fields.One2many('sell.through.report.line', 'wizard_id')

    @api.constrains('date_from', 'date_to', 'fast_threshold', 'medium_threshold')
    def _check_values(self):
        for wizard in self:
            if wizard.date_from > wizard.date_to:
                raise ValidationError(_('"From" date must be before "To" date.'))
            if wizard.medium_threshold > wizard.fast_threshold:
                raise ValidationError(_('The MEDIUM threshold cannot be higher than the FAST threshold.'))

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_view_report(self):
        self.ensure_one()
        self._compute_lines()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Sell-Through %(from)s → %(to)s', **{'from': self.date_from, 'to': self.date_to}),
            'res_model': 'sell.through.report.line',
            'view_mode': 'list,pivot,graph',
            'views': [
                (self.env.ref('sell_through_report.sell_through_report_line_view_list').id, 'list'),
                (self.env.ref('sell_through_report.sell_through_report_line_view_pivot').id, 'pivot'),
                (self.env.ref('sell_through_report.sell_through_report_line_view_graph').id, 'graph'),
            ],
            'search_view_id': self.env.ref('sell_through_report.sell_through_report_line_view_search').id,
            'domain': [('wizard_id', '=', self.id)],
            'context': {'sell_through_wizard_id': self.id},
            'target': 'current',
        }

    def action_export_xlsx(self):
        self.ensure_one()
        self._compute_lines()
        return self._action_download()

    def _action_download(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'/sell_through_report/xlsx/{self.id}',
            'target': 'download',
        }

    # ------------------------------------------------------------------
    # Computation
    # ------------------------------------------------------------------
    def _utc_bounds(self):
        """Period as naive UTC datetimes [start, end), using the user's timezone."""
        tz = pytz.timezone(self.env.context.get('tz') or self.env.user.tz or 'UTC')
        start = tz.localize(datetime.combine(self.date_from, time.min)).astimezone(pytz.utc)
        end = tz.localize(datetime.combine(self.date_to + timedelta(days=1), time.min)).astimezone(pytz.utc)
        return start.replace(tzinfo=None), end.replace(tzinfo=None)

    def _location_clause(self, alias):
        """SQL condition (and params) restricting `alias` to internal locations of the scope."""
        if self.warehouse_id:
            return (f"({alias}.usage = 'internal' AND {alias}.parent_path LIKE %s)",
                    [self.warehouse_id.view_location_id.parent_path + '%'])
        return f"{alias}.usage = 'internal'", []

    def _fetch_move_data(self, start, end):
        """Purchased (net of vendor returns) and sold (net of customer returns) per product."""
        src_int, src_params = self._location_clause('src')
        dst_int, dst_params = self._location_clause('dst')
        query = f"""
            SELECT sml.product_id,
                   SUM(CASE WHEN src.usage = 'supplier' AND {dst_int} THEN sml.quantity_product_uom
                            WHEN {src_int} AND dst.usage = 'supplier' THEN -sml.quantity_product_uom
                            ELSE 0 END) AS purchased,
                   SUM(CASE WHEN {src_int} AND dst.usage = 'customer' THEN sml.quantity_product_uom
                            WHEN src.usage = 'customer' AND {dst_int} THEN -sml.quantity_product_uom
                            ELSE 0 END) AS sold
              FROM stock_move_line sml
              JOIN stock_location src ON src.id = sml.location_id
              JOIN stock_location dst ON dst.id = sml.location_dest_id
             WHERE sml.state = 'done'
               AND sml.company_id = %s
               AND sml.date >= %s AND sml.date < %s
               AND (src.usage IN ('supplier', 'customer') OR dst.usage IN ('supplier', 'customer'))
          GROUP BY sml.product_id
        """
        params = dst_params + src_params + src_params + dst_params + [self.company_id.id, start, end]
        self.env.cr.execute(query, params)
        return {pid: (purchased or 0.0, sold or 0.0) for pid, purchased, sold in self.env.cr.fetchall()}

    def _fetch_last_receipts(self, product_ids, end):
        """Latest vendor receipt (date, partner) on or before the end of the period."""
        if not product_ids:
            return {}
        dst_int, dst_params = self._location_clause('dst')
        query = f"""
            SELECT DISTINCT ON (sml.product_id) sml.product_id, sml.date, sp.partner_id
              FROM stock_move_line sml
              JOIN stock_location src ON src.id = sml.location_id
              JOIN stock_location dst ON dst.id = sml.location_dest_id
         LEFT JOIN stock_picking sp ON sp.id = sml.picking_id
             WHERE sml.state = 'done'
               AND sml.company_id = %s
               AND sml.product_id IN %s
               AND sml.date < %s
               AND src.usage = 'supplier' AND {dst_int}
          ORDER BY sml.product_id, sml.date DESC, sml.id DESC
        """
        self.env.cr.execute(query, [self.company_id.id, tuple(product_ids), end] + dst_params)
        return {pid: (date, partner_id) for pid, date, partner_id in self.env.cr.fetchall()}

    def _fetch_stock(self, product_ids):
        if not product_ids:
            return {}
        loc_clause, loc_params = self._location_clause('loc')
        query = f"""
            SELECT q.product_id, SUM(q.quantity)
              FROM stock_quant q
              JOIN stock_location loc ON loc.id = q.location_id
             WHERE q.company_id = %s
               AND q.product_id IN %s
               AND {loc_clause}
          GROUP BY q.product_id
        """
        self.env.cr.execute(query, [self.company_id.id, tuple(product_ids)] + loc_params)
        return dict(self.env.cr.fetchall())

    @api.model
    def _split_category(self, categ):
        """('Footwear', 'Men') from 'All / Footwear / Men' — the generic root 'All' is skipped."""
        if not categ:
            return '', ''
        chain = []
        while categ:
            chain.insert(0, categ)
            categ = categ.parent_id
        root_all = self.env.ref('product.product_category_all', raise_if_not_found=False)
        if len(chain) > 1 and chain[0] == root_all:
            chain = chain[1:]
        names = [c.name for c in chain]
        return names[0], ' / '.join(names[1:])

    def _status(self, ratio):
        pct = ratio * 100.0
        if pct >= self.fast_threshold:
            return 'fast'
        if pct >= self.medium_threshold:
            return 'medium'
        return 'slow'

    def _compute_lines(self):
        self.ensure_one()
        self.env['stock.move.line'].flush_model()
        self.env['stock.quant'].flush_model()
        self.line_ids.unlink()

        start, end = self._utc_bounds()
        moves = self._fetch_move_data(start, end)
        if self.product_scope == 'purchased':
            product_ids = [pid for pid, (purchased, _sold) in moves.items() if purchased > 0]
        else:
            product_ids = [pid for pid, (purchased, sold) in moves.items() if purchased or sold]

        Product = self.env['product.product'].with_context(active_test=False).with_company(self.company_id)
        domain = [('id', 'in', product_ids)]
        if self.categ_ids:
            domain.append(('categ_id', 'child_of', self.categ_ids.ids))
        products = Product.search(domain)
        if not products:
            raise UserError(_('No product movements found for this period and filter.'))

        stock = self._fetch_stock(products.ids)
        receipts = self._fetch_last_receipts(products.ids, end)
        days = (self.date_to - self.date_from).days + 1
        Partner = self.env['res.partner']

        vals_list = []
        for product in products:
            purchased, sold = moves.get(product.id, (0.0, 0.0))
            on_hand = stock.get(product.id, 0.0)
            if self.sell_through_basis == 'purchased':
                denominator = purchased
            else:
                denominator = sold + on_hand
            ratio = sold / denominator if denominator > 0 else 0.0

            last_date, partner_id = receipts.get(product.id, (False, False))
            vendor = Partner.browse(partner_id).commercial_partner_id if partner_id else Partner
            if not vendor:
                sellers = product.seller_ids.filtered(lambda s: not s.product_id or s.product_id == product)
                vendor = sellers[:1].partner_id
            category, sub_category = self._split_category(product.categ_id)

            vals_list.append({
                'wizard_id': self.id,
                'product_id': product.id,
                'sku': product.barcode or product.default_code or '',
                'internal_reference': product.default_code or '',
                'category': category,
                'sub_category': sub_category,
                'vendor_id': vendor.id or False,
                'purchased_qty': purchased,
                'sold_qty': sold,
                'stock_qty': on_hand,
                'last_purchase_date': last_date and fields.Date.context_today(self, last_date),
                'estimated_remaining': max(purchased - sold, 0.0),
                'sell_through': ratio,
                'sales_per_day': sold / days if days else 0.0,
                'status': self._status(ratio),
                'mrp': product.mrp_price,
                'cost': product.standard_price,
                'sale_price': product.lst_price,
            })

        # Competition ranking ("1, 2, 2, 4"), like Excel RANK(): highest sell-through = 1
        ratios = sorted((round(v['sell_through'], 6) for v in vals_list), reverse=True)
        first_pos = {}
        for pos, r in enumerate(ratios, start=1):
            first_pos.setdefault(r, pos)
        for vals in vals_list:
            vals['rank'] = first_pos[round(vals['sell_through'], 6)]

        return self.env['sell.through.report.line'].create(vals_list)

    # ------------------------------------------------------------------
    # Excel
    # ------------------------------------------------------------------
    def _generate_xlsx(self):
        self.ensure_one()
        lines = self.line_ids.sorted(lambda l: (l.rank, l.sku or ''))
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet('PRODUCT DETAIL')

        title = workbook.add_format({'bold': True, 'font_size': 14})
        sub = workbook.add_format({'italic': True, 'font_color': '#555555'})
        head = workbook.add_format({'bold': True, 'bg_color': '#1F4E78', 'font_color': '#FFFFFF',
                                    'border': 1, 'text_wrap': True, 'valign': 'vcenter', 'align': 'center'})
        txt = workbook.add_format({'border': 1})
        qty = workbook.add_format({'border': 1, 'num_format': '#,##0.##'})
        money = workbook.add_format({'border': 1, 'num_format': '#,##0.00'})
        pct = workbook.add_format({'border': 1, 'num_format': '0.0%'})
        dec = workbook.add_format({'border': 1, 'num_format': '0.00'})
        date = workbook.add_format({'border': 1, 'num_format': 'yyyy-mm-dd'})
        status_fmt = {
            'fast': workbook.add_format({'border': 1, 'bold': True, 'bg_color': '#C6EFCE', 'font_color': '#006100'}),
            'medium': workbook.add_format({'border': 1, 'bold': True, 'bg_color': '#FFEB9C', 'font_color': '#9C5700'}),
            'slow': workbook.add_format({'border': 1, 'bold': True, 'bg_color': '#FFC7CE', 'font_color': '#9C0006'}),
        }

        scope = self.warehouse_id.name or _('All warehouses')
        basis = dict(self._fields['sell_through_basis'].selection)[self.sell_through_basis]
        sheet.write(0, 0, _('SELL THROUGH REPORT'), title)
        sheet.write(1, 0, _('Period: %(f)s to %(t)s (%(d)s days)  |  %(company)s  |  %(scope)s  |  Sell-Through = %(basis)s',
                            f=self.date_from, t=self.date_to, d=(self.date_to - self.date_from).days + 1,
                            company=self.company_id.name, scope=scope, basis=basis), sub)

        columns = [
            (_('SKU'), 16), (_('PRODUCT'), 32), (_('Purchased Qty (Selected Period)'), 14),
            (_('Sold Qty To Date'), 12), (_('Current Stock'), 12), (_('Last Purchase Date'), 13),
            (_('Estimated Remaining*'), 13), (_('Sell-Through %'), 12), (_('Sales / Day'), 10),
            (_('Rank'), 7), (_('Status'), 10), (_('Vendor'), 24), (_('MRP'), 11), (_('COST'), 11),
            (_('SALE PRICE'), 11), (_('CATEGORY'), 16), (_('SUB CATEGORY'), 16), (_('INTERNAL REFERENCE'), 18),
        ]
        header_row = 3
        for col, (label, width) in enumerate(columns):
            sheet.write(header_row, col, label, head)
            sheet.set_column(col, col, width)
        sheet.set_row(header_row, 32)

        status_labels = dict(self.env['sell.through.report.line']._fields['status'].selection)
        row = header_row
        for line in lines:
            row += 1
            sheet.write(row, 0, line.sku or '', txt)
            sheet.write(row, 1, line.product_id.with_context(display_default_code=False).display_name or '', txt)
            sheet.write_number(row, 2, line.purchased_qty, qty)
            sheet.write_number(row, 3, line.sold_qty, qty)
            sheet.write_number(row, 4, line.stock_qty, qty)
            if line.last_purchase_date:
                sheet.write_datetime(row, 5, datetime.combine(line.last_purchase_date, time.min), date)
            else:
                sheet.write_blank(row, 5, None, txt)
            sheet.write_number(row, 6, line.estimated_remaining, qty)
            sheet.write_number(row, 7, line.sell_through, pct)
            sheet.write_number(row, 8, line.sales_per_day, dec)
            sheet.write_number(row, 9, line.rank, txt)
            sheet.write(row, 10, status_labels.get(line.status, ''), status_fmt.get(line.status, txt))
            sheet.write(row, 11, line.vendor_id.name or '', txt)
            sheet.write_number(row, 12, line.mrp, money)
            sheet.write_number(row, 13, line.cost, money)
            sheet.write_number(row, 14, line.sale_price, money)
            sheet.write(row, 15, line.category or '', txt)
            sheet.write(row, 16, line.sub_category or '', txt)
            sheet.write(row, 17, line.internal_reference or '', txt)

        sheet.freeze_panes(header_row + 1, 2)
        sheet.autofilter(header_row, 0, max(row, header_row), len(columns) - 1)
        sheet.write(row + 2, 0, _('* Estimated Remaining = Purchased Qty in period − Sold Qty in period (min 0). '
                                  'Current Stock is today\'s on-hand quantity.'), sub)
        workbook.close()
        return output.getvalue()
