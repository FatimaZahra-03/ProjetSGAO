{
    'name':     "SGAO Frontend — Interfaces OWL par acteur",
    'version':  '19.0.7.0.0',
    'category': 'Project',
    'summary':  "Dashboards OWL : Veilleur · Décisionnaire · Responsable · Coordinateur · Évaluateur · Validateur Budgétaire",
    'author':   'CID Développement',
    'website':  'https://www.cid.ma',
    'license':  'LGPL-3',

    'depends': [
        'sgao_base', 'sgao_opportunite', 'sgao_fiche_dao',
        'sgao_veille_ia', 'sgao_chatbot', 'web',
    ],

    'data': [
        # ── Actions client OWL (toutes les interfaces) ────────
        'views/sgao_owl_actions.xml',

        # ── Recherche, actions standard & menus ───────────────
        'views/sgao_search.xml',
        'views/sgao_actions.xml',
        'views/sgao_menus.xml',

        # ── Views DG (Décisionnaire Stratégique) ──────────────
        'views/dg/dashboard_dg.xml',
        'views/dg/liste_opp_dg.xml',
        'views/dg/valider_etude.xml',
        'views/dg/affecter_pole.xml',
        'views/dg/signer_fiche.xml',

        # ── Views Veilleur Opportunité ─────────────────────────
        'views/veilleur/espace_veille_ia.xml',
        'views/veilleur/enregistrer_opp.xml',
        'views/veilleur/upload_dao.xml',
        'views/veilleur/liste_mes_opp.xml',

        # ── Views Validateur Budgétaire ────────────────────────
        'views/validateur/file_attente_budget.xml',
        'views/validateur/detail_opp_budget.xml',
        'views/validateur/valider_budget.xml',
        'views/validateur/historique_avis.xml',

        # ── Views Responsable Opportunité (Directeur de Pôle) ──
        'views/responsable/mes_opp_pole.xml',
        'views/responsable/signer_fiche.xml',

        # ── Views Coordinateur Étude (Chef de Division) ────────
        'views/cordonateur/opp_ma_division.xml',
        'views/cordonateur/affecter_evaluateur.xml',
        'views/cordonateur/suivi_evaluations.xml',
        'views/cordonateur/signer_fiche.xml',

        # ── Views Évaluateur Opportunité (Ingénieur) ──────────
        'views/evaluateur/mes_opp_evaluees.xml',
        'views/evaluateur/telecharger_fiche.xml',
    ],

    'assets': {
        'web.assets_backend': [
            # ── CSS — Design System SGAO ──────────────────────
            'sgao_frontend/static/src/css/sgao.css',

            # ── QWeb Templates OWL ────────────────────────────
            'sgao_frontend/static/src/xml/sgao_dg.xml',
            'sgao_frontend/static/src/xml/sgao_acteurs.xml',
            'sgao_frontend/static/src/xml/sgao_chatbot.xml',
            'sgao_frontend/static/src/xml/sgao_veille.xml',

            # Veilleur Opportunité (4 écrans)
            'sgao_frontend/static/src/xml/sgao_veilleur_opp.xml',

            # Décisionnaire Stratégique (4 écrans)
            'sgao_frontend/static/src/xml/sgao_decisionnaire.xml',

            # Responsable Opportunité (4 écrans)
            'sgao_frontend/static/src/xml/sgao_responsable.xml',

            # Coordinateur Étude (4 écrans)
            'sgao_frontend/static/src/xml/sgao_coordinateur.xml',

            # Évaluateur Opportunité (5 écrans)
            'sgao_frontend/static/src/xml/sgao_evaluateur.xml',

            # Validateur Budgétaire (3 écrans)
            'sgao_frontend/static/src/xml/sgao_validateur.xml',

            # Cadre Administratif (2 écrans) [NOUVEAU]
            'sgao_frontend/static/src/xml/sgao_cadre_admin.xml',

            # ── Composants OWL JS ─────────────────────────────
            # [FIX] Utilitaires partagés — doit être chargé EN PREMIER
            'sgao_frontend/static/src/js/sgao_utils.js',
            'sgao_frontend/static/src/js/SgaoDashboard.js',
            'sgao_frontend/static/src/js/SgaoActeurs.js',

            # Sous-composants partagés
            'sgao_frontend/static/src/js/components/SgaoChatbot.js',
            'sgao_frontend/static/src/js/components/SgaoVeille.js',

            # Veilleur Opportunité
            'sgao_frontend/static/src/js/SgaoVeilleurOpp.js',

            # Décisionnaire Stratégique
            'sgao_frontend/static/src/js/SgaoDecisionnaire.js',

            # Responsable Opportunité
            'sgao_frontend/static/src/js/SgaoResponsable.js',

            # Coordinateur Étude
            'sgao_frontend/static/src/js/SgaoCoordinateur.js',

            # Évaluateur Opportunité
            'sgao_frontend/static/src/js/SgaoEvaluateur.js',

            # Validateur Budgétaire
            'sgao_frontend/static/src/js/SgaoValidateur.js',

            # Cadre Administratif [NOUVEAU]
            'sgao_frontend/static/src/js/SgaoCadreAdmin.js',
        ],
    },

    'installable':  True,
    'auto_install': False,
    'application':  True,
}