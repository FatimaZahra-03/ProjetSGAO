from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SgaoAjouterContributeurWizard(models.TransientModel):
    """
    Wizard — Responsable Offre du pôle porteur.
    Ajoute un ou plusieurs pôles contributeurs à l'opportunité.

    Les pôles proposés sont filtrés :
      - Par filiale déjà impliquée sur l'opportunité (si filiale_filtre_id renseigné)
      - En excluant le pôle porteur et les pôles déjà contributeurs
    """
    _name        = 'sgao.ajouter.contributeur.wizard'
    _description = 'Wizard — Ajouter Pôle(s) Contributeur(s)'

    opportunite_id = fields.Many2one(
        'sgao.opportunite', string='Opportunité',
        required=True, readonly=True,
        default=lambda self: self.env.context.get('active_id'),
    )
    reference   = fields.Char(related='opportunite_id.reference', readonly=True)
    objet       = fields.Char(related='opportunite_id.objet', readonly=True)

    # ── Pôle porteur (info) ───────────────────────────────────────────
    pole_porteur_id = fields.Many2one(
        'sgao.pole', related='opportunite_id.pole_id', readonly=True,
        string='Pôle Porteur',
    )

    # ── Filiale filtre (facultatif) ───────────────────────────────────
    # Permet au RO de restreindre l'affichage des pôles par filiale
    filiale_filtre_id = fields.Many2one(
        'res.company', string='Filtrer par filiale',
        domain="[('is_filiale_cid', '=', True)]",
        help="Facultatif — restreint la liste des pôles contributeurs à cette filiale.",
    )

    # ── Lignes contributeurs ──────────────────────────────────────────
    contributeur_line_ids = fields.One2many(
        'sgao.ajouter.contributeur.line', 'wizard_id',
        string='Pôles contributeurs à ajouter',
    )

    instructions_globales = fields.Text(
        string='Instructions communes',
        help="Transmises à tous les pôles contributeurs ajoutés.",
    )

    @api.onchange('filiale_filtre_id')
    def _onchange_filiale_filtre(self):
        """Met à jour le domaine des lignes selon la filiale filtre."""
        return {
            'domain': {
                'contributeur_line_ids': [],  # les lignes gèrent leur propre domaine
            }
        }

    def action_ajouter(self):
        self.ensure_one()
        if not self.contributeur_line_ids:
            raise UserError(_("Veuillez ajouter au moins un pôle contributeur."))

        opp = self.opportunite_id
        ajouts = []
        for line in self.contributeur_line_ids:
            participation = opp.action_ajouter_contributeur(
                pole_id=line.pole_id.id,
                responsable_offre_id=line.responsable_offre_id.id if line.responsable_offre_id else None,
                instructions=line.instructions or self.instructions_globales or None,
            )
            ajouts.append(participation.pole_id.name)

            # Ajouter la filiale du contributeur aux filiales impliquées
            if line.pole_id.company_id and \
               line.pole_id.company_id not in opp.filiale_ids:
                opp.filiale_ids = [(4, line.pole_id.company_id.id)]

        return {
            'type': 'ir.actions.client',
            'tag':  'display_notification',
            'params': {
                'title':   _('Pôles contributeurs ajoutés'),
                'message': _('%d pôle(s) ajouté(s) : %s') % (
                    len(ajouts), ', '.join(ajouts)
                ),
                'type':    'success',
                'sticky':  False,
            },
        }


class SgaoAjouterContributeurLine(models.TransientModel):
    """Ligne du wizard — un pôle contributeur à ajouter."""
    _name        = 'sgao.ajouter.contributeur.line'
    _description = 'Ligne contributeur wizard'

    wizard_id = fields.Many2one(
        'sgao.ajouter.contributeur.wizard',
        ondelete='cascade', required=True,
    )

    # Filiale d'abord — filtre les pôles disponibles
    filiale_id = fields.Many2one(
        'res.company', string='Filiale',
        domain="[('is_filiale_cid', '=', True)]",
        help="Sélectionnez d'abord la filiale pour filtrer les pôles disponibles.",
    )

    pole_id = fields.Many2one(
        'sgao.pole', string='Pôle contributeur',
        required=True,
        # filtré par filiale si renseignée, sinon tous les pôles actifs
        # sauf le pôle porteur (géré via onchange + contrainte Python)
        domain="[('active', '=', True), ('company_id', '=', filiale_id)]",
    )

    responsable_offre_id = fields.Many2one(
        'res.users', string='Responsable Offre',
        domain="[('share', '=', False)]",
        help="Laisser vide pour utiliser le directeur du pôle.",
    )
    instructions = fields.Text(string='Instructions spécifiques')

    @api.onchange('filiale_id')
    def _onchange_filiale(self):
        """Réinitialise le pôle si la filiale change."""
        if self.pole_id and self.filiale_id and \
           self.pole_id.company_id != self.filiale_id:
            self.pole_id = False
            self.responsable_offre_id = False
        return {
            'domain': {
                'pole_id': [
                    ('active', '=', True),
                    ('company_id', '=', self.filiale_id.id if self.filiale_id else False),
                ]
            }
        }

    @api.onchange('pole_id')
    def _onchange_pole(self):
        """Auto-remplit la filiale et le RO depuis le pôle sélectionné."""
        if self.pole_id:
            # Auto-remplir la filiale
            if self.pole_id.company_id:
                self.filiale_id = self.pole_id.company_id
            # Auto-remplir RO depuis directeur du pôle
            if self.pole_id.responsable_id:
                self.responsable_offre_id = self.pole_id.responsable_id
            # Vérifier que ce n'est pas le pôle porteur
            porteur = self.wizard_id.pole_porteur_id
            if porteur and self.pole_id == porteur:
                self.pole_id = False
                return {
                    'warning': {
                        'title':   _('Pôle invalide'),
                        'message': _('Le pôle porteur ne peut pas être ajouté comme contributeur.'),
                    }
                }