from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SgaoAffecterEvaluateurWizard(models.TransientModel):
    """
    Wizard 3 — Coordinateur Étude Opportunité (Chef de Division).

    [FIX] Délègue entièrement à action_affecter_evaluateur().
    """
    _name        = 'sgao.affecter.evaluateur.wizard'
    _description = 'Wizard — Affecter à l\'évaluateur'

    opportunite_id = fields.Many2one(
        'sgao.opportunite', string='Opportunité',
        required=True, readonly=True,
        default=lambda self: self.env.context.get('active_id')
    )

    reference    = fields.Char(related='opportunite_id.reference', readonly=True)
    objet        = fields.Char(related='opportunite_id.objet', readonly=True)
    date_remise  = fields.Date(related='opportunite_id.date_remise', readonly=True)
    division_ids = fields.Many2many(related='opportunite_id.division_ids', readonly=True)

    evaluateur_id = fields.Many2one(
        'res.users', string='Évaluateur (Ingénieur)',
        required=True,
        domain="[('share', '=', False)]",
    )
    instruction = fields.Text(string='Instructions pour l\'évaluateur')

    charge_evaluateur = fields.Integer(
        string='Opportunités en cours pour cet évaluateur',
        compute='_compute_charge'
    )

    @api.depends('evaluateur_id')
    def _compute_charge(self):
        for rec in self:
            if rec.evaluateur_id:
                rec.charge_evaluateur = self.env['sgao.opportunite'].search_count([
                    ('evaluateur_id', '=', rec.evaluateur_id.id),
                    ('statut', '=', 'affecte_evaluateur'),
                ])
            else:
                rec.charge_evaluateur = 0

    def action_affecter(self):
        """Délègue entièrement à action_affecter_evaluateur()."""
        self.ensure_one()
        self.opportunite_id.action_affecter_evaluateur(
            evaluateur_id=self.evaluateur_id.id,
            instructions=self.instruction or None,
        )
        return {'type': 'ir.actions.act_window_close'}
