from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SgaoAffecterDivisionWizard(models.TransientModel):
    """
    Wizard 2 — Responsable Opportunité (Directeur de Pôle).
    Affecte l'opportunité à une seule division de son pôle.

    La logique métier (droits, statut, transitions, chatter, notifications)
    est entièrement déléguée à participation_pole.action_affecter_division().
    """
    _name        = 'sgao.affecter.division.wizard'
    _description = 'Wizard — Affecter à une division'

    opportunite_id = fields.Many2one(
        'sgao.opportunite', string='Opportunité',
        required=True, readonly=True,
        default=lambda self: self.env.context.get('active_id')
    )

    reference   = fields.Char(related='opportunite_id.reference', readonly=True)
    objet       = fields.Char(related='opportunite_id.objet', readonly=True)
    pole_id     = fields.Many2one(related='opportunite_id.pole_id', readonly=True)
    date_remise = fields.Date(related='opportunite_id.date_remise', readonly=True)

    mode_affectation = fields.Selection([
        ('division',   'Affecter à une division (via Coordinateur)'),
        ('direct',     'Affecter directement à un Évaluateur (sans division)'),
    ], string='Mode d\'affectation', required=True, default='division')

    division_id = fields.Many2one(
        'sgao.division', string='Division concernée',
        domain="[('pole_id', '=', pole_id)]",
    )

    coordinateur_id = fields.Many2one(
        'res.users', string='Coordinateur désigné',
        domain="[('share', '=', False)]",
    )
    evaluateur_id = fields.Many2one(
        'res.users', string='Évaluateur (Ingénieur)',
        domain="[('share', '=', False)]",
    )
    instruction = fields.Text(string='Instructions pour le Coordinateur / l\'Évaluateur')

    @api.onchange('mode_affectation')
    def _onchange_mode(self):
        if self.mode_affectation == 'direct':
            self.division_id    = False
            self.coordinateur_id = False
        else:
            self.evaluateur_id = False

    @api.onchange('division_id')
    def _onchange_division(self):
        if self.division_id and self.division_id.chef_division_id:
            self.coordinateur_id = self.division_id.chef_division_id
        elif not self.division_id:
            self.coordinateur_id = False

    def action_affecter(self):
        """Délègue entièrement aux méthodes Python de sgao.opportunite."""
        self.ensure_one()
        opp     = self.opportunite_id
        pole_id = self.env.context.get('sgao_pole_id') or None

        if self.mode_affectation == 'division':
            if not self.division_id:
                raise UserError(_("Veuillez sélectionner une division."))

            opp.action_affecter_division(
                division_ids=[self.division_id.id],
                coordinateur_id=self.coordinateur_id.id if self.coordinateur_id else None,
                instructions=self.instruction or None,
                pole_id=pole_id,
            )
        else:
            opp.action_affecter_direct_evaluateur(
                evaluateur_id=self.evaluateur_id.id if self.evaluateur_id else None,
                instructions=self.instruction or None,
                pole_id=pole_id,
            )

        return {'type': 'ir.actions.act_window_close'}