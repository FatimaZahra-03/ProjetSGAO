from odoo import models, fields, api, _
import logging

_logger = logging.getLogger(__name__)


class SgaoFiliale(models.Model):
    """
    Extension de res.company pour les filiales CID.

    Chaque société Odoo représentant une filiale du groupe CID
    est enrichie de champs SGAO :
      - is_filiale_cid  : flag pour filtrer les filiales CID
      - type_filiale    : type métier (ingenierie / developpement / conseil / holding)
      - pole_ids        : pôles rattachés à cette filiale

    Utilisation :
        # Récupérer toutes les filiales CID actives
        filiales = env['res.company'].search([('is_filiale_cid', '=', True)])

        # Filtrer les pôles d'une filiale
        poles = filiale.pole_ids
    """
    _inherit = 'res.company'

    is_filiale_cid = fields.Boolean(
        string='Filiale CID',
        default=False,
        help="Cocher si cette société est une filiale du groupe CID participant au SGAO."
    )

    type_filiale = fields.Selection([
        ('holding',      'CID Holding (Société mère)'),
        ('ingenierie',   'CID Ingénierie'),
        ('developpement', 'CID Développement'),
        ('conseil',      'CID Conseil'),
        ('autre',        'Autre filiale'),
    ], string='Type de filiale')

    # Pôles rattachés à cette filiale (calculé depuis sgao.pole)
    pole_ids = fields.One2many(
        'sgao.pole', 'company_id',
        string='Pôles SGAO',
        domain=[('active', '=', True)],
    )

    nb_poles = fields.Integer(
        string='Nombre de pôles',
        compute='_compute_nb_poles',
        store=True,
    )

    @api.depends('pole_ids')
    def _compute_nb_poles(self):
        for company in self:
            company.nb_poles = len(company.pole_ids)

    def action_voir_poles(self):
        """Ouvre la liste des pôles de cette filiale."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Pôles — %s') % self.name,
            'res_model': 'sgao.pole',
            'view_mode': 'list,form',
            'domain': [('company_id', '=', self.id)],
            'context': {'default_company_id': self.id},
        }