{
    'name': 'Sell-Through Report',
    'version': '18.0.1.0.0',
    'category': 'Inventory/Reporting',
    'summary': 'Per-product sell-through analysis (purchased vs sold vs on hand) with Excel export',
    'description': """
Sell-Through Report
===================
Computes, for a selected period, per product:
purchased qty, sold qty, current stock, last purchase date, vendor,
estimated remaining, sell-through %, sales per day, rank and
FAST / MEDIUM / SLOW status. Data comes from done stock moves, so it
also covers POS sales and manual receipts. Exportable to Excel.
""",
    'author': 'Roshna Holding',
    'license': 'LGPL-3',
    'depends': ['stock','product_addons'],
    'data': [
        'security/ir.model.access.csv',
        'views/sell_through_report_line_views.xml',
        'wizard/sell_through_wizard_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': False,
}
