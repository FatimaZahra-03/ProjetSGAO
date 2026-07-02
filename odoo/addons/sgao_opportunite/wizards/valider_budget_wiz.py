from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SgaoValiderBudgetWizard(models.TransientModel):
    """
    Wizard 5 — Validateur Budgétaire (DG/DTS) — RG06.

    [FIX] Délègue entièrement à action_valider_budget() / action_rejeter_budget().
    """
    _name        = 'sgao.valider.budget.wizard'
    _description = 'Wizard — Validation budgétaire'

    opportunite_id = fields.Many2one(
        'sgao.opportunite', string='Opportunité',
        required=True, readonly=True,
        default=lambda self: self.env.context.get('active_id')
    )

    reference     = fields.Char(related='opportunite_id.reference', readonly=True)
    objet         = fields.Char(related='opportunite_id.objet', readonly=True)
    client_id     = fields.Many2one(related='opportunite_id.client_id', readonly=True)
    date_remise   = fields.Date(related='opportunite_id.date_remise', readonly=True)
    budget_estime = fields.Float(related='opportunite_id.budget_estime', readonly=True)
    financement   = fields.Selection(related='opportunite_id.financement', readonly=True)
    domaine       = fields.Selection(related='opportunite_id.domaine', readonly=True)

    avis_budget = fields.Selection([
        ('go',   'GO — Budget approuvé'),
        ('nogo', 'NOT GO — Budget non approuvé'),
    ], string='Avis budgétaire', required=True)

    budget_alloue    = fields.Float(string='Budget alloué / confirmé (MAD)')
    condition_budget = fields.Text(string='Conditions / Observations budgétaires')
    justification_refus = fields.Text(string='Justification de refus (si NOT GO)')

    @api.constrains('avis_budget', 'justification_refus')
    def _check_justification_refus(self):
        for rec in self:
            if rec.avis_budget == 'nogo' and not rec.justification_refus:
                raise UserError(_("La justification de refus est obligatoire en cas de NOT GO budgétaire."))

    def action_valider(self):
        """Délègue entièrement aux méthodes Python de sgao.opportunite."""
        self.ensure_one()
        opp = self.opportunite_id

        if self.avis_budget == 'go':
            # Mettre à jour le budget alloué si différent avant d'appeler l'action
            if self.budget_alloue and self.budget_alloue != opp.budget_estime:
                opp.budget_estime = self.budget_alloue
            opp.action_valider_budget()
            # Conditions complémentaires dans le chatter
            if self.condition_budget:
                opp.message_post(body=_('Conditions budgétaires : %s') % self.condition_budget)
        else:
            opp.action_rejeter_budget()
            opp.message_post(body=_('Justification refus budgétaire : %s') % self.justification_refus)


        return {'type': 'ir.actions.act_window_close'}