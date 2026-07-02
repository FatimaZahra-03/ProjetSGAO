# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import UserError


# ══════════════════════════════════════════════════════════════════════════════
#  Référentiel des motifs — défini en dur comme Selection
#  Avantage : toujours disponible, aucune donnée BDD requise, aucun droit d'accès
# ══════════════════════════════════════════════════════════════════════════════

ACTEURS = [
    ('all',                   'Tous les acteurs'),
    ('veilleur',              'Veilleur Opportunité'),
    ('decisionnaire',         'Décisionnaire stratégique'),
    ('evaluateur',            'Évaluateur'),
    ('validateur_budgetaire', 'Validateur budgétaire'),
    ('responsable_offre',     'Responsable offre'),
]

# Motifs regroupés par acteur — (clé technique, libellé affiché)
MOTIFS_PAR_ACTEUR = {
    'all': [
        ('perimetre_cid',     'Hors périmètre métier CID'),
        ('delai_insuffisant', 'Délai de réponse insuffisant'),
        ('ressources_indispo','Ressources internes indisponibles'),
        ('risque_contractuel','Risque contractuel trop élevé'),
        ('concurrence',       'Concurrence trop forte / faibles chances de succès'),
        ('info_insuffisantes','Informations insuffisantes sur l\'appel d\'offres'),
    ],
    'veilleur': [
        ('ao_non_pertinent',  'Appel d\'offres non pertinent pour CID'),
        ('doublon_ao',        'Doublon avec un AO déjà enregistré'),
        ('ao_annule',         'AO annulé ou suspendu par le maître d\'ouvrage'),
        ('hors_zone_geo',     'Hors zone géographique d\'intervention'),
    ],
    'decisionnaire': [
        ('non_aligne_strat',  'Opportunité non alignée avec la stratégie CID'),
        ('marche_non_prio',   'Marché non prioritaire cette année'),
        ('partenariat_indispo','Partenariat requis non disponible'),
    ],
    'evaluateur': [
        ('tech_non_maitrisee','Exigences techniques non maîtrisées'),
        ('manque_references', 'Manque de références similaires'),
        ('equipe_insuffisante','Équipe projet insuffisante pour les profils requis'),
        ('cdc_ambigu',        'Cahier des charges incomplet ou ambigu'),
    ],
    'validateur_budgetaire': [
        ('hors_enveloppe',    'Budget estimé hors enveloppe allouée'),
        ('rentabilite_faible','Rentabilité prévisionnelle insuffisante'),
        ('risque_financier',  'Risque financier non couvert'),
        ('tresorerie',        'Trésorerie insuffisante pour l\'avance requise'),
    ],
    'responsable_offre': [
        ('dossier_incomplet', 'Dossier de candidature incomplet'),
        ('non_conformite',    'Non-conformité aux exigences administratives'),
        ('offre_non_compet',  'Offre financière non compétitive'),
        ('delai_depot',       'Délai de dépôt dépassé ou trop court'),
    ],
}

# Liste plate pour le champ Selection (communs + tous acteurs spécifiques)
MOTIFS_SELECTION = (
    MOTIFS_PAR_ACTEUR['all']
    + MOTIFS_PAR_ACTEUR['veilleur']
    + MOTIFS_PAR_ACTEUR['decisionnaire']
    + MOTIFS_PAR_ACTEUR['evaluateur']
    + MOTIFS_PAR_ACTEUR['validateur_budgetaire']
    + MOTIFS_PAR_ACTEUR['responsable_offre']
)

# Clés communes accessibles à tous les acteurs
MOTIFS_COMMUNS_KEYS = {k for k, _ in MOTIFS_PAR_ACTEUR['all']}


def motifs_for_acteur(acteur):
    """Retourne la liste [(clé, libellé)] pour un acteur donné + motifs communs."""
    communs   = MOTIFS_PAR_ACTEUR.get('all', [])
    specifics = MOTIFS_PAR_ACTEUR.get(acteur, [])
    return communs + specifics


# ══════════════════════════════════════════════════════════════════════════════
#  Lignes de justification stockées sur l'opportunité
# ══════════════════════════════════════════════════════════════════════════════

class SgaoJustification(models.Model):
    """
    Historique des rejets : chaque rejet crée une ou plusieurs lignes
    rattachées à l'opportunité.
    """

    _name        = 'sgao.justification'
    _description = 'Justification'
    _order       = 'date desc'

    opportunite_id = fields.Many2one(
        'sgao.opportunite', string='Opportunité',
        required=True, ondelete='cascade', index=True,
    )
    acteur = fields.Selection(
        ACTEURS, string='Acteur', required=True,
    )
    acteur_user_id = fields.Many2one(
        'res.users', string='Par', default=lambda self: self.env.user,
    )
    date = fields.Datetime(
        string='Date', default=fields.Datetime.now, readonly=True,
    )
    motif_key = fields.Selection(
        MOTIFS_SELECTION, string='Motif prédéfini',
    )
    commentaire = fields.Char(string='Commentaire libre')

    @api.constrains('motif_key', 'commentaire')
    def _check_au_moins_un(self):
        for rec in self:
            if not rec.motif_key and not rec.commentaire:
                raise UserError(
                    _("Chaque ligne doit avoir au moins un motif ou un commentaire.")
                )

    def name_get(self):
        motif_map = dict(MOTIFS_SELECTION)
        res = []
        for r in self:
            label = motif_map.get(r.motif_key, r.motif_key) if r.motif_key else r.commentaire or '—'
            res.append((r.id, label))
        return res


