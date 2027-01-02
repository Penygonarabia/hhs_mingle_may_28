# -*- coding: utf-8 -*-
{
    "name": "HHS Floor Salesman Mobile",
    "version": "17.0.1.30.0",
    "category": "Sales",
    "summary": "Phone design for Update Sales and Update Shop Status; the dealer module's rules are unchanged",
    "author": "HHS",
    "license": "LGPL-3",
    "depends": ["dealer", "mail", "clarity_backend_theme_bits"],
    "data": ["views/sales_views.xml", "views/shop_status_views.xml", "views/loyalty_views.xml", "views/webclient_templates.xml"],
    "assets": {
        "web.assets_backend": [
            "hhs_floor_salesman_mobile/static/src/fs_kanban.js",
            "hhs_floor_salesman_mobile/static/src/fs_statement.js",
            "hhs_floor_salesman_mobile/static/src/fs_screen.js",
            "hhs_floor_salesman_mobile/static/src/fs_loading.js",
            "hhs_floor_salesman_mobile/static/src/fs_form.js",
            "hhs_floor_salesman_mobile/static/src/fs_popups.js",
            "hhs_floor_salesman_mobile/static/src/fs_templates.xml",
            "hhs_floor_salesman_mobile/static/src/fs_colours.scss",
            "hhs_floor_salesman_mobile/static/src/fs_fonts.scss",
            "hhs_floor_salesman_mobile/static/src/fs_screen.scss",
            "hhs_floor_salesman_mobile/static/src/fs_list.scss",
            "hhs_floor_salesman_mobile/static/src/fs_form.scss",
        ],
    },
    "installable": True,
}
