{
    'name': 'Salesman new partner',
    'version': '17.0.1.0.0',
    'summary': """Manage Cloud Salesman new Partner""",
    'description': 'Manage Cloud Salesman new Partner',
    'category': 'Generic Modules/Human Resources',
    'author': 'PenygonArabia',

    # salesman_type, not just base. This module declares res.users.
    # salesman_type_id as related='partner_id.salesman_type_id', and the
    # res.partner half of that path belongs to salesman_type. Odoo orders the
    # module graph by (depth, name) from the MANIFEST depends, so with 'base'
    # alone this module sat at depth 1 and loaded before salesman_type at
    # depth 2 -- and the setup_models() call that runs between modules during
    # an upgrade hit a registry where the target field did not exist yet:
    #   KeyError: 'Field salesman_type_id referenced in related field
    #              definition res.users.salesman_type_id does not exist.'
    # It never showed on a plain restart, only when something was upgraded,
    # which is why it looked like a fault in whatever was being upgraded.
    'depends': ['base', 'salesman_type'],
    'data': [
    ],

    'license': 'LGPL-3',
    'installable': True,
    'auto_install': False,
    'application': False,
}
