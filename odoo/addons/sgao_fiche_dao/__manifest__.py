{
    'name':     "SGAO Fiche Analyse DAO — Signatures & PDF",
    'version':  '19.0.1.0.1',
    'category': 'Project',
    'summary':  "Fiche d'analyse DAO, circuit de 3 signatures électroniques, génération PDF QWeb",
    'author':   'CID Développement',
    'website':  'https://www.cid.ma',
    'license':  'LGPL-3',

    'depends': ['sgao_base', 'sgao_opportunite', 'web'],

    'data': [
        # Sécurité wizards
        'security/ir.model.access.csv',
        # Rapport QWeb PDF
        'reports/fiche_dao_report.xml',
    ],

    'installable':  True,
    'auto_install': False,
    'application':  False,
}