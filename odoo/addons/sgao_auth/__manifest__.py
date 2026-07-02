{
    'name':     "SGAO Auth — SSO Keycloak",
    'version':  '19.0.1.0.0',
    'category': 'Project',
    'summary':  "Synchronisation Keycloak ↔ Odoo : hook post-login OIDC, mapping rôles → groupes",
    'author':   'CID Développement',
    'website':  'https://www.cid.ma',
    'license':  'LGPL-3',

    'depends': ['sgao_base', 'auth_oauth', 'auth_oidc'],

    'data': [
        # Provider OIDC Keycloak pré-configuré — chargé en noupdate=1
        'data/auth_provider.xml',
    ],

    'installable':  True,
    'auto_install': False,
    'application':  False,
}
