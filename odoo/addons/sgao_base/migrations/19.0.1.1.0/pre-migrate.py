"""
Migration 19.0.1.1.0 — Ajout colonne active sur sgao_opportunite et sgao_veille.

Problème : La colonne 'active' peut être absente si le module a été installé
avant l'ajout de ce champ. Cette migration l'ajoute avec DEFAULT true
et initialise correctement les enregistrements existants.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    # ── sgao_opportunite ────────────────────────────────────────────
    cr.execute("""
        SELECT column_name FROM information_schema.columns
        WHERE table_name = 'sgao_opportunite' AND column_name = 'active'
    """)
    if not cr.fetchone():
        _logger.info("Migration: ajout colonne active sur sgao_opportunite")
        cr.execute("""
            ALTER TABLE sgao_opportunite
            ADD COLUMN active boolean DEFAULT true NOT NULL
        """)
    # S'assurer que tous les enregistrements ont active=true par défaut
    cr.execute("UPDATE sgao_opportunite SET active = true WHERE active IS NULL")
    _logger.info("Migration: sgao_opportunite.active initialisé")

    # ── sgao_veille ─────────────────────────────────────────────────
    cr.execute("""
        SELECT column_name FROM information_schema.columns
        WHERE table_name = 'sgao_veille' AND column_name = 'active'
    """)
    if not cr.fetchone():
        _logger.info("Migration: ajout colonne active sur sgao_veille")
        cr.execute("""
            ALTER TABLE sgao_veille
            ADD COLUMN active boolean DEFAULT true NOT NULL
        """)
    # Tous les enregistrements existants : active=true par défaut
    cr.execute("UPDATE sgao_veille SET active = true WHERE active IS NULL")
    # Les veilles déjà importées ou supprimées → archivées immédiatement
    cr.execute("""
        UPDATE sgao_veille SET active = false
        WHERE statut IN ('importe', 'supprime') AND active = true
    """)
    count = cr.rowcount
    _logger.info("Migration: %d veille(s) archivée(s) (statut importe/supprime)", count)
