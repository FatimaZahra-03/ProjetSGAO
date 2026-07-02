{
    'name':     "SGAO Opportunité — Machine d'états & Wizards",
    'version':  '19.0.1.0.0',
    'category': 'Project',
    'summary':  "Cycle de vie complet des opportunités AO — RG01 à RG08, wizards d'affectation",
    'author':   'CID Développement',
    'website':  'https://www.cid.ma',
    'license':  'LGPL-3',

    'depends': ['sgao_base', 'mail'],

    'data': [
        'data/mail_templates.xml',
        'data/code_affaire_seq.xml',
        'security/ir.model.access.csv',
    ],

    'installable':  True,
    'auto_install': False,
    'application':  False,
}
