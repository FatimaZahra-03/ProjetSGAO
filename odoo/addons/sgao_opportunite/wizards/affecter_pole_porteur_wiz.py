from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SgaoAffecterPolePorteurWizard(models.TransientModel):
    """
    Wizard — Décisionnaire Stratégique (DG).

    Étapes :
      1. Sélectionner les filiales impliquées
      2. Choisir le pôle porteur  →  filtré sur les filiales choisies
      3. Désigner le Responsable Offre du pôle porteur
    """
    _name        = 'sgao.affecter.pole.porteur.wizard'
    _description = 'Wizard — Affecter Pôle Porteur & Filiales'

    opportunite_id = fields.Many2one(
        'sgao.opportunite', string='Opportunité',
        required=True, readonly=True,
        default=lambda self: self.env.context.get('active_id'),
    )
    reference   = fields.Char(related='opportunite_id.reference', readonly=True)
    objet       = fields.Char(related='opportunite_id.objet', readonly=True)
    date_remise = fields.Date(related='opportunite_id.date_remise', readonly=True)

    # ── Étape 1 : Filiales impliquées ────────────────────────────────
    filiale_ids = fields.Many2many(
        'res.company',
        'sgao_wiz_porteur_filiale_rel',
        'wizard_id', 'company_id',
        string='Filiales impliquées',
        domain="[('is_filiale_cid', '=', True)]",
        help="Sélectionnez toutes les filiales CID qui participent à cet AO.",
    )

    # ── Étape 2 : Pôle porteur — filtré par filiale ───────────────────
    pole_porteur_id = fields.Many2one(
        'sgao.pole', string='Pôle Porteur',
        required=True,
        domain="[('active', '=', True), ('company_id', 'in', filiale_ids)]",
        help="Uniquement les pôles des filiales sélectionnées ci-dessus.",
    )

    # Filiale du pôle porteur (info lecture seule)
    filiale_porteur_id = fields.Many2one(
        'res.company', string='Filiale du pôle porteur',
        related='pole_porteur_id.company_id', readonly=True,
    )

    # ── Étape 3 : Responsable Offre ───────────────────────────────────
    responsable_offre_id = fields.Many2one(
        'res.users', string='Responsable Offre (Porteur)',
        required=True,
        domain="[('share', '=', False)]",
    )
    instructions = fields.Text(string="Instructions pour le Responsable Offre")

    # ── Onchange ──────────────────────────────────────────────────────

    @api.onchange('filiale_ids')
    def _onchange_filiale_ids(self):
        """Réinitialise le pôle porteur si sa filiale n'est plus sélectionnée."""
        if self.pole_porteur_id and self.filiale_ids:
            if self.pole_porteur_id.company_id not in self.filiale_ids:
                self.pole_porteur_id = False
                self.responsable_offre_id = False
        return {
            'domain': {
                'pole_porteur_id': [
                    ('active', '=', True),
                    ('company_id', 'in', self.filiale_ids.ids or []),
                ]
            }
        }

    @api.onchange('pole_porteur_id')
    def _onchange_pole_porteur(self):
        """Auto-ajoute la filiale du pôle porteur + auto-remplit le RO."""
        if self.pole_porteur_id:
            filiale = self.pole_porteur_id.company_id
            if filiale and filiale not in self.filiale_ids:
                self.filiale_ids = [(4, filiale.id)]
            if self.pole_porteur_id.responsable_id:
                self.responsable_offre_id = self.pole_porteur_id.responsable_id

    # ── Action principale ─────────────────────────────────────────────

    def action_affecter(self):
        self.ensure_one()

        # Vérifier la cohérence filiale ↔ pôle porteur
        if self.filiale_ids and \
           self.pole_porteur_id.company_id not in self.filiale_ids:
            raise UserError(_(
                "Le pôle porteur « %s » appartient à la filiale « %s » "
                "qui n'est pas dans les filiales sélectionnées.\n"
                "Ajoutez cette filiale ou choisissez un autre pôle."
            ) % (self.pole_porteur_id.name, self.pole_porteur_id.company_id.name))

        opp = self.opportunite_id

        # 1. Filiales — inclure automatiquement la filiale du pôle porteur
        filiales = self.filiale_ids | self.pole_porteur_id.company_id
        opp.filiale_ids = [(6, 0, filiales.ids)]

        # 2. Participation porteur — créer ou mettre à jour
        porteur = opp.participation_ids.filtered(lambda p: p.role == 'porteur')[:1]
        if porteur:
            porteur.write({
                'pole_id':              self.pole_porteur_id.id,
                'responsable_offre_id': self.responsable_offre_id.id,
                'instructions':         self.instructions or False,
            })
        else:
            self.env['sgao.participation.pole'].create({
                'opportunite_id':       opp.id,
                'pole_id':              self.pole_porteur_id.id,
                'role':                 'porteur',
                'responsable_offre_id': self.responsable_offre_id.id,
                'statut':               'en_attente',
                'instructions':         self.instructions or False,
            })

        # 3. Transition de statut
        opp.action_affecter_pole()
        return {'type': 'ir.actions.act_window_close'}