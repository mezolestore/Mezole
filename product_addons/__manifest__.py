{
    'name': 'Product Addons',
    'version': '1.0',
    'category': 'Products',
    'author': 'Sudarsanan P.R',
    'website': '',
    'summary': 'Custom fields for product templates',
    'depends': ['base', 'sale', 'stock', 'stock_account', 'point_of_sale', 'l10n_in_pos', 'l10n_in'],
    'data': [
        "security/ir.model.access.csv",
        "views/city_area.xml",
        "views/report_invoice_document.xml",
        "views/product_template.xml",
        "views/material_types.xml",
        "views/res_config_settings.xml",
        "views/mz_barcode_layout_38x25.xml",
        "views/stock_valuation_layer.xml",
    ],

    'license': 'OPL-1',
    'application': False,
    'auto_install': False,
    'installable': True,
    'assets': {
        'point_of_sale._assets_pos': [
            'product_addons/static/src/**/*',
        ],
        'web.assets_backend': [
            'product_addons/static/src/js/action_service.js',
            'product_addons/static/src/xml/PasswordDialog.xml',
        ],
    },
}