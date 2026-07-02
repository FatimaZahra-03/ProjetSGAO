{
    'name':     "SGAO Base — Fondations",
    'version':  '19.0.1.1.0',
    'category': 'Project',
    'summary':  "Modèles métier fondamentaux, sécurité, groupes et record rules du SGAO",
    'author':   'CID Développement',
    'website':  'https://www.cid.ma',
    'license':  'LGPL-3',

    'depends': ['base', 'mail', 'hr', 'web', 'crm'],

    'data': [
        # ── Données (séquences) — AVANT sécurité ─────────────────
        'data/sgao_sequence_data.xml',

        # ── Sécurité : ordre OBLIGATOIRE ─────────────────────────
        #   1. groups.xml crée les groupes
        #   2. ir.model.access.csv référence les groupes et modèles
        #   3. record_rules.xml référence les groupes
        'security/groups.xml',
        'security/ir.model.access.csv',
        'security/record_rules.xml',

        # ── Vues ─────────────────────────────────────────────────
        'views/pole_views.xml',
        'views/filiale_views.xml',
        'views/rejet_justification_views.xml',
    ],

    'post_init_hook': 'post_init_hook',

    'installable':  True,
    'auto_install': False,
    'application':  False,
}
