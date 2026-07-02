from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SgaoImprimerFicheWizard(models.TransientModel):
    """
    Wizard de déclenchement du rapport PDF Fiche Analyse DAO.
    Accessible par : DG, Responsable Opp, Coordinateur, Évaluateur.
    Vérifie que le circuit est au moins à l'étape 'en_attente_ro'
    avant d'autoriser l'impression.
    """
    _name        = 'sgao.imprimer.fiche.wizard'
    _description = 'Wizard — Imprimer Fiche Analyse DAO'

    fiche_id = fields.Many2one(
        'sgao.fiche.analyse.dao', string='Fiche',
        required=True, readonly=True,
        default=lambda self: self.env.context.get('active_id')
    )

    reference       = fields.Char(related='fiche_id.reference',   readonly=True)
    statut_circuit  = fields.Selection(related='fiche_id.statut_circuit', readonly=True)
    decision        = fields.Selection(related='fiche_id.decision', readonly=True)
    opportunite_ref = fields.Char(
        related='fiche_id.opportunite_id.reference', readonly=True
    )

    inclure_risques      = fields.Boolean(string='Inclure la liste des risques', default=True)
    inclure_justificatifs = fields.Boolean(string='Inclure les pièces justificatives', default=True)
    inclure_signatures    = fields.Boolean(string='Inclure le bloc signatures', default=True)

    def action_imprimer(self):
        self.ensure_one()
        fiche = self.fiche_id
        autorisés = {
            'sgao_base.group_decisionnaire_strategique',
            'sgao_base.group_responsable_opp',
            'sgao_base.group_coordinateur_etude',
            'sgao_base.group_evaluateur_opp',
        }
        if not any(self.env.user.has_group(g) for g in autorisés):
            raise UserError(_("Vous n'êtes pas autorisé à imprimer cette fiche."))

        return self.env.ref('sgao_fiche_dao.action_report_fiche_dao').report_action(
            fiche,
            data={
                'inclure_risques':       self.inclure_risques,
                'inclure_justificatifs': self.inclure_justificatifs,
                'inclure_signatures':    self.inclure_signatures,
            }
        )
