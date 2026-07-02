"""
Script de migration SGAO — v1 → v2
====================================
À exécuter UNE SEULE FOIS depuis le shell Odoo (odoo shell) ou
depuis un hook post-install dans le module.

Ce script :
1. Crée les filiales CID dans res.company si elles n'existent pas
2. Assigne chaque pôle existant à sa filiale (par défaut : société courante)
3. Migre chaque opportunité existante vers le nouveau système de participations :
   - Crée une participation 'porteur' pour chaque opportunité ayant un pole_id
   - Recopie responsable_offre_id, coordinateur_id, evaluateur_id, division_ids

Usage depuis odoo shell :
    exec(open('/path/to/migrate_v1_to_v2.py').read())

Ou depuis Python :
    env = self.env
    # ... (coller le code ci-dessous)
"""

import logging
_logger = logging.getLogger('sgao.migration.v2')


def migrate_sgao_v2(env):
    """
    Fonction principale de migration.
    Appeler avec l'environnement Odoo : migrate_sgao_v2(self.env)
    """

    # ── ÉTAPE 1 : Créer/marquer les filiales CID ─────────────────────────────

    filiales_config = [
        {'name': 'CID Ingénierie',    'type_filiale': 'ingenierie'},
        {'name': 'CID Développement', 'type_filiale': 'developpement'},
        {'name': 'CID Conseil',       'type_filiale': 'conseil'},
    ]

    filiales_map = {}  # type_filiale → res.company record

    for config in filiales_config:
        filiale = env['res.company'].search([('name', 'ilike', config['name'])], limit=1)
        if filiale:
            filiale.write({
                'is_filiale_cid': True,
                'type_filiale':   config['type_filiale'],
            })
            _logger.info('Migration — Filiale marquée : %s', filiale.name)
        else:
            filiale = env['res.company'].create({
                'name':          config['name'],
                'is_filiale_cid': True,
                'type_filiale':  config['type_filiale'],
            })
            _logger.info('Migration — Filiale créée : %s', filiale.name)
        filiales_map[config['type_filiale']] = filiale

    # ── ÉTAPE 2 : Assigner les pôles existants à leurs filiales ─────────────

    # Par défaut, on assume que les pôles existants sont de CID Ingénierie
    # (la filiale originale du projet)
    filiale_ingenierie = filiales_map.get('ingenierie') or env['res.company'].search(
        [('is_filiale_cid', '=', True)], limit=1
    )

    poles_sans_filiale = env['sgao.pole'].search([('company_id', '=', False)])
    if poles_sans_filiale and filiale_ingenierie:
        poles_sans_filiale.write({'company_id': filiale_ingenierie.id})
        _logger.info(
            'Migration — %d pôle(s) assigné(s) à %s',
            len(poles_sans_filiale), filiale_ingenierie.name
        )

    # ── ÉTAPE 3 : Migrer les opportunités vers le système participations ──────

    # Récupérer toutes les opportunités qui ont un pole_id legacy
    # mais pas encore de participation
    opps_a_migrer = env['sgao.opportunite'].search([
        ('pole_id', '!=', False),
    ])

    migrees = 0
    for opp in opps_a_migrer:
        # Vérifier s'il existe déjà une participation porteur
        porteur_existant = opp.participation_ids.filtered(lambda p: p.role == 'porteur')
        if porteur_existant:
            continue  # Déjà migré

        # Créer la participation porteur depuis les données legacy
        vals = {
            'opportunite_id': opp.id,
            'role':           'porteur',
            'statut':         _mapper_statut_participation(opp.statut),
        }

        # Récupérer pole_id depuis le compute (via participation) n'est pas possible
        # On lit directement depuis la BD via SQL pour avoir la valeur legacy
        env.cr.execute(
            "SELECT pole_id, responsable_offre_id, coordinateur_id, evaluateur_id "
            "FROM sgao_opportunite WHERE id = %s",
            [opp.id]
        )
        row = env.cr.fetchone()
        if row:
            pole_id_legacy, ro_id, cd_id, eval_id = row
            if pole_id_legacy:
                vals['pole_id'] = pole_id_legacy
            if ro_id:
                vals['responsable_offre_id'] = ro_id
            if cd_id:
                vals['coordinateur_id'] = cd_id
            if eval_id:
                vals['evaluateur_id'] = eval_id

        # Divisions legacy (Many2many)
        if opp.division_ids:
            vals['division_ids'] = [(6, 0, opp.division_ids.ids)]

        participation = env['sgao.participation.pole'].sudo().create(vals)

        # Lier la fiche DAO existante à la participation
        fiche = opp.fiche_dao_ids[:1]
        if fiche and not fiche.participation_id:
            fiche.sudo().write({'participation_id': participation.id})
            participation.sudo().write({'fiche_id': fiche.id})

        # Filiale de l'opportunité
        if participation.pole_id and participation.pole_id.company_id:
            opp.filiale_ids = [(4, participation.pole_id.company_id.id)]

        migrees += 1
        _logger.info('Migration — Opportunité %s migrée → participation porteur créée', opp.reference)

    _logger.info('Migration SGAO v2 terminée — %d opportunité(s) migrée(s)', migrees)
    return {
        'filiales_creees': len(filiales_map),
        'poles_assignes':  len(poles_sans_filiale),
        'opps_migrees':    migrees,
    }


def _mapper_statut_participation(statut_opp):
    """Convertit le statut d'opportunité en statut de participation."""
    mapping = {
        'preselectionne':    'en_attente',
        'non_selectionne':   'rejete',
        'selectionne_etude': 'en_attente',
        'affecte_ro':        'affecte_ro',
        'affecte_cd':        'affecte_cd',
        'affecte_evaluateur': 'affecte_evaluateur',
        'a_valider':         'a_valider',
        'a_valider_budget':  'a_valider_budget',
        'validee':           'validee',
        'rejete':            'rejete',
        'rejete_budget':     'rejete',
        'en_preparation':    'validee',
        'soumise':           'validee',
    }
    return mapping.get(statut_opp, 'en_attente')


# ── Point d'entrée si exécuté depuis odoo shell ────────────────────────────
# Usage : exec(open('migrate_v1_to_v2.py').read())
if 'env' in dir():
    result = migrate_sgao_v2(env)
    print(f"\n✅ Migration terminée : {result}")
