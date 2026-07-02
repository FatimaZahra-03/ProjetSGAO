from odoo import models, fields, api, _
from odoo.exceptions import UserError
from datetime import datetime
import logging

_logger = logging.getLogger(__name__)


class SgaoFicheAnalyseDao(models.Model):
    """
    Fiche d'Analyse DAO — document clé du SGAO.

    Circuit complet (conforme au diagramme STM) :

        brouillon
            ↓ Évaluateur remplit la fiche et soumet : action_soumettre_decision
                [NO GO] → rejete_ro  [FINAL]
                [GO]    → en_attente_ro

        en_attente_ro
            ↓ BARRIÈRE FORK/JOIN : le RO ne peut décider que lorsque TOUTES
              les fiches (porteur + contributeurs) sont en en_attente_ro.
              _sync_statut_opportunite() passe l'opportunité à 'a_valider'
              quand cette condition est remplie.
              La décision RO est déclenchée depuis l'opportunité via
              action_decision_finale_porteur() — source unique de vérité.
              action_decision_ro() sur la fiche est appelée en cascade
              depuis cette méthode et ne fait QUE propager la décision
              sur le circuit de la fiche (pas de logique budget ici).
                [NO GO] → rejete_ro  [FINAL]
                [GO]    → validee_budget (si budget < 5M MAD)
                        → a_valider_budget (si budget ≥ 5M MAD)

        a_valider_budget
            ↓ Validateur budgétaire valide : action_valider_budget
                → validee_budget
            ↓ Validateur budgétaire rejette : action_rejeter_budget
                → rejete_budget  [FINAL]

        validee_budget  [FINAL — si budget >= 5M MAD]
            ↓ Validateur budgétaire valide → valide  [FINAL]

        valide  [FINAL — circuit complet, pas de signature requise]

    NOTE ARCHITECTURE :
        La vérification budget (≥ 5M MAD) est effectuée UNIQUEMENT dans
        opportunite.action_decision_finale_porteur(). action_decision_ro()
        sur la fiche reçoit le résultat ('go_budget' ou 'go') et positionne
        directement le bon statut_circuit sans recalculer.
    """
    _name        = 'sgao.fiche.analyse.dao'
    _description = "Fiche d'Analyse DAO"
    _inherit     = ['mail.thread', 'mail.activity.mixin']
    _rec_name    = 'reference'

    reference = fields.Char(
        string='Référence fiche', readonly=True, copy=False, default='Nouveau'
    )
    opportunite_id = fields.Many2one(
        'sgao.opportunite', string='Opportunité',
        required=True, ondelete='cascade', index=True,
        # [FIX PDF BLANC] Charger l'opp même si archivée (active=False après décision finale)
        context={'active_test': False},
    )

    # ── Lien vers la participation (pôle porteur ou contributeur) ────
    participation_id = fields.Many2one(
        'sgao.participation.pole', string='Participation pôle',
        ondelete='cascade', index=True,
        help="Pôle (porteur ou contributeur) auquel cette fiche est rattachée.",
        # [FIX PDF BLANC] Charger la participation même si archivée
        context={'active_test': False},
    )
    pole_id = fields.Many2one(
        'sgao.pole', string='Pôle',
        related='participation_id.pole_id', store=True, readonly=True,
    )
    role_participation = fields.Selection(
        related='participation_id.role', string='Rôle du pôle',
        store=True, readonly=True,
    )

    # ── Champs liés pour affichage détails opportunité ───────────────
    # store=True : les valeurs sont copiées en base au moment de la création/màj
    # → survivent à l'archivage de l'opportunité (active=False après soumission)
    opp_objet        = fields.Char(related='opportunite_id.objet',         string="Objet de l'AO",             readonly=True, store=True)
    opp_client       = fields.Char(related='opportunite_id.client',        string="Maître d'ouvrage / Client",  readonly=True, store=True)
    opp_domaine      = fields.Selection(related='opportunite_id.domaine',  string="Domaine",                   readonly=True, store=True)
    opp_budget       = fields.Float(related='opportunite_id.budget_estime',string="Budget estimé",             readonly=True, store=True)
    opp_devise       = fields.Selection(related='opportunite_id.devise',   string="Devise",                    readonly=True, store=True)
    opp_date_remise  = fields.Date(related='opportunite_id.date_remise',   string="Date limite de remise",     readonly=True, store=True)
    opp_code_affaire = fields.Char(related='opportunite_id.code_affaire',  string="Code d'affaire",            readonly=True, store=True)
    opp_reference    = fields.Char(related='opportunite_id.reference',     string="Référence opportunité",     readonly=True, store=True)
    opp_pays         = fields.Char(related='opportunite_id.pays',          string="Pays",                      readonly=True, store=True)
    opp_source       = fields.Selection(related='opportunite_id.source',        string="Source",                    readonly=True, store=True)
    opp_evaluateur   = fields.Many2one(related='opportunite_id.evaluateur_id', string="Évaluateur",            readonly=True, store=True, context={'active_test': False})
    opp_besoin_budget = fields.Boolean(related='opportunite_id.besoin_validation_budget', string="Budget ≥ 5M", readonly=True, store=True)

    # ── Décision évaluateur ──────────────────────────────────────────
    decision = fields.Selection([
        ('go',   'GO — Soumission recommandée'),
        ('nogo', 'NOT GO — Soumission déconseillée'),
    ], string='Décision évaluateur', tracking=True)

    # ── Décision RO ──────────────────────────────────────────────────
    decision_ro = fields.Selection([
        ('go',   'GO — Validé par RO'),
        ('nogo', 'NOT GO — Rejeté par RO'),
    ], string='Décision RO', tracking=True)

    # ── Analyse ──────────────────────────────────────────────────────
    justification              = fields.Text(string='Justification évaluateur')
    justification_ro           = fields.Text(string='Justification décision RO')
    justification_refus_budget = fields.Text(string='Justification refus budget')
    observations_rc_cps        = fields.Text(string='Observations RC / CPS')
    etude_faisabilite          = fields.Text(string='Étude de faisabilité — Notes internes')
    equipe_proposee            = fields.Text(string='Équipe proposée')
    planning_execution         = fields.Text(string="Planning d'exécution estimé")

    # ── Circuit de signatures ─────────────────────────────────────────
    statut_circuit = fields.Selection([
        ('brouillon',               'Brouillon'),
        ('en_attente_evaluateur',   'En attente Évaluateur'),
        ('en_attente_ro',           'En attente RO'),
        ('validee_ro',              'Validée par RO'),
        ('a_valider_budget',        'À valider Budget'),
        ('rejete_ro',               'Rejeté RO'),
        ('validee_budget',          'Validée Budget'),
        ('rejete_budget',           'Rejeté Budget'),
        ('valide',                  'Validée — Finalisée'),
    ], string='Statut circuit', default='brouillon', tracking=True)

    # ── Signatures ───────────────────────────────────────────────────
    # Signature 1 — Évaluateur (soumission)
    date_signature_evaluateur = fields.Datetime(string='Soumis par Évaluateur le')
    evaluateur_signe_id       = fields.Many2one('res.users', string='Évaluateur signataire')

    # Signature 2 — Validateur Budget (si budget >= 5M MAD)
    date_signature_budget = fields.Datetime(string='Validé budget le')
    budget_valide_id      = fields.Many2one('res.users', string='Validateur budget signataire')
    
    # Alias / compatibilité avec le rapport et la vue DG
    dts_signe_id = fields.Many2one(
        'res.users', string='DTS signataire (compatibilité)',
        related='budget_valide_id', readonly=True
    )
    date_signature_dts = fields.Datetime(
        string='Date signature DTS (compatibilité)',
        related='date_signature_budget', readonly=True
    )

    # Signatures RO et DG supprimées — validation budgétaire = étape finale

    date_creation = fields.Datetime(string='Date de création', default=fields.Datetime.now)

    # Lien vers l'évaluateur (via participation)
    evaluateur_id = fields.Many2one(
        related='participation_id.evaluateur_id',
        string='Évaluateur',
        store=True, readonly=True,
    )

    # ── Relations ────────────────────────────────────────────────────
    risque_ids = fields.One2many('sgao.risque', 'fiche_id', string='Risques identifiés')

    # ════════════════════════════════════════════════════════════════
    #  CREATE
    # ════════════════════════════════════════════════════════════════

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('reference', 'Nouveau') == 'Nouveau':
                vals['reference'] = self.env['ir.sequence'].next_by_code('sgao.fiche.dao') or 'Nouveau'
        fiches = super().create(vals_list)
        # Synchroniser participation.fiche_id automatiquement
        for fiche in fiches:
            if fiche.participation_id and not fiche.participation_id.fiche_id:
                fiche.participation_id.sudo().fiche_id = fiche.id
        return fiches

    # ════════════════════════════════════════════════════════════════
    #  GARDES INTERNES
    # ════════════════════════════════════════════════════════════════

    def _check_circuit(self, expected, label):
        allowed = expected if isinstance(expected, (list, tuple)) else [expected]
        if self.statut_circuit not in allowed:
            labels = dict(self._fields['statut_circuit'].selection)
            raise UserError(_(
                "Action « %s » impossible : circuit en étape « %s »."
            ) % (label, labels.get(self.statut_circuit, self.statut_circuit)))

    def _check_group(self, xml_id, label):
        if not self.env.user.has_group(xml_id):
            raise UserError(_("Droits insuffisants pour « %s ».") % label)

    # ════════════════════════════════════════════════════════════════
    #  ÉTAPE 1 — ÉVALUATEUR SOUMET LA FICHE
    # ════════════════════════════════════════════════════════════════
    #  POINT D'ENTRÉE UNIFIÉ FRONTEND — Évaluateur soumet sa décision
    #  brouillon → en_attente_ro (GO) ou rejete_ro (NO GO)
    #  Conforme au diagramme : pas d'étape intermédiaire en_attente_evaluateur
    # ════════════════════════════════════════════════════════════════

    def action_soumettre_decision(self, decision='go', justification=None):
        """
        Point d'entrée unique du bouton « Soumettre la décision ».
        GO et NOT GO passent tous les deux en en_attente_ro.
        Le RO voit la recommandation de l'évaluateur et tranche en dernier ressort.

        Gère aussi le cas où la fiche est déjà en_attente_evaluateur
        (données existantes migrées) pour compatibilité.
        """
        self.ensure_one()

        # Compatibilité : accepter brouillon ET en_attente_evaluateur (ancien circuit)
        # Si déjà en_attente_ro → déjà soumis, rien à faire
        if self.statut_circuit == 'en_attente_ro':
            _logger.info('action_soumettre_decision: fiche %s déjà en en_attente_ro — ignoré', self.id)
            return
        if self.statut_circuit not in ('brouillon', 'en_attente_evaluateur'):
            raise UserError(_(
                "Action « Soumettre » impossible : circuit en étape « %s ».\n"
                "Cette action est possible uniquement depuis Brouillon."
            ) % dict(self._fields['statut_circuit'].selection).get(self.statut_circuit, self.statut_circuit))

        user = self.env.user
        is_allowed = (
            user.has_group('sgao_base.group_evaluateur_opp')
            or user.has_group('sgao_base.group_coordinateur_etude')
            or user.has_group('sgao_base.group_responsable_opp')
            or user.has_group('base.group_system')
        )
        if not is_allowed:
            raise UserError(_(
                "Droits insuffisants pour « Soumettre ».\n"
                "Seuls les Évaluateurs, Coordinateurs ou Responsables peuvent soumettre une fiche."
            ))

        if decision not in ('go', 'nogo'):
            raise UserError(_("Décision invalide. Valeurs acceptées : 'go' ou 'nogo'."))

        # Enregistrer la décision évaluateur
        self.decision                  = decision
        self.date_signature_evaluateur = datetime.now()
        self.evaluateur_signe_id       = user

        if justification:
            self.justification = justification

        # GO et NO GO → tous les deux en en_attente_ro.
        # Le RO voit la recommandation de l'évaluateur (GO ou NOT GO)
        # et prend la décision finale après consultation de toutes les fiches.
        self.statut_circuit = 'en_attente_ro'
        if self.participation_id:
            self.participation_id.sudo().statut = 'a_valider'
        self._sync_statut_opportunite()

        if decision == 'go':
            self.message_post(
                body=_('✅ GO — Fiche soumise par %s. En attente de décision RO.') % user.name
            )
        else:
            self.message_post(
                body=_('⚠️ NOT GO — Recommandation défavorable soumise par %s. En attente de décision RO.') % user.name
            )
        # NE PAS archiver l'opportunité — le filtrage par statut suffit pour masquer
        # L'archivage casse le rapport PDF et la vue détail (Many2one retourne vide)
        # if self.opportunite_id:
        #     self.opportunite_id.sudo().active = False

    # NOTE: _get_report_values sur le modèle document n'est pas appelé en Odoo 19.
    # Le fix PDF blanc est géré par IrActionsReportSgao dans ce même fichier.

    def action_soumettre(self):
        """
        Compatibilité : ancienne méthode conservée.
        Redirige vers action_soumettre_decision(go).
        """
        self.ensure_one()
        if self.statut_circuit in ('brouillon', 'en_attente_evaluateur'):
            return self.action_soumettre_decision(decision=self.decision or 'go')
        raise UserError(_(
            "Action « Soumettre » impossible : circuit en étape « %s »."
        ) % dict(self._fields['statut_circuit'].selection).get(self.statut_circuit, self.statut_circuit))

    def action_decision_evaluateur(self, decision, justification=None):
        """
        Compatibilité : ancienne méthode conservée.
        Redirige vers action_soumettre_decision.
        """
        self.ensure_one()
        return self.action_soumettre_decision(decision=decision, justification=justification)

    # ════════════════════════════════════════════════════════════════
    #  ÉTAPE 3 — RO PREND LA DÉCISION FINALE
    #  en_attente_ro → validee_ro (GO) ou rejete_ro (NO GO)
    # ════════════════════════════════════════════════════════════════

    def action_decision_ro(self, decision, justification=None, target_circuit=None):
        """Propage la décision RO sur le circuit de cette fiche.

        Appelée en cascade depuis opportunite.action_decision_finale_porteur()
        qui est la SOURCE UNIQUE DE VÉRITÉ pour la décision et la logique budget.

        decision       : 'go' ou 'nogo'
        justification  : texte libre optionnel
        target_circuit : statut_circuit cible calculé par l'appelant —
                         'validee_budget' (budget < 5M MAD) ou
                         'a_valider_budget' (budget >= 5M MAD).
                         Pour 'nogo', ignoré (toujours rejete_ro).

        La vérification budget NE SE FAIT PAS ici.
        """
        self.ensure_one()
        self._check_circuit('en_attente_ro', 'Décision RO')
        self._check_group('sgao_base.group_responsable_opp', 'Décision RO')

        if decision not in ('go', 'nogo'):
            raise UserError(_("Décision invalide. Valeurs acceptées : 'go' ou 'nogo'."))

        self.decision_ro = decision
        if justification:
            self.justification_ro = justification

        if decision == 'nogo':
            self.statut_circuit = 'rejete_ro'
            if self.participation_id:
                self.participation_id.sudo().statut = 'rejete'
            self.message_post(body=_('❌ Décision RO : NOT GO — Rejeté par %s') % self.env.user.name)
            return

        # GO → positionner le statut_circuit transmis par l'appelant
        circuit = target_circuit or 'valide'
        # [v3] validee_budget remplacé par valide (plus de signature)
        if circuit == 'validee_budget':
            circuit = 'valide'
        self.statut_circuit = circuit
        if circuit == 'a_valider_budget':
            if self.participation_id:
                self.participation_id.sudo().statut = 'a_valider_budget'
            self.message_post(body=_('⚙ Décision RO : GO — Budget >= 5M MAD, transmis au Validateur Budgétaire.'))
        else:
            if self.participation_id:
                self.participation_id.sudo().statut = 'validee'
            self.message_post(body=_('✅ Décision RO : GO — Validée (%s).') % self.env.user.name)

    # ════════════════════════════════════════════════════════════════
    #  ÉTAPE 4A — VALIDATION BUDGÉTAIRE (si budget >= 5M MAD)
    #  a_valider_budget → validee_budget ou rejete_budget
    # ════════════════════════════════════════════════════════════════

    def action_valider_budget(self):
        """Validateur budgétaire approuve — a_valider_budget → validee_budget."""
        self.ensure_one()
        self._check_circuit('a_valider_budget', 'Valider budget')
        self._check_group('sgao_base.group_validateur_budgetaire', 'Valider budget')

        self.date_signature_budget = datetime.now()
        self.budget_valide_id      = self.env.user
        # [v3] Plus de signature — validee_budget = étape finale
        self.statut_circuit        = 'valide'

        opp = self.opportunite_id
        opp.statut = 'validee'

        if self.participation_id:
            self.participation_id.sudo().statut = 'validee'

        self.message_post(body=_('✅ Budget validé par %s — Opportunité validée.') % self.env.user.name)
        opp.message_post(body=_('✓ Budget validé — Opportunité finalisée.'))

    def action_rejeter_budget(self, justification=None):
        """Validateur budgétaire rejette — a_valider_budget → rejete_budget [FINAL]."""
        self.ensure_one()
        self._check_circuit('a_valider_budget', 'Rejeter budget')
        self._check_group('sgao_base.group_validateur_budgetaire', 'Rejeter budget')

        if justification:
            self.justification_refus_budget = justification

        self.statut_circuit = 'rejete_budget'

        opp = self.opportunite_id
        opp.statut = 'rejete_budget'

        if self.participation_id:
            self.participation_id.sudo().statut = 'rejete'

        self.message_post(body=_('❌ Budget rejeté par %s.') % self.env.user.name)
        opp.message_post(body=_('✗ Budget rejeté — Opportunité clôturée.'))

    # ════════════════════════════════════════════════════════════════
    #  [v3] Signatures RO et DG supprimées
    #  Circuit final : validee_budget → valide (géré dans action_valider_budget)
    #  Compatibilité : action_signer_ro et action_signer_dg redirigent vers valide
    # ════════════════════════════════════════════════════════════════

    def action_signer_ro(self):
        """[v3] Compatibilité — redirige directement vers valide."""
        self.ensure_one()
        if self.statut_circuit in ('validee_budget', 'en_attente_ro_signature'):
            self.statut_circuit = 'valide'
            opp = self.opportunite_id
            if opp:
                opp.statut = 'validee'
                if self.participation_id:
                    self.participation_id.sudo().statut = 'validee'

    def action_signer_dg(self):
        """[v3] Compatibilité — redirige directement vers valide."""
        self.ensure_one()
        allowed = ['en_attente_ro_signature', 'en_attente_dg_signature', 'validee_budget', 'valide']
        if self.statut_circuit in allowed:
            self.statut_circuit = 'valide'
            opp = self.opportunite_id
            if opp:
                opp.statut = 'validee'
                if self.participation_id:
                    self.participation_id.sudo().statut = 'validee'

    # ════════════════════════════════════════════════════════════════
    #  REJET EXPLICITE — depuis n'importe quelle étape active
    # ════════════════════════════════════════════════════════════════

    def action_rejeter_fiche(self):
        """Rejet explicite depuis n'importe quelle étape active."""
        self.ensure_one()
        etats_terminaux = ('valide', 'rejete_ro', 'rejete_budget')
        if self.statut_circuit in etats_terminaux:
            raise UserError(_("Cette fiche est déjà clôturée."))

        self.statut_circuit = 'rejete_ro'

        opp = self.opportunite_id
        if opp and opp.statut not in ('rejete', 'rejete_budget', 'non_selectionne'):
            opp.statut = 'rejete'
            opp.message_post(
                body=_('✗ Opportunité rejetée suite au rejet de la fiche DAO par %s') % self.env.user.name
            )

        if self.participation_id:
            self.participation_id.sudo().statut = 'rejete'

        self.message_post(body=_('✗ Fiche rejetée par %s') % self.env.user.name)

    # ════════════════════════════════════════════════════════════════
    #  HELPERS INTERNES
    # ════════════════════════════════════════════════════════════════

    def _sync_statut_opportunite(self):
        """Barriere fork/join : passe l'opportunite a 'a_valider' UNIQUEMENT
        quand TOUTES les participations (porteur + contributeurs) ont soumis
        leur fiche (statut a_valider, validee ou rejete).

        Tant qu'au moins une participation est encore en cours d'evaluation
        (affecte_evaluateur ou anterieur), l'opportunite reste dans son statut
        courant et le RO ne peut pas decider.
        """
        opp = self.opportunite_id
        if not opp:
            return
        # Invalider le cache ORM pour lire les statuts à jour après les writes
        opp.invalidate_recordset(['participation_ids'])
        toutes_parts = opp.sudo().participation_ids
        toutes_parts.invalidate_recordset(['statut'])
        if not toutes_parts:
            return
        toutes_soumises = all(
            p.statut in ('a_valider', 'validee', 'rejete', 'a_valider_budget', 'rejete_budget')
            for p in toutes_parts
        )
        if toutes_soumises and opp.statut not in ('a_valider', 'a_valider_budget', 'validee', 'rejete'):
            opp.sudo().write({'statut': 'a_valider'})

    @api.model
    def action_reparer_decision(self):
        """
        Repare les fiches dont statut_circuit et decision sont incoherents.
        A appeler une fois apres deploiement pour migrer les donnees existantes.

        Cas 1 : fiche en en_attente_ro sans decision renseignee
                → decision = 'go' (hypothese conservative : si soumise GO, sinon
                  l'evaluateur devra resoumettre)

        Cas 2 : fiche en rejete_ro sans decision renseignee
                → decision = 'nogo'

        Cas 3 : fiche en brouillon/en_attente_evaluateur avec decision deja renseignee
                (soumission incomplete) → passe en en_attente_ro dans les deux cas
                (GO et NOT GO) conformement au nouveau workflow.

        Cas 4 : participation bloquee a affecte_evaluateur alors que la fiche
                est en en_attente_ro → repasser la participation a a_valider.
        """
        FicheDAO = self.env['sgao.fiche.analyse.dao'].sudo()

        # Cas 1 : en_attente_ro (et etats avances GO) sans decision
        GO_STATES = (
            'en_attente_ro', 'validee_ro', 'a_valider_budget',
            'validee_budget', 'en_attente_ro_signature',
            'en_attente_dg_signature', 'valide',
        )
        fiches_go = FicheDAO.search([
            ('statut_circuit', 'in', list(GO_STATES)),
            ('decision', 'in', [False, '']),
        ])
        if fiches_go:
            fiches_go.write({'decision': 'go'})
            _logger.info('reparer_decision: %d fiche(s) → decision=go', len(fiches_go))

        # Cas 2 : rejete_ro / rejete_budget sans decision
        fiches_nogo = FicheDAO.search([
            ('statut_circuit', 'in', ['rejete_ro', 'rejete_budget']),
            ('decision', 'in', [False, '']),
        ])
        if fiches_nogo:
            fiches_nogo.write({'decision': 'nogo'})
            _logger.info('reparer_decision: %d fiche(s) → decision=nogo', len(fiches_nogo))

        # Cas 3 : brouillon/en_attente_evaluateur avec decision deja renseignee
        # GO et NOT GO passent tous les deux en en_attente_ro (nouveau workflow).
        fiches_brouillon = FicheDAO.search([
            ('statut_circuit', 'in', ['brouillon', 'en_attente_evaluateur']),
            ('decision', 'in', ['go', 'nogo']),
        ])
        for f in fiches_brouillon:
            try:
                f.statut_circuit = 'en_attente_ro'
                if f.participation_id:
                    f.participation_id.sudo().statut = 'a_valider'
                f._sync_statut_opportunite()
                _logger.info(
                    'reparer_decision: fiche %s (%s) brouillon → en_attente_ro',
                    f.id, f.decision
                )
            except Exception as e:
                _logger.warning('reparer_decision: fiche %s erreur : %s', f.id, e)

        # Cas 4 : participation bloquee a affecte_evaluateur alors que fiche soumise
        for f in FicheDAO.search([('statut_circuit', '=', 'en_attente_ro')]):
            if f.participation_id and f.participation_id.statut == 'affecte_evaluateur':
                f.participation_id.sudo().statut = 'a_valider'
                _logger.info(
                    'reparer_decision: participation %s remise a a_valider',
                    f.participation_id.id
                )

        total = len(fiches_go) + len(fiches_nogo) + len(fiches_brouillon)
        _logger.info('reparer_decision: total %d fiche(s) corrigee(s)', total)
        return total

    def _cloturer_si_tout_rejete(self):
        """Clôture l'opportunité si toutes les participations sont rejetées."""
        opp = self.opportunite_id
        if not opp:
            return
        toutes_parts = opp.participation_ids
        toutes_rejetees = all(p.statut == 'rejete' for p in toutes_parts)
        if toutes_rejetees:
            opp.statut = 'rejete'
            opp.message_post(body=_('✗ Toutes les fiches rejetées — Opportunité clôturée.'))

    # ════════════════════════════════════════════════════════════════
    #  COMPATIBILITÉ — anciennes méthodes conservées pour le frontend
    # ════════════════════════════════════════════════════════════════

    def action_signer_evaluateur(self):
        """Compatibilité frontend — délègue à action_soumettre_decision(go)."""
        self.ensure_one()
        return self.action_soumettre_decision(
            decision=self.decision or 'go',
            justification=self.justification or None,
        )

    def action_signer_dts(self):
        """Compatibilité — délègue à action_valider_budget."""
        self.ensure_one()
        if self.statut_circuit == 'a_valider_budget':
            return self.action_valider_budget()

    def action_signer_dg_avec_choix(self, decision_finale, commentaire=False):
        """[v3] Compatibilité frontend — DG signe et confirme en une seule action.

        Les étapes en_attente_ro_signature / en_attente_dg_signature ont été
        supprimées en v3. Cette méthode redirige vers le circuit v3 :
          GO   -> force statut_circuit = 'valide'
          NOGO -> force statut_circuit = 'rejete_ro'
        """
        self.ensure_one()
        etats_terminaux = ('valide', 'rejete_ro', 'rejete_budget')
        if decision_finale == 'go':
            if self.statut_circuit not in etats_terminaux:
                self.statut_circuit = 'valide'
                opp = self.opportunite_id
                if opp:
                    opp.statut = 'validee'
                if self.participation_id:
                    self.participation_id.sudo().statut = 'validee'
                self.message_post(
                    body=_('\u2705 Valid\u00e9 (compatibilit\u00e9 v3) par %s.') % self.env.user.name
                )
        elif decision_finale == 'nogo':
            if self.statut_circuit not in etats_terminaux:
                self.statut_circuit = 'rejete_ro'
                opp = self.opportunite_id
                if opp:
                    opp.statut = 'rejete'
                    opp.message_post(body=_('\u2717 REJET\u00c9E \u2014 NOT GO d\u00e9finitif'))
                if self.participation_id:
                    self.participation_id.sudo().statut = 'rejete'
                self.message_post(
                    body=_('\u2717 Rejet\u00e9 (compatibilit\u00e9 v3) par %s') % self.env.user.name
                )
        else:
            raise UserError(_('D\u00e9cision invalide. Valeurs accept\u00e9es : \'go\' ou \'nogo\'.'))

