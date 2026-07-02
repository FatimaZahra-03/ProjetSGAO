"""
Migration 19.0.1.1.0 — Post-migration : archivage rétroactif des opportunités terminales.

NOTE : Seuls les états TERMINAUX sont archivés (active=False).
Les états intermédiaires (initialise, affecte_ro, affecte_cd, affecte_evaluateur, etc.)
restent active=True car les acteurs suivants doivent encore les voir.
L'archivage per-interface est géré par le filtre 'statut' dans chaque vue OWL.
"""
import logging

_logger = logging.getLogger(__name__)

# Seuls les états où AUCUN acteur n'a encore besoin d'agir → archived
STATUTS_TERMINAUX = [
    'non_selectionne',  # Rejeté par le veilleur : terminé
    'rejete',           # NOT GO final RO : terminé
    'rejete_budget',    # Rejeté budget DTS : terminé
    'validee',          # GO validé : terminé (archivé pour les vues actives, visible en historique)
]


def migrate(cr, version):
    """Archive uniquement les opportunités en état terminal."""

    cr.execute("""
        UPDATE sgao_opportunite
        SET active = false
        WHERE statut IN %s
          AND active = true
    """, (tuple(STATUTS_TERMINAUX),))

    count_opp = cr.rowcount
    _logger.info(
        "Migration SGAO: %d opportunité(s) terminale(s) archivée(s) (validee/rejete/non_selectionne)",
        count_opp
    )

    # Veilles importées ou supprimées → archivées
    cr.execute("""
        UPDATE sgao_veille
        SET active = false
        WHERE statut IN ('importe', 'supprime')
          AND active = true
    """)
    count_veille = cr.rowcount
    _logger.info(
        "Migration SGAO: %d veille(s) archivée(s) (statut importe/supprime)",
        count_veille
    )
