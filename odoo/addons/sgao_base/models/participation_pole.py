from odoo import models, fields, api, _
from odoo.exceptions import UserError
import logging

_logger = logging.getLogger(__name__)

_MENU_PARENT_XMLID    = 'sgao_frontend.menu_sgao_responsable'
_MENU_CD_PARENT_XMLID = 'sgao_frontend.menu_sgao_coordinateur'
_GROUP_RO_XMLID       = 'sgao_base.group_responsable_opp'
_GROUP_CD_XMLID       = 'sgao_base.group_coordinateur_etude'


class SgaoParticipationPole(models.Model):
    """
    Participation d'un pôle à une opportunité.

    Chaque opportunité peut impliquer plusieurs pôles :
      - 1 pôle PORTEUR  (obligatoire) : porte l'offre, prend la décision finale
      - N pôles CONTRIBUTEURS (facultatif) : apportent une expertise complémentaire

    Chaque participation dispose de son propre circuit :
        Pôle → Responsable Offre → Division → Coordinateur → Évaluateur → Fiche DAO

    Règle divisions multiples :
        Le RO peut affecter plusieurs divisions (division_ids).
        Il désigne obligatoirement une division_principale_id parmi elles.
        Seule la division principale pilote l'étude (évaluateur + fiche DAO).
        Les divisions secondaires reçoivent une notification et un accès lecture


    Machine d'états de la participation :
        en_attente        → pôle notifié, RO pas encore affecté
        affecte_ro        → RO désigné, attend affectation division/évaluateur
        affecte_cd        → divisions affectées, coordinateur désigné
        affecte_evaluateur → évaluateur désigné, fiche en cours
        a_valider         → fiche soumise GO/NOT GO, attend signature RO porteur
        a_valider_budget  → budget ≥ 5M, attend validateur budgétaire
        validee           → GO confirmé par RO porteur
        rejete            → NOT GO
    """
    _name        = 'sgao.participation.pole'
    _description = 'Participation d\'un pôle à une opportunité'
    _inherit     = ['mail.thread']
    _order       = 'role, sequence'
    _rec_name    = 'display_name'

    # ── Liens principaux ─────────────────────────────────────────────
    opportunite_id = fields.Many2one(
        'sgao.opportunite', string='Opportunité',
        required=True, ondelete='cascade', index=True,
    )
    pole_id = fields.Many2one(
        'sgao.pole', string='Pôle',
        required=True, tracking=True,
    )
    company_id = fields.Many2one(
        'res.company', string='Filiale',
        related='pole_id.company_id', store=True, readonly=True,
    )

    # ── Rôle ─────────────────────────────────────────────────────────
    role = fields.Selection([
        ('porteur',      '🏆 Pôle Porteur'),
        ('contributeur', '🤝 Pôle Contributeur'),
    ], string='Rôle', required=True, default='contributeur', tracking=True)

    sequence = fields.Integer(default=10)

    # ── Acteurs internes ─────────────────────────────────────────────
    responsable_offre_id = fields.Many2one(
        'res.users', string='Responsable Offre',
        tracking=True,
        domain="[('share', '=', False)]",
    )
    coordinateur_id = fields.Many2one(
        'res.users', string='Coordinateur Étude',
        tracking=True,
        domain="[('share', '=', False)]",
    )
    evaluateur_id = fields.Many2one(
        'res.users', string='Évaluateur',
        tracking=True,
        domain="[('share', '=', False)]",
    )
    division_ids = fields.Many2many(
        'sgao.division',
        'sgao_participation_division_rel',
        'participation_id', 'division_id',
        string='Divisions concernées',
        domain="[('pole_id', '=', pole_id)]",
    )

    # [v3] division_principale_id supprimé — une seule division par affectation

    # ── Fiche d'analyse ──────────────────────────────────────────────
    fiche_id = fields.Many2one(
        'sgao.fiche.analyse.dao', string='Fiche d\'analyse DAO',
        ondelete='set null',
    )
    fiche_statut = fields.Selection(
        related='fiche_id.statut_circuit',
        string='Statut fiche', readonly=True, store=False,
    )
    decision_fiche = fields.Selection(
        related='fiche_id.decision',
        string='Décision évaluateur', readonly=True, store=False,
    )

    # ── Statut de la participation ────────────────────────────────────
    statut = fields.Selection([
        ('en_attente',         'En attente'),
        ('affecte_ro',         'Affecté RO'),
        ('affecte_cd',         'Affecté Coordinateur'),
        ('affecte_evaluateur', 'Évaluation en cours'),
        ('a_valider',          'À valider'),
        ('a_valider_budget',   'À valider (Budget)'),
        ('validee',            'Validée — GO'),
        ('rejete',             'Rejetée — NOT GO'),
    ], string='Statut participation', default='en_attente', tracking=True, required=True)

    # ── Décision finale du RO porteur ────────────────────────────────
    decision_ro_porteur = fields.Selection([
        ('go',   'GO — Soumission confirmée'),
        ('nogo', 'NOT GO — Soumission abandonnée'),
    ], string='Décision finale RO Porteur', tracking=True)

    instructions = fields.Text(string='Instructions')

    # ── Computed ─────────────────────────────────────────────────────
    display_name = fields.Char(compute='_compute_display_name', store=True)

    @api.depends('pole_id', 'role', 'opportunite_id')
    def _compute_display_name(self):
        for rec in self:
            pole  = rec.pole_id.name or '?'
            role  = dict(rec._fields['role'].selection).get(rec.role, '')
            opp   = rec.opportunite_id.reference or '?'
            rec.display_name = f'{opp} — {pole} ({role})'

    # ── Actions workflow de la participation ──────────────────────────

    def action_affecter_ro(self, responsable_offre_id, instructions=None):
        """DG / Décisionnaire affecte le RO à ce pôle."""
        self.ensure_one()
        if not responsable_offre_id:
            raise UserError(_("Veuillez désigner un Responsable Offre."))
        self.responsable_offre_id = responsable_offre_id
        if instructions:
            self.instructions = instructions
        self.statut = 'affecte_ro'
        self.message_post(
            body=_('Affecté RO : %s') % self.env['res.users'].browse(responsable_offre_id).name
        )

    def action_affecter_division(self, division_ids, division_principale_id=None,
                                  coordinateur_id=None, instructions=None):
        """
        [v3] RO affecte une division (une seule division par participation).
        division_principale_id conservé pour compatibilité mais ignoré.
        """
        self.ensure_one()
        statuts_bloques = ['validee', 'rejete']
        if self.statut in statuts_bloques:
            labels = dict(self._fields['statut'].selection)
            raise UserError(_(
                "Impossible de ré-affecter : participation déjà terminée (statut = « %s »)."
            ) % labels.get(self.statut, self.statut))

        if not division_ids:
            raise UserError(_("Veuillez sélectionner au moins une division."))

        self.division_ids = [(6, 0, division_ids)]
        if coordinateur_id:
            self.coordinateur_id = coordinateur_id
        if instructions:
            self.instructions = instructions
        self.statut = 'affecte_cd'

        noms = ', '.join(self.division_ids.mapped('name'))
        body = _('Division affectée : <strong>%s</strong>') % noms
        if coordinateur_id:
            coord = self.env['res.users'].browse(coordinateur_id)
            body += _(' — Coordinateur : %s') % coord.name
        self.message_post(body=body)

    def action_affecter_evaluateur(self, evaluateur_id, instructions=None):
        """
        Chef de la division principale affecte l'évaluateur.

        Vérifie que l'utilisateur courant est bien le chef de la division principale
        (ou le coordinateur désigné). Les chefs des divisions secondaires ne peuvent
        pas déclencher cette action.
        """
        self.ensure_one()
        statuts_bloques = ['validee', 'rejete']
        if self.statut in statuts_bloques:
            labels = dict(self._fields['statut'].selection)
            raise UserError(_(
                "Impossible de ré-affecter : participation déjà terminée (statut = « %s »)."
            ) % labels.get(self.statut, self.statut))

        if not evaluateur_id:
            raise UserError(_("Veuillez désigner un Évaluateur."))

        # Vérifier que l'appelant est bien le pilote de l'étude
        user = self.env.user
        self._verifier_chef_division_principale(user)

        self.evaluateur_id = evaluateur_id
        if instructions:
            self.instructions = instructions
        self.statut = 'affecte_evaluateur'

        # Créer la fiche DAO automatiquement si absente
        self._auto_creer_fiche()

        # Créer/activer l'interface dédiée pour l'évaluateur
        evaluateur = self.env['res.users'].browse(evaluateur_id)
        self.env['sgao.evaluateur.interface'].provisionner(evaluateur)
        self.message_post(
            body=_('Évaluateur affecté : %s') % evaluateur.name
        )

    def _verifier_chef_division_principale(self, user):
        """[v3] Vérifie que l'utilisateur est habilité à affecter un évaluateur."""
        self.ensure_one()
        # Chef d'une division affectée
        if self.division_ids.filtered(lambda d: d.chef_division_id == user):
            return
        # Coordinateur désigné
        if self.coordinateur_id == user:
            return
        # RO de la participation
        if self.responsable_offre_id == user:
            return
        raise UserError(_(
            "Vous n'êtes pas habilité à affecter un évaluateur sur cette participation."
        ))

    def _auto_creer_fiche(self):
        """Crée automatiquement la fiche d'analyse DAO pour cette participation."""
        self.ensure_one()
        if not self.fiche_id:
            fiche = self.env['sgao.fiche.analyse.dao'].sudo().create({
                'opportunite_id':   self.opportunite_id.id,
                'participation_id': self.id,
            })
            self.fiche_id = fiche.id
            _logger.info(
                'SGAO — Fiche DAO créée automatiquement : %s pour participation %s',
                fiche.reference, self.display_name
            )

    def action_valider_budget(self):
        """Validateur Budget : GO budgétaire pour cette participation."""
        self.ensure_one()
        self._check_statut('a_valider_budget', 'Valider budget')
        self.statut = 'a_valider'
        if self.fiche_id and self.fiche_id.statut_circuit == 'a_valider_budget':
            self.fiche_id.sudo().write({
                'statut_circuit':        'en_attente_ro',
                'date_signature_budget': fields.Datetime.now(),
                'budget_valide_id':      self.env.user.id,
            })
        self.message_post(body=_('✓ Budget validé par %s') % self.env.user.name)

    def action_rejeter_budget(self):
        """Validateur Budget : NOT GO budgétaire pour cette participation."""
        self.ensure_one()
        self._check_statut('a_valider_budget', 'Rejeter budget')
        self.statut = 'rejete'
        if self.fiche_id:
            self.fiche_id.sudo().write({'statut_circuit': 'rejete'})
        self.message_post(body=_('✗ Rejeté (budget) par %s') % self.env.user.name)

    # ── Garde interne ─────────────────────────────────────────────────
    def _check_statut(self, expected, label):
        allowed = expected if isinstance(expected, (list, tuple)) else [expected]
        if self.statut not in allowed:
            labels = dict(self._fields['statut'].selection)
            raise UserError(_(
                "Action « %s » impossible : statut participation = « %s »."
            ) % (label, labels.get(self.statut, self.statut)))