# ══════════════════════════════════════════════════════════════════════════════
#  Wizard de saisie des justifications
# ══════════════════════════════════════════════════════════════════════════════

class SgaoJustificationWizard(models.TransientModel):
    """
    Wizard générique de saisie de justifications de rejet.
    Contexte attendu :
        default_opportunite_id  : id de l'opportunité
        default_acteur          : clé de l'acteur
        sgao_rejet_action       : méthode à appeler sur l'opportunité après confirmation
    """

    _name        = 'sgao.justification.wizard'
    _description = 'Wizard — Justification'

    opportunite_id = fields.Many2one(
        'sgao.opportunite', string='Opportunité',
        required=True, readonly=True,
    )
    acteur = fields.Selection(
        ACTEURS, string='Acteur', required=True, readonly=True,
    )
    acteur_label = fields.Char(
        string='Rôle', compute='_compute_acteur_label',
    )
    line_ids = fields.One2many(
        'sgao.justification.wizard.line', 'wizard_id',
        string='Justifications',
    )

    @api.depends('acteur')
    def _compute_acteur_label(self):
        mapping = dict(ACTEURS)
        for rec in self:
            rec.acteur_label = mapping.get(rec.acteur, '')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        res['line_ids'] = [(0, 0, {})]
        return res

    def action_confirmer(self):
        """Valide les justifications puis déclenche l'action de rejet."""
        self.ensure_one()

        if not self.line_ids:
            raise UserError(_("Veuillez saisir au moins une justification avant de confirmer."))

        for line in self.line_ids:
            if not line.motif_key and not line.commentaire:
                raise UserError(
                    _("Une ligne est vide. Sélectionnez un motif ou saisissez un commentaire.")
                )

        opp = self.opportunite_id
        motif_map = dict(MOTIFS_SELECTION)

        # 1. Persister les lignes
        for line in self.line_ids:
            self.env['sgao.justification'].create({
                'opportunite_id': opp.id,
                'acteur':         self.acteur,
                'acteur_user_id': self.env.user.id,
                'motif_key':      line.motif_key or False,
                'commentaire':    line.commentaire or False,
            })

        # 2. Chatter
        acteur_label = dict(ACTEURS).get(self.acteur, self.acteur)
        lines_html = ''
        for line in self.line_ids:
            motif_label = motif_map.get(line.motif_key, '') if line.motif_key else ''
            comm        = line.commentaire or ''
            if motif_label and comm:
                lines_html += f'<li><b>{motif_label}</b> — {comm}</li>'
            elif motif_label:
                lines_html += f'<li><b>{motif_label}</b></li>'
            else:
                lines_html += f'<li>{comm}</li>'

        opp.message_post(body=_(
            '<p>✗ <b>Rejet — %(acteur)s</b> par %(user)s</p><ul>%(lines)s</ul>'
        ) % {'acteur': acteur_label, 'user': self.env.user.name, 'lines': lines_html})

        # 3. Action métier de rejet
        action_name = self.env.context.get('sgao_rejet_action')
        if action_name:
            getattr(opp, action_name)()

        return {'type': 'ir.actions.act_window_close'}

    def action_annuler(self):
        return {'type': 'ir.actions.act_window_close'}


class SgaoJustificationWizardLine(models.TransientModel):
    """Ligne de justification dans le wizard."""

    _name        = 'sgao.justification.wizard.line'
    _description = 'Ligne wizard — Justification'

    wizard_id = fields.Many2one(
        'sgao.justification.wizard', required=True, ondelete='cascade',
    )
    motif_key = fields.Selection(
        MOTIFS_SELECTION, string='Motif prédéfini',
    )
    commentaire = fields.Char(string='Commentaire libre')

    @api.onchange('wizard_id')
    def _filter_motifs(self):
        """Filtre dynamique — géré côté JS pour la Selection."""
        pass


class SgaoJustificationHelper(models.AbstractModel):
    """Modèle helper pour exposer les motifs au frontend JS."""

    _name        = 'sgao.justification.helper'
    _description = 'Helper — motifs de justification'

    @api.model
    def get_motifs(self, acteur='all'):
        """Retourne la liste des motifs pour un acteur donné + communs.
        Appelé par orm.call(model, 'get_motifs', [acteur]) depuis le frontend OWL.
        """
        return [{'key': k, 'label': l} for k, l in motifs_for_acteur(acteur)]