from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SgaoModifierDecisionWizard(models.TransientModel):
    """
    Wizard 4 — Responsable Opportunité (RG07).

    [FIX] Délègue entièrement à action_modifier_decision().
    """
    _name        = 'sgao.modifier.decision.wizard'
    _description = 'Wizard — Modifier la décision de soumission'

    opportunite_id = fields.Many2one(
        'sgao.opportunite', string='Opportunité',
        required=True, readonly=True,
        default=lambda self: self.env.context.get('active_id')
    )

    reference        = fields.Char(related='opportunite_id.reference', readonly=True)
    objet            = fields.Char(related='opportunite_id.objet', readonly=True)
    statut_actuel    = fields.Selection(related='opportunite_id.statut', readonly=True)
    decision_actuelle = fields.Char(
        string='Décision actuelle', compute='_compute_decision_actuelle', readonly=True
    )

    nouvelle_decision = fields.Selection([
        ('go',   'GO — Valider la soumission'),
        ('nogo', 'NOT GO — Rejeter l\'opportunité'),
    ], string='Nouvelle décision', required=True)

    motif_modification = fields.Text(
        string='Motif de la modification', required=True,
    )
    date_reunion = fields.Date(string='Date de la réunion', default=fields.Date.today)

    @api.depends('opportunite_id.statut')
    def _compute_decision_actuelle(self):
        statut_labels = {
            'a_valider': 'En attente validation (GO)',
            'rejete':    'Rejeté (NOT GO)',
            'validee':   'Validée (GO)',
        }
        for rec in self:
            rec.decision_actuelle = statut_labels.get(
                rec.opportunite_id.statut, rec.opportunite_id.statut
            )

    def action_modifier(self):
        """Délègue entièrement à action_modifier_decision()."""
        self.ensure_one()
        self.opportunite_id.action_modifier_decision(
            nouvelle_decision=self.nouvelle_decision,
            motif='Réunion du %s — %s' % (self.date_reunion, self.motif_modification),
        )
        return {'type': 'ir.actions.act_window_close'}
