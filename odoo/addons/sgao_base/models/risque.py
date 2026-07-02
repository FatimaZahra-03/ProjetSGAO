from odoo import models, fields


class SgaoRisque(models.Model):
    """
    Risque identifié lors de l'analyse de faisabilité.
    Peut être lié à une opportunité ou à une fiche analyse DAO.
    Types : TECHNIQUE, CLIENT, DELAI, RESSOURCES, AUTRES.
    """
    _name        = 'sgao.risque'
    _description = 'Risque identifié'
    _order       = 'niveau desc, type_risque'

    opportunite_id = fields.Many2one(
        'sgao.opportunite', string='Opportunité', ondelete='cascade', index=True
    )
    fiche_id = fields.Many2one(
        'sgao.fiche.analyse.dao', string='Fiche DAO', ondelete='cascade', index=True
    )

    type_risque = fields.Selection([
        ('technique',   'Technique'),
        ('client',      'Client'),
        ('delai',       'Délai'),
        ('ressources',  'Ressources'),
        ('financier',   'Financier'),
        ('autres',      'Autres'),
    ], string='Type de risque', required=True)

    description          = fields.Text(string='Description du risque', required=True)
    niveau               = fields.Selection([
        ('1_faible',  'Faible'),
        ('2_moyen',   'Moyen'),
        ('3_eleve',   'Élevé'),
        ('4_critique', 'Critique'),
    ], string='Niveau de risque', default='2_moyen')
    strategie_prevention = fields.Text(string='Stratégie de prévention / Mitigation')
    observation_rc_cps   = fields.Text(string='Référence RC/CPS')


