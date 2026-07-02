from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SgaoValiderEtudeWizard(models.TransientModel):
    """
    Wizard 1 — Décisionnaire Stratégique (DG) — RG03.

    [FIX] Délègue entièrement à action_affecter_pole() qui gère les deux
    transitions en séquence (initialise → selectionne_etude → affecte_ro).
    """
    _name        = 'sgao.valider.etude.wizard'
    _description = 'Wizard — Valider pour étude et affecter au pôle'

    opportunite_id = fields.Many2one(
        'sgao.opportunite', string='Opportunité',
        required=True, readonly=True,
        default=lambda self: self.env.context.get('active_id')
    )

    reference      = fields.Char(related='opportunite_id.reference', readonly=True)
    objet          = fields.Char(related='opportunite_id.objet', readonly=True)
    client_id      = fields.Many2one(related='opportunite_id.client_id', readonly=True)
    date_remise    = fields.Date(related='opportunite_id.date_remise', readonly=True)
    budget_estime  = fields.Float(related='opportunite_id.budget_estime', readonly=True)

    pole_id = fields.Many2one(
        'sgao.pole', string='Pôle concerné', required=True,
    )
    responsable_offre_id = fields.Many2one(
        'res.users', string='Responsable Offre (Directeur de Pôle)',
        required=True,
        domain="[('share', '=', False)]",
    )

    @api.onchange('pole_id')
    def _onchange_pole_id(self):
        if self.pole_id and self.pole_id.responsable_id:
            self.responsable_offre_id = self.pole_id.responsable_id
        elif not self.pole_id:
            self.responsable_offre_id = False

    instruction    = fields.Text(string='Instructions pour le Responsable')
    commentaire_dg = fields.Text(string='Commentaire DG')

    def action_valider_et_affecter(self):
        """Délègue entièrement à action_affecter_pole() qui orchestre
        les deux transitions initialise→selectionne_etude→affecte_ro.
        """
        self.ensure_one()
        instructions = '\n'.join(filter(None, [
            self.instruction or '',
            ('Commentaire DG : ' + self.commentaire_dg) if self.commentaire_dg else '',
        ])) or None

        self.opportunite_id.action_affecter_pole(
            pole_id=self.pole_id.id,
            responsable_id=self.responsable_offre_id.id,
            instructions=instructions,
        )
        return {'type': 'ir.actions.act_window_close'}