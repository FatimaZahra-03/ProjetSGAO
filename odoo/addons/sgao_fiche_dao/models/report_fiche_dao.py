from odoo import models, api
import logging

_logger = logging.getLogger(__name__)


class IrActionsReportSgao(models.Model):
    """
    [FIX PDF BLANC] Surcharge ir.actions.report pour forcer active_test=False
    lors du rendu de la Fiche Analyse DAO.

    Problème : l'opportunité est archivée (active=False) après décision finale.
    Sans cette surcharge, Odoo charge les docs avec active_test=True par défaut
    → le Many2one opportunite_id retourne False → les champs related vides → PDF blanc.
    """
    _inherit = 'ir.actions.report'

    def _get_report_values(self, docids, data=None):
        """Surcharge pour le rapport Fiche DAO — force active_test=False."""
        if self.report_name == 'sgao_fiche_dao.report_fiche_analyse_dao':
            docs = self.env['sgao.fiche.analyse.dao'].with_context(
                active_test=False
            ).sudo().browse(docids)
            _logger.info(
                '[SGAO] _get_report_values: %d fiche(s) chargée(s) pour ids=%s',
                len(docs), docids
            )
            return {
                'doc_ids':   docids,
                'doc_model': 'sgao.fiche.analyse.dao',
                'docs':      docs,
                'data':      data or {},
            }
        return super()._get_report_values(docids, data=data)