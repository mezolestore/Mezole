from odoo import http
from odoo.http import content_disposition, request


class SellThroughReportController(http.Controller):

    @http.route('/sell_through_report/xlsx/<int:wizard_id>', type='http', auth='user')
    def download_xlsx(self, wizard_id, **kwargs):
        wizard = request.env['sell.through.wizard'].browse(wizard_id).exists()
        if not wizard:
            return request.not_found()
        wizard.check_access('read')
        content = wizard._generate_xlsx()
        filename = f'Sell Through Report {wizard.date_from} to {wizard.date_to}.xlsx'
        return request.make_response(content, headers=[
            ('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
            ('Content-Disposition', content_disposition(filename)),
        ])
