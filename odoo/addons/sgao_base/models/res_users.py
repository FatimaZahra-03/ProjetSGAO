from odoo import models, fields

class ResUsers(models.Model):
    _inherit = 'res.users'

    matricule = fields.Char(string='Matricule', size=20, copy=False)
    role_sgao = fields.Selection([
        ('decisionnaire',  'Décisionnaire Stratégique (DG)'),
        ('veilleur',       'Veilleur Opportunité (DAF)'),
        ('responsable',    'Responsable Opportunité (DP)'),
        ('coordinateur',   'Coordinateur Étude (CD)'),
        ('evaluateur',     'Évaluateur Opportunité (Ingénieur)'),
        ('validateur',     'Validateur Budgétaire (DTS)'),
        ('cadre_admin',    'Cadre Administratif (CA)'),
    ], string='Rôle SGAO principal')

    pole_id = fields.Many2one('sgao.pole', string='Pôle principal')
    division_id = fields.Many2one(
        'sgao.division', string='Division principale',
        domain="[('pole_id', '=', pole_id)]"
    )