class IrActionsReportSgao(models.Model):
    """
    [FIX PDF BLANC] Surcharge ir.actions.report pour la Fiche Analyse DAO.

    En Odoo 19, _get_report_values doit être défini sur ir.actions.report,
    pas sur le modèle document. Sans ce fix, Odoo charge les docs avec
    active_test=True → les fiches dont l'opportunité est archivée (active=False)
    ne sont pas trouvées → docs vide → PDF entièrement blanc.
    """
    _inherit = 'ir.actions.report'

    def _get_report_values(self, docids, data=None):
        if self.report_name == 'sgao_fiche_dao.report_fiche_analyse_dao':
            docs = self.env['sgao.fiche.analyse.dao'].with_context(
                active_test=False
            ).sudo().browse(docids)
            _logger.info(
                '[SGAO PDF] _get_report_values CALLED: %d fiche(s) pour ids=%s | report_name=%s',
                len(docs), docids, self.report_name
            )
            # Debug: log field values of first doc
            if docs:
                d = docs[0]
                _logger.info(
                    '[SGAO PDF] fiche[0]: id=%s ref=%s opp_objet=%s opp_client=%s statut=%s',
                    d.id, d.reference, d.opp_objet, d.opp_client, d.statut_circuit
                )
            return {
                'doc_ids':   docids,
                'doc_model': 'sgao.fiche.analyse.dao',
                'docs':      docs,
                'data':      data or {},
            }
        return super()._get_report_values(docids, data=data)