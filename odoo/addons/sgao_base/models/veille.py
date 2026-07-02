from odoo import models, fields, api, _
from odoo.exceptions import UserError
import json
import logging

_logger = logging.getLogger('sgao.veille')


class SgaoVeille(models.Model):
    """
    Entrée de veille IA — opportunité détectée automatiquement depuis :
      • Portail National des Marchés Publics (marchespublics.gov.ma)
      • Maroc Business (à venir)

    Le moteur de veille appelle un pipeline externe (Selenium + Groq) qui scrape
    les plateformes, classe les documents, calcule un score de pertinence IA et
    stocke les fichiers RC/CPS dans la GED (ir.attachment).

    [GED] Les documents RC/CPS sont stockés dans ir.attachment (filestore Odoo)
    et non en champs Binary dans PostgreSQL.
    """
    _name        = 'sgao.veille'
    _description = 'Veille IA — Opportunité Détectée'
    _order       = 'score_pertinence desc, date_detection desc'
    _rec_name    = 'name'
    _active_name = 'active'

    # Archivage : active=False masque la veille dans la liste
    active = fields.Boolean(string='Actif', default=True)

    name = fields.Char(string='Titre / Référence AO', required=True)

    # Sources supportées — bailleurs internationaux supprimés
    source = fields.Selection([
        ('portail_ao',     'Portail national AO'),
        ('maroc_business', 'Maroc Business'),
        ('autre',          'Autre'),
    ], string='Source', required=True)

    type_ao = fields.Selection([
        ('ao_ouvert',               "Appel d'Offres Ouvert"),
        ('ao_restreint',            "Appel d'Offres Restreint"),
        ('consultation_directe',    'Consultation Directe'),
        ('consultation_restreinte', 'Consultation Restreinte'),
        ('ami',                     'AMI'),
        ('demande_proposition',     'DP — Demande de Propositions'),
        ('demande_qualification',   'DQ — Demande de Qualification'),
        ('autre_type',              'Autre'),
    ], string="Type d'AO", default='ao_ouvert')

    domaine = fields.Selection([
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
        ('etat',           "Budget de l'État"),
        ('fonds_propres',  "Fonds propres"),
        ('bailleur',       'Bailleur de fonds international'),
        ('ppp',            'Partenariat Public-Privé'),
        ('fonds_regionaux', 'Fonds régionaux'),
    ], string='Financement')

    client          = fields.Char(string="Client / Maître d'ouvrage")
    pays            = fields.Char(string='Pays', default='Maroc')
    lien_source     = fields.Char(string='URL source')
    nom_bailleur    = fields.Char(string='Nom du bailleur')
    num_ao          = fields.Char(string="Numéro de l'AO")
    objet_ao        = fields.Char(string="Objet de l'AO")
    procedure       = fields.Selection([
        ('nationale',      'Nationale'),
        ('internationale', 'Internationale'),
        ('bailleur_spe',   'Procédure bailleur spécifique'),
    ], string='Procédure')

    score_pertinence    = fields.Integer(string='Score IA (%)', default=75)
    budget_estime       = fields.Char(string='Budget estimé (texte IA)')
    budget_estime_float = fields.Float(string='Budget estimé (MAD)')
    caution_provisoire  = fields.Float(string='Caution provisoire (MAD)')
    delai_restant       = fields.Char(string='Délai restant')
    date_remise         = fields.Date(string='Date limite de remise')
    date_publication    = fields.Date(string='Date de publication')
    is_bailleur         = fields.Boolean(string='Bailleur de fonds', default=False)

    # ── Documents RC/CPS — stockés dans la GED (ir.attachment) ──────────────
    attachment_ids = fields.Many2many(
        'ir.attachment',
        'sgao_veille_attachment_rel',
        'veille_id', 'attachment_id',
        string='Documents RC/CPS (GED)',
        help='Fichiers RC et CPS récupérés automatiquement par le moteur de veille IA',
    )

    rc_ids = fields.Many2many(
        'ir.attachment',
        compute='_compute_pieces',
        string='RC — Règlement de la Consultation',
        store=False,
    )
    cps_ids = fields.Many2many(
        'ir.attachment',
        compute='_compute_pieces',
        string='CPS — Cahier des Prescriptions Spéciales',
        store=False,
    )

    doc_rc_name  = fields.Char(
        string='Nom fichier RC',
        compute='_compute_doc_names',
        store=False,
    )
    doc_cps_name = fields.Char(
        string='Nom fichier CPS',
        compute='_compute_doc_names',
        store=False,
    )

    has_rc  = fields.Boolean(compute='_compute_has_docs', store=True)
    has_cps = fields.Boolean(compute='_compute_has_docs', store=True)

    # Données extraites par le pipeline IA (JSON)
    ai_extracted_data = fields.Text(
        string='Données extraites par IA (JSON)',
        help='Champs pré-remplis extraits des documents RC/CPS par le pipeline Groq'
    )

    statut = fields.Selection([
        ('nouveau',   'Nouveau'),
        ('analyse',   'Analysé'),
        ('importe',   'Importé'),
        ('ignore',    'Ignoré'),
        ('supprime',  'Supprimé'),
    ], string='Statut', default='nouveau')


    opportunite_id  = fields.Many2one('sgao.opportunite', string='Opportunité créée', readonly=True)
    date_detection  = fields.Datetime(string='Date de détection', default=fields.Datetime.now)
    description     = fields.Text(string='Description / Contexte')

    # ════════════════════════════════════════════════════════════════
    #  COMPUTES
    # ════════════════════════════════════════════════════════════════

    _TYPE_PREFIXES = {
        'rc':  ['rc', 'reglement', 'règlement', 'consultation'],
        'cps': ['cps', 'prescriptions', 'special', 'cahier'],
    }

    def _guess_type(self, attachment):
        """Devine si un attachment est RC ou CPS depuis son nom de fichier."""
        text = (attachment.name or '').lower() + ' ' + (attachment.description or '').lower()
        for type_key, prefixes in self._TYPE_PREFIXES.items():
            if any(p in text for p in prefixes):
                return type_key
        return 'autre'

    @api.depends('attachment_ids')
    def _compute_pieces(self):
        for rec in self:
            rc = cps = rec.env['ir.attachment']
            for att in rec.attachment_ids:
                t = rec._guess_type(att)
                if t == 'rc':
                    rc |= att
                elif t == 'cps':
                    cps |= att
            rec.rc_ids  = rc
            rec.cps_ids = cps

    @api.depends('attachment_ids')
    def _compute_doc_names(self):
        for rec in self:
            rc_att  = rec.rc_ids[:1]
            cps_att = rec.cps_ids[:1]
            rec.doc_rc_name  = rc_att.name  if rc_att  else False
            rec.doc_cps_name = cps_att.name if cps_att else False

    @api.depends('attachment_ids', 'attachment_ids.name')
    def _compute_has_docs(self):
        for rec in self:
            has_rc = has_cps = False
            for att in rec.attachment_ids:
                t = rec._guess_type(att)
                if t == 'rc':  has_rc  = True
                if t == 'cps': has_cps = True
            rec.has_rc  = has_rc
            rec.has_cps = has_cps

    # ════════════════════════════════════════════════════════════════
    #  HELPER : stocker un document dans la GED
    # ════════════════════════════════════════════════════════════════

    def _ajouter_piece_ged(self, nom_fichier, contenu_b64, type_mime='application/pdf'):
        """
        Crée un ir.attachment lié à cette entrée de veille et l'ajoute à attachment_ids.
        Utilisé par veille_service lors du scraping/lecture automatique.
        """
        self.ensure_one()
        att = self.env['ir.attachment'].create({
            'name':      nom_fichier,
            'type':      'binary',
            'datas':     contenu_b64,
            'mimetype':  type_mime,
            'res_model': 'sgao.veille',
            'res_id':    self.id,
        })
        self.attachment_ids = [(4, att.id)]
        _logger.info(
            'SGAO Veille GED: pièce "%s" ajoutée à la veille id=%s', nom_fichier, self.id
        )
        return att

    # ════════════════════════════════════════════════════════════════
    #  IMPORT → OPPORTUNITÉ
    # ════════════════════════════════════════════════════════════════

    def action_importer(self):
        """
        Crée une Opportunité à partir de cette entrée de veille.
        Transfère automatiquement les documents RC/CPS vers le dossier DAO.
        """
        self.ensure_one()

        ai_data = {}
        if self.ai_extracted_data:
            try:
                ai_data = json.loads(self.ai_extracted_data)
            except Exception:
                ai_data = {}

        source_map = {
            'portail_ao':     'portail_ao',
            'maroc_business': 'maroc_business',
            'autre':          'autre',
        }

        vals = {
            'objet':              ai_data.get('objet') or self.name,
            'source':             source_map.get(self.source, 'autre'),
            'type_ao':            ai_data.get('type_ao') or self.type_ao or 'ao_ouvert',
            'client':             ai_data.get('client') or self.client or '—',
            'domaine':            ai_data.get('domaine') or self.domaine or False,
            'financement':        ai_data.get('financement') or self.financement or False,
            'nom_bailleur':       ai_data.get('nom_bailleur') or self.nom_bailleur or False,
            'pays':               ai_data.get('pays') or self.pays or 'Maroc',
            'lien_source':        ai_data.get('lien_source') or self.lien_source or False,
            'budget_estime':      ai_data.get('budget_estime') or self.budget_estime_float or 0.0,
            'caution_provisoire': ai_data.get('caution_provisoire') or self.caution_provisoire or 0.0,
            'date_remise':        ai_data.get('date_remise') or self.date_remise or fields.Date.today(),
            'date_publication':   ai_data.get('date_publication') or self.date_publication or fields.Date.today(),
            'procedure':          ai_data.get('procedure') or self.procedure or False,
            'commentaire': (
                f"Importé depuis la Veille IA — Score : {self.score_pertinence}%\n"
                + (f"N° AO : {ai_data.get('num_ao') or self.num_ao}\n"
                   if (ai_data.get('num_ao') or self.num_ao) else '')
                + (f"\n{self.description}" if self.description else '')
            ),
        }

        opp = self.env['sgao.opportunite'].create(vals)
        opp.veille_source_id = self.id
        self.opportunite_id  = opp

        # [GED] Transférer les documents RC/CPS vers le dossier DAO
        if self.attachment_ids:
            dao = self.env['sgao.dossier.dao'].create({'opportunite_id': opp.id})
            att_ids = []
            for att in self.attachment_ids:
                att_copy = att.copy({
                    'res_model': 'sgao.dossier.dao',
                    'res_id':    dao.id,
                })
                att_ids.append(att_copy.id)
            if att_ids:
                dao.write({'attachment_ids': [(4, aid) for aid in att_ids]})
            _logger.info(
                'SGAO Veille GED: %d document(s) transférés → DAO opportunité %s',
                len(att_ids), opp.reference,
            )

        self.statut = 'importe'
        self.sudo().write({'active': False})  # Archiver : disparaît de la liste Veille IA
        _logger.info('SGAO Veille: opportunité %s créée depuis veille %s', opp.reference, self.id)

        return {
            'type':      'ir.actions.act_window',
            'name':      'Nouvelle Opportunité',
            'res_model': 'sgao.opportunite',
            'view_mode': 'form',
            'res_id':    opp.id,
            'target':    'current',
        }

    def action_ignorer(self):
        """Marquer l'entrée de veille comme ignorée."""
        self.statut = 'ignore'

    def action_ouvrir_ged(self):
        """Ouvre la vue GED Odoo filtrée sur les documents de cette veille."""
        self.ensure_one()
        return {
            'type':      'ir.actions.act_window',
            'name':      f'Documents Veille — {self.name}',
            'res_model': 'ir.attachment',
            'view_mode': 'list,form',
            'domain':    [('id', 'in', self.attachment_ids.ids)],
            'context': {
                'default_res_model': 'sgao.veille',
                'default_res_id':    self.id,
            },
        }