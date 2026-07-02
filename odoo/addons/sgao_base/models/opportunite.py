import logging
_logger = logging.getLogger(__name__)

from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError
from datetime import date


class SgaoOpportunite(models.Model):
    """
    Opportunité Appel d'Offres — modèle central du SGAO.

    Machine d'états (RG01 → RG08) :
        nouveau
            ↓ Veilleur : action_initialiser         → initialise
            ↓ Veilleur : action_rejeter_veilleur     → non_selectionne  [FINAL]
        initialise
            ↓ DS : action_valider_etude              → selectionne_etude
            ↓ DS : action_rejeter_preselection       → non_selectionne  [FINAL]
        selectionne_etude
            ↓ DS : action_affecter_pole              → affecte_ro
        affecte_ro
            ↓ RO [nbrDivisions > 0] : action_affecter_division         → affecte_cd
            ↓ RO [nbrDivisions = 0] : action_affecter_direct_evaluateur → affecte_evaluateur
        affecte_cd
            ↓ Coordinateur (chef division principale) : action_affecter_evaluateur → affecte_evaluateur
        affecte_evaluateur
            ↓ N fiches soumises en parallèle                            → a_valider
        affecte_evaluateur
            ↓ RO : action_decision_finale_porteur(go)
                SI budget >= 5M MAD → a_valider_budget
                SINON               → validee          [FINAL]
            ↓ RO : action_decision_finale_porteur(nogo) → rejete        [FINAL]
        a_valider_budget
            ↓ VB : action_valider_budget             → validee           [FINAL]
            ↓ VB : action_rejeter_budget             → rejete_budget      [FINAL]
        validee                                   [FINAL]
        rejete / rejete_budget / non_selectionne / validee  [états terminaux]
    """
    _name        = 'sgao.opportunite'
    _description = "Opportunité Appel d'Offres"
    _inherit     = ['mail.thread', 'mail.activity.mixin']

    @api.model
    def search_read(self, domain=None, fields=None, offset=0, limit=None, order=None):
        _logger.info("SGAO_DEBUG search_read called: uid=%s, domain=%s, fields=%s, limit=%s, order=%s", self.env.uid, domain, fields, limit, order)
        res = super(SgaoOpportunite, self).search_read(domain=domain, fields=fields, offset=offset, limit=limit, order=order)
        _logger.info("SGAO_DEBUG search_read result count: %s", len(res))
        return res
    _order       = 'date_create desc'
    _rec_name    = 'reference'
    _active_name = 'active'

    active = fields.Boolean(string='Actif', default=True)

    tag_ids = fields.Many2many(
        'crm.tag',
        'sgao_opportunite_tag_rel',
        'opportunite_id', 'tag_id',
        string='Étiquettes',
    )

    # ── Identifiants ────────────────────────────────────────────────
    reference = fields.Char(
        string='Référence', copy=False, tracking=True
    )
    code_affaire = fields.Char(
        string='Code Affaire', readonly=True, copy=False, tracking=True
    )
    # ── Remplace crm.lead.name ───────────────────────────────────────
    name = fields.Char(
        string='Objet / Intitulé', required=True, tracking=True
    )
    objet = fields.Char(
        string='Objet (alias)',
        compute='_compute_objet', inverse='_inverse_objet',
        store=True,
    )

    @api.depends('name')
    def _compute_objet(self):
        for rec in self:
            rec.objet = rec.name

    def _inverse_objet(self):
        for rec in self:
            rec.name = rec.objet

    # ── Source & Type ────────────────────────────────────────────────
    source = fields.Selection([
        ('maroc_business',    'Maroc Business'),
        ('portail_ao',        'Portail national AO'),
        ('banque_mondiale',   'Banque Mondiale'),
        ('bad',               'BAD'),
        ('berd',              'BERD'),
        ('pnud',              'PNUD'),
        ('ue',                'Union Européenne'),
        ('autre_bailleur',    'Autre site bailleur'),
        ('ressource_interne', 'Ressource interne / Réseau'),
        ('contact_direct',    'Contact direct client'),
        ('presse',            'Presse / Journaux'),
        ('autre',             'Autre'),
    ], string='Source', required=True, tracking=True)

    lien_source = fields.Char(string='Lien / Référence source')

    type_ao = fields.Selection([
        ('ao_ouvert',              "Appel d'Offres Ouvert"),
        ('ao_restreint',           "Appel d'Offres Restreint"),
        ('consultation_directe',   'Consultation Directe'),
        ('consultation_restreinte', 'Consultation Restreinte'),
        ('ami',                    'AMI'),
        ('demande_proposition',    'DP — Demande de Propositions'),
        ('demande_qualification',  'DQ — Demande de Qualification'),
        ('gre_a_gre',              'Marché de gré à gré'),
        ('autre_type',             'Autre'),
    ], string="Type d'opportunité", required=True, tracking=True)

    procedure = fields.Selection([
        ('nationale',      'Nationale'),
        ('internationale', 'Internationale'),
        ('bailleur_spe',   'Procédure bailleur spécifique'),
    ], string='Procédure')

    lieu_remise = fields.Selection([
        ('ELECTRONIQUE', 'Électronique'),
        ('VISITE_LIEU',  'Visite lieu obligatoire'),
    ], string='Lieu de remise', default='ELECTRONIQUE')

    num_ordre = fields.Char(
        string="N° ordre source",
        tracking=True,
        help="Identifiant de l'AO sur la plateforme source (ex: 35101069 sur Maroc Business)."
    )
    is_international = fields.Boolean(
        string='International',
        default=False,
        tracking=True,
        help="Cocher si l'appel d'offres est de portée internationale."
    )

    # ── Client & Domaine ────────────────────────────────────────────
    partner_id = fields.Many2one(
        'res.partner',
        string="Client / Maître d'ouvrage",
        tracking=True,
    )

    client_id = fields.Many2one(
        'res.partner',
        string="Client / Maître d'ouvrage",
        tracking=True
    )
    client = fields.Char(
        string='Client (alias)',
        compute='_compute_client', inverse='_inverse_client',
        store=True,
    )

    @api.depends('client_id.name', 'partner_id.name')
    def _compute_client(self):
        for rec in self:
            rec.client = rec.client_id.name or rec.partner_id.name or ''

    def _inverse_client(self):
        for rec in self:
            if rec.client:
                partner = self.env['res.partner'].sudo().search([('name', '=', rec.client)], limit=1)
                if not partner:
                    partner = self.env['res.partner'].sudo().create({
                        'name': rec.client,
                        'is_company': True,
                    })
                rec.client_id = partner.id
                rec.partner_id = partner.id
            else:
                rec.client_id = False
                rec.partner_id = False

    pays   = fields.Char(string='Pays', default='Maroc')
    ville  = fields.Char(
        string='Ville / Région',
        help="Ville ou région de l'organisme (ex : Guelmim, Rabat)."
    )
    domaine     = fields.Selection([
        ('hydraulique',    'Hydraulique & Eau potable'),
        ('assainissement', 'Assainissement'),
        ('infrastructure', 'Infrastructure routière'),
        ('batiment',       'Bâtiment & Génie civil'),
        ('environnement',  'Environnement & Impact'),
        ('geotechnique',   'Géotechnique & Topographie'),
        ('si',             "Systèmes d'information"),
        ('energie',        'Énergie & Renouvelables'),
        ('conseil',        'Conseil & Management'),
        ('autre',          'Autre'),
    ], string='Domaine')

    financement = fields.Selection([
        ('aucun',          'Aucun / Non spécifié'),
        ('etat',           "Budget de l'État"),
        ('fonds_propres',  "Fonds propres de l'organisme"),
        ('bailleur',       'Bailleur de fonds international'),
        ('ppp',            'Partenariat Public-Privé'),
        ('fonds_regionaux', 'Fonds régionaux'),
    ], string='Financement')

    nom_bailleur = fields.Char(string='Nom du bailleur')
    num_pret     = fields.Char(string='N° de prêt / Projet')
    is_bailleur  = fields.Boolean(compute='_compute_is_bailleur', store=True)

    chef_file   = fields.Char(string='Chef de file / Mandataire')
    partenaires = fields.Char(string='Partenaires / Co-traitants')
    commentaire = fields.Text(string='Observations / Notes internes')

    description = fields.Text(string='Description de la mission')

    # ── Organisation interne ────────────────────────────────────────
    filiale_ids = fields.Many2many(
        'res.company',
        'sgao_opp_filiale_rel',
        'opportunite_id', 'company_id',
        string='Filiales impliquées',
        domain="[('is_filiale_cid', '=', True)]",
        tracking=True,
        help="Filiales CID participant à cet appel d'offres.",
    )

    participation_ids = fields.One2many(
        'sgao.participation.pole', 'opportunite_id',
        string='Participations pôles',
    )

    pole_id = fields.Many2one(
        'sgao.pole', string='Pôle porteur',
        compute='_compute_pole_porteur', store=True,
        tracking=True,
        help="Pôle porteur de l'offre (calculé depuis les participations).",
    )

    responsable_offre_id = fields.Many2one(
        'res.users', string='Responsable Offre (Porteur)',
        compute='_compute_responsable_porteur', store=True,
        tracking=True,
    )

    # ── Champs legacy conservés pour compatibilité ───────────────────
    division_ids = fields.Many2many(
        'sgao.division', 'sgao_opp_division_rel',
        'opportunite_id', 'division_id',
        string='Divisions concernées (porteur)',
        domain="[('pole_id', '=', pole_id)]",
        tracking=True,
    )
    nb_divisions = fields.Integer(
        string='Nombre de divisions', compute='_compute_nb_divisions', store=True
    )

    coordinateur_id = fields.Many2one(
        'res.users', string='Coordinateur Étude (CD)',
        tracking=True,
        domain="[('share', '=', False)]"
    )
    evaluateur_id = fields.Many2one(
        'res.users', string='Évaluateur (Ingénieur)',
        tracking=True,
        domain="[('share', '=', False)]"
    )
    validateur_budget_id = fields.Many2one(
        'res.users', string='Validateur Budget (DTS)',
        tracking=True,
        domain="[('share', '=', False)]"
    )
    instruction = fields.Text(string="Instructions d'affectation")

    # ── Dates ────────────────────────────────────────────────────────
    date_publication = fields.Date(string='Date de publication', default=fields.Date.today)
    date_remise      = fields.Date(string='Date limite de remise', required=True, tracking=True)
    visite_obligatoire = fields.Boolean(
        string='Visite des lieux obligatoire',
        default=False,
        tracking=True,
        help="Cocher si une visite sur site est exigée avant la soumission."
    )
    date_visite      = fields.Date(string='Date de la visite')
    date_create      = fields.Datetime(string='Date de création', default=fields.Datetime.now)

    modalite_remise = fields.Selection([
        ('electronique', 'Électronique'),
        ('physique',     'Physique'),
        ('mixte',        'Mixte'),
    ], string='Modalité de remise', default='electronique')
    adresse_retrait = fields.Char(
        string='Adresse de retrait DAO',
        help="Adresse physique où retirer le Dossier d'Appel d'Offres."
    )
    adresse_depot = fields.Char(string='Adresse de dépôt / soumission')

    cps_sur_portail = fields.Boolean(
        string='CPS disponible sur portail',
        default=False,
        tracking=True,
        help="Cocher si le CPS est téléchargeable directement sur le portail source."
    )

    # ── Budget ───────────────────────────────────────────────────────
    budget_estime      = fields.Float(string='Budget estimé', tracking=True)
    devise             = fields.Selection([
        ('MAD', 'MAD — Dirham marocain'),
        ('EUR', 'EUR — Euro'),
        ('USD', 'USD — Dollar américain'),
        ('GBP', 'GBP — Livre sterling'),
        ('XOF', 'XOF — Franc CFA (UEMOA)'),
        ('XAF', 'XAF — Franc CFA (CEMAC)'),
    ], string='Devise', default='MAD', required=True, tracking=True)
    caution_provisoire = fields.Float(string='Caution provisoire')
    financement_detail = fields.Char(string='Détail financement')
    besoin_validation_budget = fields.Boolean(
        string='Validation budget requise',
        compute='_compute_besoin_budget', store=True
    )

    # ── Statut (machine d'états) ─────────────────────────────────────
    statut = fields.Selection([
        ('nouveau',           'Nouveau'),
        ('initialise',        'Initialisé'),
        ('non_selectionne',   'Non sélectionné'),
        ('selectionne_etude', 'Sélectionné Étude'),
        ('affecte_ro',        'Affecté Responsable Offre'),
        ('affecte_cd',        'Affecté Coordinateur'),
        ('affecte_evaluateur', 'Évaluation en cours'),
        ('a_valider',         'À valider'),
        ('a_valider_budget',  'À valider (Budget)'),
        ('validee',           'Validée — GO'),
        ('rejete',            'Rejetée — NOT GO'),
        ('rejete_budget',     'Rejetée (Budget)'),
    ], string='Statut', default='nouveau', tracking=True, required=True)

    # ── Dossier DAO ──────────────────────────────────────────────────
    @property
    def _dossier_dao(self):
        dao = self.dao_ids[:1]
        if not dao:
            dao = self.env['sgao.dossier.dao'].create({'opportunite_id': self.id})
        return dao

    dao_nb_docs = fields.Integer(
        string='Nombre de pièces DAO',
        compute='_compute_dao_info', store=False,
    )
    has_rc = fields.Boolean(
        string='RC disponible',
        compute='_compute_dao_info', store=False,
    )
    has_cps = fields.Boolean(
        string='CPS disponible',
        compute='_compute_dao_info', store=False,
    )

    # [v3] Champs signature coordinateur supprimés

    # ── Relations ────────────────────────────────────────────────────
    fiche_dao_ids   = fields.One2many('sgao.fiche.analyse.dao', 'opportunite_id', string='Fiches Analyse DAO')
    rejet_line_ids  = fields.One2many(
        'sgao.justification', 'opportunite_id',
        string='Justifications de rejet',
    )
    rejet_count = fields.Integer(
        string='Nb rejets', compute='_compute_rejet_count', store=False,
    )

    @api.depends('rejet_line_ids')
    def _compute_rejet_count(self):
        for rec in self:
            rec.rejet_count = len(rec.rejet_line_ids)

    dao_ids         = fields.One2many('sgao.dossier.dao', 'opportunite_id', string='Dossiers DAO')
    risque_ids      = fields.One2many('sgao.risque',   'opportunite_id', string='Risques')
    veille_source_id = fields.Many2one(
        'sgao.veille', string='Veille source',
        ondelete='set null',
        help="Entrée de veille IA à l'origine de cette opportunité."
    )

    # ── Computed ─────────────────────────────────────────────────────
    jours_restants = fields.Integer(
        string='Jours restants',
        compute='_compute_jours',
        store=False,
        compute_sudo=False,
    )
    urgence = fields.Selection([
        ('depasse', 'Dépassé'),
        ('urgent',  'Urgent (≤ 7j)'),
        ('proche',  'Proche (≤ 14j)'),
        ('ok',      'OK'),
    ], string='Urgence', compute='_compute_urgence', store=True, compute_sudo=False)

    fiche_count = fields.Integer(compute='_compute_fiche_count')

    # ════════════════════════════════════════════════════════════════
    #  COMPUTES
    # ════════════════════════════════════════════════════════════════

    @api.depends('participation_ids', 'participation_ids.pole_id', 'participation_ids.role')
    def _compute_pole_porteur(self):
        for rec in self:
            porteur = rec.participation_ids.filtered(lambda p: p.role == 'porteur')[:1]
            rec.pole_id = porteur.pole_id if porteur else False

    @api.depends('participation_ids', 'participation_ids.responsable_offre_id', 'participation_ids.role')
    def _compute_responsable_porteur(self):
        for rec in self:
            porteur = rec.participation_ids.filtered(lambda p: p.role == 'porteur')[:1]
            rec.responsable_offre_id = porteur.responsable_offre_id if porteur else False

    @api.depends('dao_ids', 'dao_ids.nb_docs', 'dao_ids.has_rc', 'dao_ids.has_cps')
    def _compute_dao_info(self):
        for rec in self:
            dao = rec.dao_ids[:1]
            if dao:
                rec.dao_nb_docs = dao.nb_docs
                rec.has_rc      = dao.has_rc
                rec.has_cps     = dao.has_cps
            else:
                rec.dao_nb_docs = 0
                rec.has_rc      = False
                rec.has_cps     = False

    @api.depends('source')
    def _compute_is_bailleur(self):
        bailleurs = {'banque_mondiale', 'bad', 'berd', 'pnud', 'ue', 'autre_bailleur'}
        for rec in self:
            rec.is_bailleur = rec.source in bailleurs

    @api.depends('budget_estime', 'devise')
    def _compute_besoin_budget(self):
        for rec in self:
            rec.besoin_validation_budget = (
                rec.devise == 'MAD' and rec.budget_estime >= 5000000
            )

    @api.depends('division_ids')
    def _compute_nb_divisions(self):
        for rec in self:
            rec.nb_divisions = len(rec.division_ids)

    @api.depends('date_remise')
    def _compute_jours(self):
        today = date.today()
        for rec in self:
            if rec.date_remise:
                rec.jours_restants = (rec.date_remise - today).days
            else:
                rec.jours_restants = 0

    @api.depends('date_remise')
    def _compute_urgence(self):
        today = date.today()
        for rec in self:
            if rec.date_remise:
                delta = (rec.date_remise - today).days
                if delta < 0:
                    rec.urgence = 'depasse'
                elif delta <= 7:
                    rec.urgence = 'urgent'
                elif delta <= 14:
                    rec.urgence = 'proche'
                else:
                    rec.urgence = 'ok'
            else:
                rec.urgence = 'ok'

    def _compute_fiche_count(self):
        for rec in self:
            rec.fiche_count = len(rec.fiche_dao_ids)

    # ════════════════════════════════════════════════════════════════
    #  CONSTRAINS
    # ════════════════════════════════════════════════════════════════

    @api.constrains('date_remise')
    def _check_date_remise(self):
        today = date.today()
        for rec in self:
            if rec.date_remise and rec.date_remise < today:
                raise ValidationError(_(
                    "La date limite de remise (%s) est déjà dépassée. "
                    "Veuillez vérifier la date avant d'enregistrer l'opportunité."
                ) % rec.date_remise.strftime('%d/%m/%Y'))

    # ════════════════════════════════════════════════════════════════
    #  CREATE — séquence automatique
    # ════════════════════════════════════════════════════════════════

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('code_affaire'):
                vals['code_affaire'] = self.env['ir.sequence'].next_by_code('sgao.code.affaire') or 'Nouveau'
        return super().create(vals_list)

    # ════════════════════════════════════════════════════════════════
    #  GARDES INTERNES
    # ════════════════════════════════════════════════════════════════

    def _check_statut(self, expected, label):
        allowed = expected if isinstance(expected, (list, tuple)) else [expected]
        if self.statut not in allowed:
            labels = dict(self._fields['statut'].selection)
            raise UserError(_(
                "Action « %s » impossible : statut actuel = « %s »."
            ) % (label, labels.get(self.statut, self.statut)))

    def _check_group(self, xml_id, label):
        if not self.env.user.has_group(xml_id):
            raise UserError(_("Droits insuffisants pour « %s ».") % label)

    # ════════════════════════════════════════════════════════════════
    #  WORKFLOW — RG01 à RG08
    # ════════════════════════════════════════════════════════════════

    def action_initialiser(self):
        self.ensure_one()
        self._check_statut('nouveau', 'Initialiser')
        self._check_group('sgao_base.group_veilleur_opp', 'Initialiser')
        self.statut = 'initialise'
        self.message_post(body=_('✓ Initialisé par le veilleur : %s') % self.env.user.name)

    def action_rejeter_veilleur(self):
        self.ensure_one()
        self._check_statut('nouveau', 'Rejeter (Veilleur)')
        self._check_group('sgao_base.group_veilleur_opp', 'Rejeter (Veilleur)')
        return self._ouvrir_wizard_rejet(
            acteur='veilleur',
            action_apres='_do_rejeter_veilleur',
        )

    def _do_rejeter_veilleur(self):
        self.ensure_one()
        self.statut = 'non_selectionne'
        self.sudo().write({'active': False})
        self.message_post(body=_('✗ Rejeté par le veilleur : %s') % self.env.user.name)

    def rejeter_veilleur_avec_justification(self, justification):
        """Rejet veilleur depuis le frontend OWL.
        justification : liste de dicts [{motif_key, commentaire}] ou string (legacy).
        """
        self.ensure_one()
        self._check_statut('nouveau', 'Rejeter (Veilleur)')
        self._check_group('sgao_base.group_veilleur_opp', 'Rejeter (Veilleur)')

        # Accepter les deux formats : liste ou string
        if isinstance(justification, str):
            lines = [{'motif_key': False, 'commentaire': justification.strip()}]
        else:
            lines = justification or []

        if not lines or not any(l.get('motif_key') or l.get('commentaire') for l in lines):
            raise UserError(_("Veuillez saisir au moins une justification pour le rejet."))

        from .justification import MOTIFS_SELECTION
        motif_map = dict(MOTIFS_SELECTION)
        lines_html = ''
        for line in lines:
            motif_key = line.get('motif_key') or False
            commentaire = (line.get('commentaire') or '').strip()
            if not motif_key and not commentaire:
                continue
            self.env['sgao.justification'].create({
                'opportunite_id': self.id,
                'acteur':         'veilleur',
                'acteur_user_id': self.env.user.id,
                'motif_key':      motif_key or False,
                'commentaire':    commentaire or False,
            })
            motif_label = motif_map.get(motif_key, '') if motif_key else ''
            if motif_label and commentaire:
                lines_html += f'<li><b>{motif_label}</b> — {commentaire}</li>'
            elif motif_label:
                lines_html += f'<li><b>{motif_label}</b></li>'
            else:
                lines_html += f'<li>{commentaire}</li>'

        self.statut = 'non_selectionne'
        self.sudo().write({'active': False})
        self.message_post(body=_(
            '<p>✗ <b>Rejet — Veilleur</b> par %s</p><ul>%s</ul>'
        ) % (self.env.user.name, lines_html or '<li>—</li>'))

    def action_valider_etude(self):
        self.ensure_one()
        self._check_statut('initialise', 'Valider pour étude')
        self._check_group('sgao_base.group_decisionnaire_strategique', 'Valider pour étude')
        self.statut = 'selectionne_etude'
        self.message_post(body=_('✓ Sélectionné pour étude par %s') % self.env.user.name)

    def action_rejeter_preselection(self):
        self.ensure_one()
        self._check_statut('initialise', 'Rejeter')
        self._check_group('sgao_base.group_decisionnaire_strategique', 'Rejeter')
        return self._ouvrir_wizard_rejet(
            acteur='decisionnaire',
            action_apres='do_rejeter_preselection',
        )

    def do_rejeter_preselection(self):
        self.ensure_one()
        self._check_group('sgao_base.group_decisionnaire_strategique', 'Rejeter')
        self.statut = 'non_selectionne'

    def rejeter_avec_justification(self, justif_lines):
        self.ensure_one()
        self._check_statut('initialise', 'Rejeter')
        self._check_group('sgao_base.group_decisionnaire_strategique', 'Rejeter')
        self.statut = 'non_selectionne'
        motif_map = dict([
            (k, l) for k, l in
            self.env['sgao.justification.helper'].get_motifs('decisionnaire')
            + self.env['sgao.justification.helper'].get_motifs('all')
        ])
        lines_html = ''
        for line in (justif_lines or []):
            motif_key   = line.get('motif_key', '')
            motif_label = line.get('motif_label') or motif_map.get(motif_key, motif_key)
            commentaire = line.get('commentaire', '')
            if not motif_key and not commentaire:
                continue
            self.env['sgao.justification'].create({
                'opportunite_id': self.id,
                'acteur':         'decisionnaire',
                'acteur_user_id': self.env.user.id,
                'motif_key':      motif_key or False,
                'commentaire':    commentaire or False,
            })
            if motif_label and commentaire:
                lines_html += f'<li><b>{motif_label}</b> — {commentaire}</li>'
            elif motif_label:
                lines_html += f'<li><b>{motif_label}</b></li>'
            else:
                lines_html += f'<li>{commentaire}</li>'
        self.message_post(body=_(
            '<p>✗ <b>Rejet — Décisionnaire stratégique</b> par %s</p><ul>%s</ul>'
        ) % (self.env.user.name, lines_html or '<li>—</li>'))

    def action_affecter_pole(self):
        """RG03 — DG affecte le pôle PORTEUR (Sélectionné → Affecté RO)."""
        self.ensure_one()
        self._check_statut('selectionne_etude', 'Affecter au pôle')
        self._check_group('sgao_base.group_decisionnaire_strategique', 'Affecter au pôle')
        porteur = self.participation_ids.filtered(lambda p: p.role == 'porteur')[:1]
        if not porteur:
            raise UserError(_(
                "Veuillez sélectionner un Pôle Porteur et son Responsable Offre avant d'affecter."
            ))
        if not porteur.responsable_offre_id:
            raise UserError(_("Veuillez désigner un Responsable Offre pour le pôle porteur."))
        if not self.code_affaire:
            self.code_affaire = self.env['ir.sequence'].next_by_code('sgao.code.affaire')
        porteur.statut = 'affecte_ro'
        self.statut = 'affecte_ro'
        self.message_post(
            body=_('Affecté pôle porteur : %s — RO : %s — Code affaire : %s\nFiliales : %s') % (
                porteur.pole_id.name,
                porteur.responsable_offre_id.name,
                self.code_affaire,
                ', '.join(self.filiale_ids.mapped('name')) or '—',
            )
        )

    def action_ajouter_contributeur(self, pole_id, responsable_offre_id=None, instructions=None):
        self.ensure_one()
        self._check_group('sgao_base.group_responsable_opp', 'Ajouter un pôle contributeur')
        statuts_autorises = ['affecte_ro', 'affecte_cd', 'affecte_evaluateur']
        if self.statut not in statuts_autorises:
            raise UserError(_(
                "L'ajout de pôles contributeurs n'est possible qu'après l'affectation du pôle porteur."
            ))
        existe = self.participation_ids.filtered(lambda p: p.pole_id.id == pole_id)
        if existe:
            raise UserError(_(
                "Le pôle « %s » participe déjà à cette opportunité."
            ) % existe[0].pole_id.name)
        vals = {
            'opportunite_id': self.id,
            'pole_id':        pole_id,
            'role':           'contributeur',
            'statut':         'en_attente',
        }
        if responsable_offre_id:
            vals['responsable_offre_id'] = responsable_offre_id
            vals['statut'] = 'affecte_ro'
        if instructions:
            vals['instructions'] = instructions
        participation = self.env['sgao.participation.pole'].create(vals)
        pole_name = self.env['sgao.pole'].browse(pole_id).name
        self.message_post(body=_('🤝 Pôle contributeur ajouté : %s') % pole_name)
        return participation

    def action_supprimer_contributeur(self, participation_id):
        self.ensure_one()
        self._check_group('sgao_base.group_responsable_opp', 'Retirer un contributeur')
        participation = self.env['sgao.participation.pole'].browse(participation_id)
        if participation.role == 'porteur':
            raise UserError(_("Impossible de retirer le pôle porteur."))
        if participation.statut not in ('en_attente', 'affecte_ro'):
            raise UserError(_(
                "Impossible de retirer le pôle « %s » : évaluation déjà en cours."
            ) % participation.pole_id.name)
        pole_name = participation.pole_id.name
        participation.unlink()
        self.message_post(body=_('Pôle contributeur retiré : %s') % pole_name)

    def action_decision_finale_porteur(self, decision, motif=None):
        """SOURCE UNIQUE DE VERITE — Decision finale GO/NOT GO du RO porteur."""
        self.ensure_one()
        self._check_group('sgao_base.group_responsable_opp', 'Decision finale')
        self._check_statut(
            ['affecte_evaluateur', 'a_valider', 'a_valider_budget', 'rejete_budget'],
            'Decision finale RO Porteur'
        )
        porteur = self.participation_ids.filtered(lambda p: p.role == 'porteur')[:1]
        if not porteur:
            raise UserError(_("Aucun pole porteur defini sur cette opportunite."))
        parts_en_attente = self.participation_ids.filtered(
            lambda p: p.statut not in ('validee', 'rejete', 'a_valider_budget', 'a_valider')
        )
        if parts_en_attente:
            noms = ', '.join(parts_en_attente.mapped('pole_id.name'))
            raise UserError(_(
                "Impossible de décider : les pôles suivants n'ont pas encore soumis "
                "leur fiche d'analyse : %s.\n"
                "Le RO ne peut décider qu'après réception de toutes les fiches."
            ) % noms)
        if decision == 'go':
            porteur.decision_ro_porteur = 'go'
            porteur.statut = 'validee'
            if self.besoin_validation_budget:
                self.statut = 'a_valider_budget'
                target_circuit = 'a_valider_budget'
                body = _('Décision GO — Budget >= 5M MAD — Transmis au Validateur Budgétaire.')
            else:
                # [v3] Plus de signature — validée directement
                self.statut = 'validee'
                target_circuit = 'valide'
                body = _('Décision finale GO — Validée par %s') % self.env.user.name
            if motif:
                body += _('\nMotif : %s') % motif
            self.message_post(body=body)
            fiches = self.fiche_dao_ids.filtered(lambda f: f.statut_circuit == 'en_attente_ro')
            for fiche in fiches:
                try:
                    fiche.sudo().action_decision_ro(decision='go', target_circuit=target_circuit)
                except Exception as e:
                    _logger.warning(
                        'action_decision_finale_porteur: fiche %s erreur propagation : %s',
                        fiche.id, e
                    )
        elif decision == 'nogo':
            porteur.decision_ro_porteur = 'nogo'
            porteur.statut = 'rejete'
            return self._ouvrir_wizard_rejet(
                acteur='responsable_offre',
                action_apres='_do_decision_finale_nogo',
            )
        else:
            raise UserError(_("Décision invalide. Valeurs : 'go' ou 'nogo'."))

    def _do_decision_finale_nogo(self):
        self.ensure_one()
        self.statut = 'rejete'
        self.sudo().write({'active': False})

    def nogo_avec_justification(self, justif_lines):
        self.ensure_one()
        self._check_group('sgao_base.group_responsable_opp', 'Décision finale')
        self._check_statut(
            ['a_valider', 'a_valider_budget', 'rejete_budget', 'affecte_evaluateur'],
            'Décision finale RO Porteur'
        )
        parts_en_attente = self.participation_ids.filtered(
            lambda p: p.statut not in ('validee', 'rejete', 'a_valider_budget', 'a_valider')
        )
        if parts_en_attente:
            noms = ', '.join(parts_en_attente.mapped('pole_id.name'))
            raise UserError(_(
                "Impossible de décider : les pôles suivants n'ont pas encore soumis "
                "leur fiche d'analyse : %s."
            ) % noms)
        porteur = self.participation_ids.filtered(lambda p: p.role == 'porteur')[:1]
        if porteur:
            porteur.decision_ro_porteur = 'nogo'
            porteur.statut = 'rejete'
        self.statut = 'rejete'
        justif_text = ' / '.join(filter(None, [
            l.get('motif_label', '') or l.get('commentaire', '')
            for l in (justif_lines or [])
        ]))
        for fiche in self.fiche_dao_ids.filtered(lambda f: f.statut_circuit == 'en_attente_ro'):
            try:
                fiche.sudo().action_decision_ro(decision='nogo', justification=justif_text or None)
            except Exception as e:
                _logger.warning('nogo_avec_justification: fiche %s erreur : %s', fiche.id, e)
        lines_html = ''
        for line in (justif_lines or []):
            motif_key   = line.get('motif_key', '')
            motif_label = line.get('motif_label', '')
            commentaire = line.get('commentaire', '')
            if not motif_key and not commentaire:
                continue
            self.env['sgao.justification'].create({
                'opportunite_id': self.id,
                'acteur':         'responsable_offre',
                'acteur_user_id': self.env.user.id,
                'motif_key':      motif_key or False,
                'commentaire':    commentaire or False,
            })
            if motif_label and commentaire:
                lines_html += f'<li><b>{motif_label}</b> — {commentaire}</li>'
            elif motif_label:
                lines_html += f'<li><b>{motif_label}</b></li>'
            else:
                lines_html += f'<li>{commentaire}</li>'
        self.message_post(body=_(
            '<p>✗ <b>NOT GO — Décision finale RO Porteur</b> par %s</p><ul>%s</ul>'
        ) % (self.env.user.name, lines_html or '<li>—</li>'))
        self.sudo().write({'active': False})

    # ════════════════════════════════════════════════════════════════
    #  RG04 — AFFECTATION DIVISIONS & ÉVALUATEUR
    # ════════════════════════════════════════════════════════════════

    def action_affecter_division(self, division_ids=None, division_principale_id=None,
                                  coordinateur_id=None, instructions=None, pole_id=None):
        """RG04 — Responsable Opp affecte aux divisions → Coordinateur.

        [v3] Délègue à participation_pole.action_affecter_division() qui gère
        la division principale et les notifications des divisions secondaires.

        division_principale_id : id de la division pilote (obligatoire si ≥ 2 divisions)
        pole_id : id du pôle du RO (passé depuis le frontend)
        """
        self.ensure_one()
        self._check_group('sgao_base.group_responsable_opp', 'Affecter aux divisions')

        participation = self._get_ma_participation(pole_id=pole_id)

        if participation:
            if participation.statut in ('validee', 'rejete'):
                labels = dict(participation._fields['statut'].selection)
                raise UserError(_(
                    "Impossible d'affecter : participation déjà terminée (statut = « %s »)."
                ) % labels.get(participation.statut, participation.statut))

            # Déléguer à la participation — c'est elle qui gère la principale
            # et notifie les divisions secondaires
            participation.action_affecter_division(
                division_ids=division_ids or [],
                division_principale_id=division_principale_id,
                coordinateur_id=coordinateur_id,
                instructions=instructions,
            )

            # Mettre à jour les champs legacy UNIQUEMENT pour le porteur
            if participation.role == 'porteur':
                if division_ids:
                    self.division_ids = [(6, 0, division_ids)]
                if coordinateur_id:
                    self.coordinateur_id = coordinateur_id
                self.statut = 'affecte_cd'
        else:
            # Fallback legacy
            if self.statut not in ('affecte_ro', 'affecte_cd'):
                raise UserError(_(
                    "Action « Affecter aux divisions » impossible : "
                    "aucune participation trouvée pour ce pôle."
                ))
            if not division_ids:
                raise UserError(_("Veuillez sélectionner au moins une division."))

            if division_ids:
                self.division_ids = [(6, 0, division_ids)]
            if coordinateur_id:
                self.coordinateur_id = coordinateur_id
            self.statut = 'affecte_cd'

    def action_affecter_direct_evaluateur(self, evaluateur_id=None, instructions=None, pole_id=None):
        """RG04 — Responsable Opp affecte directement à l'évaluateur (sans division)."""
        self.ensure_one()
        self._check_group('sgao_base.group_responsable_opp', "Affecter à l'évaluateur")
        participation = self._get_ma_participation(pole_id=pole_id)
        if participation:
            if participation.statut in ('validee', 'rejete'):
                labels = dict(participation._fields['statut'].selection)
                raise UserError(_(
                    "Impossible d'affecter : participation déjà terminée (statut = « %s »)."
                ) % labels.get(participation.statut, participation.statut))
            if evaluateur_id:
                participation.evaluateur_id = evaluateur_id
            if not participation.evaluateur_id:
                raise UserError(_("Veuillez désigner un Évaluateur."))
            participation.statut = 'affecte_evaluateur'
            participation._auto_creer_fiche()
            # [FIX] Créer/activer l'interface dédiée pour l'évaluateur
            evaluateur = self.env['res.users'].browse(
                evaluateur_id if evaluateur_id else participation.evaluateur_id.id
            )
            self.env['sgao.evaluateur.interface'].provisionner(evaluateur)
            if participation.role == 'porteur':
                if evaluateur_id:
                    self.evaluateur_id = evaluateur_id
                self.statut = 'affecte_evaluateur'
        else:
            self._check_statut('affecte_ro', "Affecter directement à l'évaluateur")
            if evaluateur_id:
                self.evaluateur_id = evaluateur_id
            if not self.evaluateur_id:
                raise UserError(_("Veuillez désigner un Évaluateur."))
            self.statut = 'affecte_evaluateur'
            self._auto_creer_fiche_dao()
            # [FIX] Créer/activer l'interface dédiée pour l'évaluateur (fallback legacy)
            self.env['sgao.evaluateur.interface'].provisionner(self.evaluateur_id)
        body = _("Affecté à l'évaluateur : %s") % (
            self.env['res.users'].browse(evaluateur_id).name if evaluateur_id
            else (participation.evaluateur_id.name if participation else self.evaluateur_id.name)
        )
        if instructions:
            body += _('\nInstructions : %s') % instructions
        self.message_post(body=body)

    def action_affecter_evaluateur(self, evaluateur_id=None, instructions=None, division_id=None):
        """RG04 — Coordinateur (chef division principale) affecte à l'Évaluateur Opp.

        [v3] La recherche de participation se fait en priorité via
        division_principale_id pour éviter toute ambiguïté quand plusieurs
        divisions sont affectées à la même participation.

        Seul le chef de la division principale (ou le coordinateur désigné)
        peut déclencher cette action. Les chefs de divisions secondaires
        reçoivent une UserError explicite.

        division_id : id de la division du coordinateur (passé depuis le frontend)
        """
        self.ensure_one()
        self._check_group('sgao_base.group_coordinateur_etude', "Affecter à l'évaluateur")

        user = self.env.user
        participation = False

        # 1. Par division_id passé
        if division_id:
            participation = self.participation_ids.filtered(
                lambda p: any(d.id == int(division_id) for d in p.division_ids)
            )[:1]

        # 2. Via chef de division
        if not participation:
            participation = self.participation_ids.filtered(
                lambda p: p.coordinateur_id == user
            )[:1]

        # 4. Fallback legacy : chef de n'importe quelle division
        if not participation:
            participation = self.participation_ids.filtered(
                lambda p: p.division_ids.filtered(lambda d: d.chef_division_id == user)
            )[:1]

        if participation:
            if participation.statut in ('validee', 'rejete'):
                labels = dict(participation._fields['statut'].selection)
                raise UserError(_(
                    "Participation déjà terminée (statut = « %s »)."
                ) % labels.get(participation.statut, participation.statut))

            # Déléguer à participation_pole qui vérifie les droits division principale
            # et crée la fiche DAO + interface évaluateur
            participation.action_affecter_evaluateur(
                evaluateur_id=evaluateur_id,
                instructions=instructions,
            )

            if participation.role == 'porteur':
                if evaluateur_id:
                    self.evaluateur_id = evaluateur_id
                self.statut = 'affecte_evaluateur'
        else:
            # Fallback legacy
            if self.statut not in ('affecte_cd', 'affecte_evaluateur'):
                raise UserError(_(
                    "Action « Affecter à l'évaluateur » impossible : "
                    "aucune participation trouvée pour cette division."
                ))
            if evaluateur_id:
                self.evaluateur_id = evaluateur_id
            if not self.evaluateur_id:
                raise UserError(_("Veuillez désigner un Évaluateur."))
            self.statut = 'affecte_evaluateur'
            self._auto_creer_fiche_dao()
            # [FIX] Créer/activer l'interface dédiée pour l'évaluateur (fallback legacy)
            self.env['sgao.evaluateur.interface'].provisionner(self.evaluateur_id)

        nom_eval = (
            self.env['res.users'].browse(evaluateur_id).name if evaluateur_id
            else (participation.evaluateur_id.name if participation else self.evaluateur_id.name)
        )
        body = _("Évaluateur affecté : %s") % nom_eval
        if instructions:
            body += _('\nInstructions : %s') % instructions
        self.message_post(body=body)

    # ════════════════════════════════════════════════════════════════
    #  HELPERS INTERNES
    # ════════════════════════════════════════════════════════════════

    def _get_ma_participation(self, pole_id=None):
        """Retourne la participation du RO courant sur cette opportunité."""
        user = self.env.user
        ctx_pole_id = pole_id or self.env.context.get('sgao_pole_id')
        if ctx_pole_id:
            part = self.participation_ids.filtered(
                lambda p: p.pole_id.id == int(ctx_pole_id)
            )
            if part:
                return part[:1]
        part = self.participation_ids.filtered(lambda p: p.responsable_offre_id == user)
        if part:
            return part[:1]
        part = self.participation_ids.filtered(
            lambda p: p.pole_id and p.pole_id.responsable_id == user
        )
        if part:
            return part[:1]
        return False

    def _check_participation_statut(self, participation, expected_list, label):
        if participation.statut not in expected_list:
            labels = dict(participation._fields['statut'].selection)
            raise UserError(_(
                "Action « %s » impossible : statut de votre participation = « %s ».\n"
                "Statuts acceptés : %s"
            ) % (
                label,
                labels.get(participation.statut, participation.statut),
                ', '.join(labels.get(s, s) for s in expected_list)
            ))

    def _auto_creer_fiche_dao(self):
        """Crée automatiquement une fiche DAO si aucune n'existe encore."""
        if not self.fiche_dao_ids:
            self.env['sgao.fiche.analyse.dao'].sudo().create({'opportunite_id': self.id})

    # ════════════════════════════════════════════════════════════════
    #  BUDGET & DÉCISION FINALE
    # ════════════════════════════════════════════════════════════════

    def action_valider_budget(self):
        self.ensure_one()
        self._check_statut('a_valider_budget', 'Valider le budget')
        self._check_group('sgao_base.group_validateur_budgetaire', 'Valider le budget')
        fiche = self.fiche_dao_ids.filtered(lambda f: f.statut_circuit == 'a_valider_budget')[:1]
        if fiche:
            fiche.sudo().action_valider_budget()
        else:
            self.statut = 'a_valider'
            self.message_post(body=_(
                'Budget valide par %s (aucune fiche en attente de validation).'
            ) % self.env.user.name)

    def action_rejeter_budget(self):
        self.ensure_one()
        self._check_statut('a_valider_budget', 'Rejeter (budget)')
        self._check_group('sgao_base.group_validateur_budgetaire', 'Rejeter (budget)')
        return self._ouvrir_wizard_rejet(
            acteur='validateur_budgetaire',
            action_apres='_do_rejeter_budget',
        )

    def _do_rejeter_budget(self):
        self.ensure_one()
        fiche = self.fiche_dao_ids.filtered(lambda f: f.statut_circuit == 'a_valider_budget')[:1]
        if fiche:
            fiche.sudo().action_rejeter_budget()
        else:
            self.statut = 'rejete_budget'
            self.message_post(body=_('Budget rejete.'))
        self.sudo().write({'active': False})

    def rejeter_budget_avec_justification(self, justif_lines):
        self.ensure_one()
        self._check_statut('a_valider_budget', 'Rejeter (budget)')
        self._check_group('sgao_base.group_validateur_budgetaire', 'Rejeter (budget)')
        fiche = self.fiche_dao_ids.filtered(lambda f: f.statut_circuit == 'a_valider_budget')[:1]
        if fiche:
            justif_text = ' / '.join(filter(None, [
                l.get('motif_label', '') or l.get('commentaire', '')
                for l in (justif_lines or [])
            ]))
            fiche.sudo().action_rejeter_budget(justification=justif_text or None)
        lines_html = ''
        for line in (justif_lines or []):
            motif_key   = line.get('motif_key', '')
            motif_label = line.get('motif_label', '')
            commentaire = line.get('commentaire', '')
            if not motif_key and not commentaire:
                continue
            self.env['sgao.justification'].create({
                'opportunite_id': self.id,
                'acteur':         'validateur_budgetaire',
                'acteur_user_id': self.env.user.id,
                'motif_key':      motif_key or False,
                'commentaire':    commentaire or False,
            })
            if motif_label and commentaire:
                lines_html += f'<li><b>{motif_label}</b> — {commentaire}</li>'
            elif motif_label:
                lines_html += f'<li><b>{motif_label}</b></li>'
            else:
                lines_html += f'<li>{commentaire}</li>'
        self.message_post(body=_(
            '<p>Rejet budgetaire par %s</p><ul>%s</ul>'
        ) % (self.env.user.name, lines_html or '<li>—</li>'))
        self.sudo().write({'active': False})

    # [v3] action_valider_ro supprimé — utiliser action_decision_finale_porteur directement

    def action_modifier_decision(self, nouvelle_decision=None, motif=None):
        self.ensure_one()
        self._check_group('sgao_base.group_responsable_opp', 'Modifier la décision')
        if self.statut not in ('a_valider', 'rejete', 'validee'):
            raise UserError(_(
                "La modification de décision n'est possible qu'après l'étape de validation RO."
            ))
        fiche = self.fiche_dao_ids[:1]
        if fiche and fiche.statut_circuit == 'valide':
            raise UserError(_(
                "La fiche DAO a déjà été signée par le DG. "
                "La décision est définitive et ne peut plus être modifiée."
            ))
        if nouvelle_decision == 'go':
            self.statut = 'validee'
            label = 'GO — Validée'
        elif nouvelle_decision == 'nogo':
            self.statut = 'rejete'
            label = 'NOT GO — Rejetée'
        else:
            raise UserError(_("Décision invalide. Valeurs acceptées : 'go' ou 'nogo'."))
        if fiche and fiche.statut_circuit in ('en_attente_ro', 'en_attente_dg'):
            fiche.sudo().write({'decision_ro': nouvelle_decision})
        body = _('⚙ Décision modifiée → %s par %s') % (label, self.env.user.name)
        if motif:
            body += _('\nMotif : %s') % motif
        self.message_post(body=body)

    # [v3] action_signer_cd supprimé — signature coordinateur non requise

    # ── Navigation ───────────────────────────────────────────────────

    def action_voir_fiche(self):
        self.ensure_one()
        return {
            'type':      'ir.actions.act_window',
            'name':      'Fiche Analyse DAO',
            'res_model': 'sgao.fiche.analyse.dao',
            'view_mode': 'form',
            'domain':    [('opportunite_id', '=', self.id)],
            'context':   {'default_opportunite_id': self.id},
        }

    def action_creer_fiche(self):
        self.ensure_one()
        self._auto_creer_fiche_dao()
        fiche = self.fiche_dao_ids[:1]
        return {
            'type':      'ir.actions.act_window',
            'name':      'Fiche Analyse DAO',
            'res_model': 'sgao.fiche.analyse.dao',
            'view_mode': 'form',
            'res_id':    fiche.id,
        }

    def unlink(self):
        statuts_terminaux = {'nouveau', 'initialise', 'non_selectionne', 'rejete', 'rejete_budget', 'validee'}
        for opp in self:
            if opp.statut not in statuts_terminaux:
                raise UserError(_(
                    "Impossible de supprimer l'opportunite %s (statut : %s). "
                    "Seules les opportunites en statut Nouveau, Initialise ou Rejetee peuvent etre supprimees."
                ) % (opp.reference, dict(self._fields['statut'].selection).get(opp.statut, opp.statut)))
        return super().unlink()

    # ════════════════════════════════════════════════════════════════
    #  Helper : ouverture du wizard de justification de rejet
    # ════════════════════════════════════════════════════════════════

    def _ouvrir_wizard_rejet(self, acteur, action_apres=None):
        self.ensure_one()
        ctx = dict(
            default_opportunite_id=self.id,
            default_acteur=acteur,
            sgao_rejet_action=action_apres,
        )
        return {
            'type':      'ir.actions.act_window',
            'name':      'Justification du rejet',
            'res_model': 'sgao.justification.wizard',
            'view_mode': 'form',
            'views':     [(False, 'form')],
            'target':    'new',
            'context':   ctx,
        }
    def get_participations_for_coordinateur(self):
        """
        Retourne toutes les participations (porteur + contributeurs) de cette
        opportunité, en sudo pour contourner les record rules qui pourraient
        bloquer la visibilité des participations contributeurs sans division.
        Accessible aux coordinateurs et chefs de division.
        """
        self.ensure_one()
        parts = self.env['sgao.participation.pole'].sudo().search([
            ('opportunite_id', '=', self.id)
        ], order='role desc, id asc')
        result = []
        for p in parts:
            result.append({
                'id':                   p.id,
                'role':                 p.role,
                'pole_id':              [p.pole_id.id, p.pole_id.name] if p.pole_id else False,
                'company_id':           [p.company_id.id, p.company_id.name] if p.company_id else False,
                'responsable_offre_id': [p.responsable_offre_id.id, p.responsable_offre_id.name] if p.responsable_offre_id else False,
                'coordinateur_id':      [p.coordinateur_id.id, p.coordinateur_id.name] if p.coordinateur_id else False,
                'evaluateur_id':        [p.evaluateur_id.id, p.evaluateur_id.name] if p.evaluateur_id else False,
                'statut':               p.statut,
                'decision_fiche':       p.decision_fiche,
                'instructions':         p.instructions,
                'division_ids':         p.division_ids.ids,
            })
        return result