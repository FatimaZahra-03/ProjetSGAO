from odoo import models, fields, api, _
from odoo.exceptions import UserError


class SgaoDossierDao(models.Model):
    """
    Dossier d'Appel d'Offres (DAO) — pièces constitutives.

    [GED] Les documents sont désormais stockés dans la GED Odoo (ir.attachment)
    au lieu de champs Binary. Chaque type de pièce est représenté par un
    Many2many filtré par tag. Cela permet :
      - La prévisualisation native dans l'interface Odoo
      - Le versioning et l'historique des fichiers
      - Les droits d'accès gérés par la GED
      - L'indexation full-text si le module 'documents' est installé
      - La déduplication et le stockage sur filestore (pas dans PostgreSQL)
    """
    _name        = 'sgao.dossier.dao'
    _description = "Dossier d'Appel d'Offres"
    _inherit     = ['mail.thread']
    _rec_name    = 'name'

    name = fields.Char(
        string='Référence DAO', compute='_compute_name', store=True
    )
    opportunite_id = fields.Many2one(
        'sgao.opportunite', string='Opportunité',
        required=True, ondelete='cascade', index=True
    )

    # ── Pièces DAO via GED (ir.attachment) ───────────────────────────
    # Chaque pièce est un Many2many vers ir.attachment filtré par res_model/res_id
    # Le champ 'type_piece' dans le nom de l'attachment permet de distinguer les pièces

    attachment_ids = fields.Many2many(
        'ir.attachment',
        'sgao_dao_attachment_rel',
        'dao_id', 'attachment_id',
        string='Toutes les pièces DAO',
    )

    # ── Computed : accès rapide par type de pièce ────────────────────
    cps_ids = fields.Many2many(
        'ir.attachment',
        compute='_compute_pieces', string='CPS', store=False,
    )
    rc_ids = fields.Many2many(
        'ir.attachment',
        compute='_compute_pieces', string='RC', store=False,
    )
    acte_ids = fields.Many2many(
        'ir.attachment',
        compute='_compute_pieces', string="Actes d'engagement", store=False,
    )
    bpu_ids = fields.Many2many(
        'ir.attachment',
        compute='_compute_pieces', string='BPU', store=False,
    )
    cca_ids = fields.Many2many(
        'ir.attachment',
        compute='_compute_pieces', string='CCA', store=False,
    )
    plans_ids = fields.Many2many(
        'ir.attachment',
        compute='_compute_pieces', string='Plans', store=False,
    )

    # ── Flags de présence ────────────────────────────────────────────
    has_cps  = fields.Boolean(compute='_compute_has_docs', store=True)
    has_rc   = fields.Boolean(compute='_compute_has_docs', store=True)
    nb_docs  = fields.Integer(compute='_compute_has_docs', store=True)

    date_upload = fields.Datetime(
        string='Date dernier upload', default=fields.Datetime.now
    )

    # Préfixes de noms utilisés pour identifier le type de pièce
    TYPE_PREFIXES = {
        'cps':   ['cps', 'cahier des prescriptions', 'cdc'],
        'rc':    ['rc', 'reglement', 'règlement', 'consultation'],
        'acte':  ['acte', 'engagement'],
        'bpu':   ['bpu', 'bordereau', 'prix'],
        'cca':   ['cca', 'clauses administratives'],
        'plans': ['plan', 'dessin', 'drawing'],
    }

    @api.depends('opportunite_id', 'opportunite_id.reference')
    def _compute_name(self):
        for rec in self:
            ref = rec.opportunite_id.reference if rec.opportunite_id else '?'
            rec.name = f'DAO-{ref}'

    def _guess_type(self, attachment):
        """Devine le type de pièce depuis le nom du fichier."""
        name_lower = (attachment.name or '').lower()
        desc_lower = (attachment.description or '').lower()
        text = name_lower + ' ' + desc_lower
        for type_key, prefixes in self.TYPE_PREFIXES.items():
            if any(p in text for p in prefixes):
                return type_key
        return 'autre'

    @api.depends('attachment_ids')
    def _compute_pieces(self):
        for rec in self:
            cps = rc = acte = bpu = cca = plans = rec.env['ir.attachment']
            for att in rec.attachment_ids:
                t = rec._guess_type(att)
                if t == 'cps':   cps   |= att
                elif t == 'rc':  rc    |= att
                elif t == 'acte': acte |= att
                elif t == 'bpu': bpu   |= att
                elif t == 'cca': cca   |= att
                elif t == 'plans': plans |= att
            rec.cps_ids   = cps
            rec.rc_ids    = rc
            rec.acte_ids  = acte
            rec.bpu_ids   = bpu
            rec.cca_ids   = cca
            rec.plans_ids = plans

    @api.depends('attachment_ids', 'attachment_ids.name')
    def _compute_has_docs(self):
        for rec in self:
            has_cps = has_rc = False
            for att in rec.attachment_ids:
                t = rec._guess_type(att)
                if t == 'cps': has_cps = True
                if t == 'rc':  has_rc  = True
            rec.has_cps = has_cps
            rec.has_rc  = has_rc
            rec.nb_docs = len(rec.attachment_ids)

    # ── Helper : créer un attachment lié à ce dossier ────────────────

    def _ajouter_piece(self, nom_fichier, contenu_b64, type_mime='application/pdf'):
        """
        Crée un ir.attachment et l'ajoute au dossier DAO.
        Utilisé par l'import veille et le contrôleur de veille.
        """
        self.ensure_one()
        att = self.env['ir.attachment'].create({
            'name':      nom_fichier,
            'type':      'binary',
            'datas':     contenu_b64,
            'mimetype':  type_mime,
            'res_model': 'sgao.dossier.dao',
            'res_id':    self.id,
        })
        self.attachment_ids = [(4, att.id)]
        self.date_upload = fields.Datetime.now()
        return att

    def action_importer_depuis_veille(self):
        """
        Transfert automatique des documents RC/CPS depuis la veille IA source.
        [GED] Copie les ir.attachment de la veille vers ce dossier DAO.
        """
        self.ensure_one()
        veille = self.opportunite_id.veille_source_id
        if not veille:
            raise UserError(_("Aucune veille source associée à cette opportunité."))

        imported = 0
        for att in veille.attachment_ids:
            t = veille._guess_type(att)
            if t == 'rc' and self.has_rc:
                continue
            if t == 'cps' and self.has_cps:
                continue
            att_copy = att.copy({
                'res_model': 'sgao.dossier.dao',
                'res_id':    self.id,
            })
            self.attachment_ids = [(4, att_copy.id)]
            imported += 1

        self.date_upload = fields.Datetime.now()
        self.message_post(body=_('%d document(s) RC/CPS importés depuis la veille IA.' % imported))

    def action_ouvrir_ged(self):
        """Ouvre la vue GED Odoo filtrée sur les pièces de ce dossier."""
        self.ensure_one()
        return {
            'type':    'ir.actions.act_window',
            'name':    f'Pièces DAO — {self.name}',
            'res_model': 'ir.attachment',
            'view_mode': 'list,form',
            'domain':  [('id', 'in', self.attachment_ids.ids)],
            'context': {
                'default_res_model': 'sgao.dossier.dao',
                'default_res_id':    self.id,
            },
        }