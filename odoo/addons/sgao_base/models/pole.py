from odoo import models, fields, api, _
import logging

_logger = logging.getLogger(__name__)

_MENU_PARENT_XMLID    = 'sgao_frontend.menu_sgao_responsable'
_MENU_CD_PARENT_XMLID = 'sgao_frontend.menu_sgao_coordinateur'
_GROUP_RO_XMLID       = 'sgao_base.group_responsable_opp'
_GROUP_CD_XMLID       = 'sgao_base.group_coordinateur_etude'
_OWL_TAG              = 'sgao_responsable_view'
_OWL_TAG_CD           = 'sgao_coordinateur_view'


class SgaoPole(models.Model):
    """
    Pôle CID — unité organisationnelle de premier niveau.

    À la création d'un pôle, le système crée automatiquement :
      1. Un groupe Odoo dédié  (res.groups)
      2. Une action client OWL (ir.actions.client) avec sgao_pole_id en contexte
      3. Un menuitem dédié     (ir.ui.menu) sous "Responsable Opportunité"

    Les ids générés sont stockés dans ir.config_parameter pour éviter
    toute migration de colonnes sur sgao.pole.
    """
    _name        = 'sgao.pole'
    _description = 'Pôle CID'
    _order       = 'sequence, name'
    _rec_name    = 'name'
    _inherit     = ['mail.thread']

    name           = fields.Char(string='Nom du pôle', required=True, tracking=True)
    code           = fields.Char(string='Code', size=4)
    sequence       = fields.Integer(string='Séquence', default=10)

    # ── Filiale de rattachement ───────────────────────────────────────
    company_id     = fields.Many2one(
        'res.company', string='Filiale',
        required=True,
        default=lambda self: self.env.company,
        domain="[('is_filiale_cid', '=', True)]",
        tracking=True,
        help="Filiale CID à laquelle appartient ce pôle (CID Ingénierie, Développement, Conseil…).",
    )

    responsable_id = fields.Many2one(
        'res.users', string='Directeur de pôle',
        domain="[('share', '=', False)]",
        tracking=True,
    )
    active         = fields.Boolean(default=True, tracking=True)
    division_ids   = fields.One2many('sgao.division', 'pole_id', string='Divisions')
    nb_divisions   = fields.Integer(
        string='Nombre de divisions', compute='_compute_nb_divisions', store=True
    )
    nb_opportunites = fields.Integer(
        string='Opportunités en cours', compute='_compute_nb_opportunites'
    )

    # ── Clés ir.config_parameter pour stocker les ids générés ────────────────
    def _param_key(self, kind):
        """Retourne la clé config_parameter pour kind in (group, action, menu)."""
        return f'sgao.pole.{self.id}.{kind}_id'

    def _get_generated_id(self, kind):
        val = self.env['ir.config_parameter'].sudo().get_param(self._param_key(kind))
        return int(val) if val else False

    def _set_generated_id(self, kind, obj_id):
        self.env['ir.config_parameter'].sudo().set_param(self._param_key(kind), str(obj_id))

    def _get_groupe_dedie(self):
        gid = self._get_generated_id('group')
        return self.env['res.groups'].sudo().browse(gid) if gid else self.env['res.groups']

    def _get_action_owl(self):
        aid = self._get_generated_id('action')
        return self.env['ir.actions.client'].sudo().browse(aid) if aid else self.env['ir.actions.client']

    def _get_menu(self):
        mid = self._get_generated_id('menu')
        return self.env['ir.ui.menu'].sudo().browse(mid) if mid else self.env['ir.ui.menu']

    # ── Computes ──────────────────────────────────────────────────────────────

    @api.depends('division_ids')
    def _compute_nb_divisions(self):
        for pole in self:
            pole.nb_divisions = len(pole.division_ids)

    def _compute_nb_opportunites(self):
        for pole in self:
            pole.nb_opportunites = self.env['sgao.opportunite'].search_count([
                ('pole_id', '=', pole.id),
                ('statut', 'not in', ['validee', 'rejete', 'rejete_budget', 'soumise']),
            ])

    # ── Helpers groupes ───────────────────────────────────────────────────────

    def _get_group_ro_generique(self):
        return self.env.ref(_GROUP_RO_XMLID, raise_if_not_found=False)

    def _get_group_cd_generique(self):
        return self.env.ref(_GROUP_CD_XMLID, raise_if_not_found=False)

    def _ajouter_groupe(self, user, group):
        if user and group and group not in user.sudo().group_ids:
            user.sudo().write({'group_ids': [(4, group.id)]})
            _logger.info("SGAO Pôle '%s' — '%s' → groupe '%s' ajouté",
                         self.name, user.name, group.name)

    def _retirer_groupe(self, user, group, model='sgao.pole', field='responsable_id'):
        if not user or not group:
            return
        autres = self.env[model].sudo().search([
            (field, '=', user.id),
            ('id', 'not in', self.ids),
            ('active', '=', True),
        ])
        if not autres:
            user.sudo().write({'group_ids': [(3, group.id)]})
            _logger.info("SGAO — '%s' → groupe '%s' retiré", user.name, group.name)

    # ── Création des objets dédiés ────────────────────────────────────────────

    def _creer_groupe_dedie(self):
        privilege = self.env.ref('sgao_base.sgao_privilege', raise_if_not_found=False)
        group_ro  = self._get_group_ro_generique()
        vals = {'name': f'SGAO — Responsable Pôle : {self.name}'}
        if privilege:
            vals['privilege_id'] = privilege.id
        if group_ro:
            vals['implied_ids'] = [(4, group_ro.id)]
        group = self.env['res.groups'].sudo().create(vals)
        self._set_generated_id('group', group.id)
        _logger.info("SGAO — Groupe dédié créé : '%s' (id=%d)", group.name, group.id)
        return group

    def _creer_action_owl(self):
        action = self.env['ir.actions.client'].sudo().create({
            'name':    f'Responsable Offre — {self.name}',
            'tag':     _OWL_TAG,
            'target':  'main',
            'context': str({
                'sgao_pole_id':   self.id,
                'sgao_pole_name': self.name,
                'sgao_pole_code': self.code or '',
            }),
        })
        self._set_generated_id('action', action.id)
        _logger.info("SGAO — Action OWL créée : '%s' (id=%d)", action.name, action.id)
        return action

    def _creer_menu(self, action):
        parent = self.env.ref(_MENU_PARENT_XMLID, raise_if_not_found=False)
        if not parent:
            _logger.warning("SGAO — Menu parent '%s' introuvable.", _MENU_PARENT_XMLID)
        # Groupe spécifique au pôle → visible uniquement par le RO de ce pôle
        group_specifique = self._get_groupe_dedie()
        if not group_specifique.exists():
            group_specifique = self._creer_groupe_dedie()
        menu = self.env['ir.ui.menu'].sudo().create({
            'name':      f'🏛 {self.name}',
            'parent_id': parent.id if parent else False,
            'action':    f'ir.actions.client,{action.id}',
            'group_ids': [(6, 0, [group_specifique.id])] if group_specifique else [],
            'sequence':  self.sequence or 10,
            'active':    True,
        })
        self._set_generated_id('menu', menu.id)
        _logger.info("SGAO — Menu créé : '%s' (id=%d) sous '%s'",
                     menu.name, menu.id,
                     parent.complete_name if parent else 'racine')
        return menu

    def _provisionner_interfaces(self):
        """Crée groupe + action + menu si manquants (idempotent)."""
        self.ensure_one()

        group  = self._get_groupe_dedie()
        if not group.exists():
            group = self._creer_groupe_dedie()

        action = self._get_action_owl()
        if not action.exists():
            action = self._creer_action_owl()

        menu = self._get_menu()
        if not menu.exists():
            menu = self._creer_menu(action)

        # Donner les droits au responsable
        if self.responsable_id:
            self._ajouter_groupe(self.responsable_id, group)
            self._ajouter_groupe(self.responsable_id, self._get_group_ro_generique())

    def _deprovisionner_interfaces(self):
        """Archive le menu et retire les droits du responsable."""
        self.ensure_one()
        menu = self._get_menu()
        if menu.exists():
            menu.write({'active': False})
        if self.responsable_id:
            group = self._get_groupe_dedie()
            if group.exists():
                self._retirer_groupe(self.responsable_id, group)
            self._retirer_groupe(self.responsable_id, self._get_group_ro_generique())

    # ── ORM hooks ─────────────────────────────────────────────────────────────

    @api.model_create_multi
    def create(self, vals_list):
        poles = super().create(vals_list)
        for pole in poles:
            pole._provisionner_interfaces()
        return poles

    def write(self, vals):
        anciens_responsables = {p.id: p.responsable_id for p in self}
        res = super().write(vals)

        for pole in self:
            # Nom/code changé → mettre à jour les libellés
            if 'name' in vals or 'code' in vals:
                group = pole._get_groupe_dedie()
                if group.exists():
                    group.write({'name': f'SGAO — Responsable Pôle : {pole.name}'})
                action = pole._get_action_owl()
                if action.exists():
                    action.write({
                        'name':    f'Responsable Offre — {pole.name}',
                        'context': str({
                            'sgao_pole_id':   pole.id,
                            'sgao_pole_name': pole.name,
                            'sgao_pole_code': pole.code or '',
                        }),
                    })
                menu = pole._get_menu()
                if menu.exists():
                    menu.write({'name': f'🏛 {pole.name}'})

            # Responsable changé
            if 'responsable_id' in vals:
                ancien  = anciens_responsables.get(pole.id)
                nouveau = pole.responsable_id
                group   = pole._get_groupe_dedie()
                if ancien and ancien != nouveau:
                    if group.exists():
                        pole._retirer_groupe(ancien, group)
                    pole._retirer_groupe(ancien, pole._get_group_ro_generique())
                if nouveau:
                    if group.exists():
                        pole._ajouter_groupe(nouveau, group)
                    pole._ajouter_groupe(nouveau, pole._get_group_ro_generique())

            # Archivé / réactivé
            if 'active' in vals:
                if not pole.active:
                    pole._deprovisionner_interfaces()
                else:
                    menu = pole._get_menu()
                    if menu.exists():
                        menu.write({'active': True})
                    pole._provisionner_interfaces()

        return res

    def unlink(self):
        for pole in self:
            pole._deprovisionner_interfaces()
        return super().unlink()

    def action_synchroniser_interfaces(self):
        """Bouton admin : recrée/corrige tout pour ce pôle."""
        self.ensure_one()

        # Recréer ce qui manque
        self._provisionner_interfaces()

        # Forcer le group_ids du menu sur le groupe spécifique du pôle
        group_specifique = self._get_groupe_dedie()
        menu = self._get_menu()
        if menu.exists() and group_specifique.exists():
            menu.write({'group_ids': [(6, 0, [group_specifique.id])], 'active': True})

        # Chefs de division
        group_cd = self._get_group_cd_generique()
        for div in self.division_ids:
            if div.chef_division_id and group_cd:
                self._ajouter_groupe(div.chef_division_id, group_cd)

        return {
            'type': 'ir.actions.client',
            'tag':  'display_notification',
            'params': {
                'title':   _('Synchronisation effectuée'),
                'message': _(
                    "Interfaces SGAO mises à jour pour le pôle « %s » "
                    "(%d division(s))."
                ) % (self.name, len(self.division_ids)),
                'type':    'success',
                'sticky':  False,
            },
        }


class SgaoDivision(models.Model):
    """
    Division CID — unité de second niveau.

    A la creation d'une division (ou changement de chef), le systeme cree
    automatiquement une action OWL et un menu dedie sous "Coordinateur Etude".
    Le chef_division_id recoit le groupe group_coordinateur_etude.
    Les ids sont stockes dans ir.config_parameter (pas de migration BD).
    """
    _name        = 'sgao.division'
    _description = 'Division CID'
    _order       = 'pole_id, sequence, name'
    _rec_name    = 'name'
    _inherit     = ['mail.thread']

    name             = fields.Char(string='Nom de la division', required=True)
    code             = fields.Char(string='Code', size=4)
    sequence         = fields.Integer(string='Sequence', default=10)
    pole_id          = fields.Many2one(
        'sgao.pole', string='Pole', required=True, ondelete='cascade'
    )
    chef_division_id = fields.Many2one(
        'res.users', string='Chef de division',
        domain="[('share', '=', False)]",
        tracking=True,
    )
    active = fields.Boolean(default=True)

    collaborateur_ids = fields.One2many(
        'res.users', 'division_id', string='Collaborateurs'
    )
    nb_collaborateurs = fields.Integer(
        string='Nombre de collaborateurs',
        compute='_compute_nb_collaborateurs',
        store=True
    )

    # ── Helpers config_parameter ─────────────────────────────────────────────

    def _param_key_cd(self, kind):
        return f'sgao.division.{self.id}.{kind}_id'

    def _get_generated_id_cd(self, kind):
        val = self.env['ir.config_parameter'].sudo().get_param(self._param_key_cd(kind))
        return int(val) if val else False

    def _set_generated_id_cd(self, kind, obj_id):
        self.env['ir.config_parameter'].sudo().set_param(self._param_key_cd(kind), str(obj_id))

    def _get_action_cd(self):
        aid = self._get_generated_id_cd('action')
        return self.env['ir.actions.client'].sudo().browse(aid) if aid else self.env['ir.actions.client']

    def _get_menu_cd(self):
        mid = self._get_generated_id_cd('menu')
        return self.env['ir.ui.menu'].sudo().browse(mid) if mid else self.env['ir.ui.menu']

    # ── Helpers groupes ───────────────────────────────────────────────────────

    def _get_group_cd(self):
        return self.env.ref(_GROUP_CD_XMLID, raise_if_not_found=False)

    def _ajouter_groupe(self, user, group):
        if user and group and group not in user.sudo().group_ids:
            user.sudo().write({'group_ids': [(4, group.id)]})

    def _retirer_groupe_cd(self, user):
        group = self._get_group_cd()
        if not user or not group:
            return
        autres = self.env['sgao.division'].sudo().search([
            ('chef_division_id', '=', user.id),
            ('id', 'not in', self.ids),
            ('active', '=', True),
        ])
        if not autres:
            user.sudo().write({'group_ids': [(3, group.id)]})

    # ── Creation des objets dedies ────────────────────────────────────────────

    def _creer_action_cd(self):
        action = self.env['ir.actions.client'].sudo().create({
            'name':    f'Coordinateur Etude — {self.name}',
            'tag':     _OWL_TAG_CD,
            'target':  'main',
            'context': str({
                'sgao_division_id':   self.id,
                'sgao_division_name': self.name,
                'sgao_pole_name':     self.pole_id.name if self.pole_id else '',
            }),
        })
        self._set_generated_id_cd('action', action.id)
        _logger.info("SGAO — Action CD creee : '%s' (id=%d)", action.name, action.id)
        return action

    def _get_or_create_group_cd_specifique(self):
        group_name = f'SGAO — Chef Division : {self.name}'
        group = self.env['res.groups'].sudo().search([('name', '=', group_name)], limit=1)
        if not group:
            group = self.env['res.groups'].sudo().create({'name': group_name})
            _logger.info("SGAO — Groupe CD dedie cree : '%s' (id=%d)", group_name, group.id)
        return group

    def _creer_menu_cd(self, action):
        parent = self.env.ref(_MENU_CD_PARENT_XMLID, raise_if_not_found=False)
        if not parent:
            _logger.warning("SGAO — Menu parent CD '%s' introuvable.", _MENU_CD_PARENT_XMLID)
        group_specifique = self._get_or_create_group_cd_specifique()
        menu = self.env['ir.ui.menu'].sudo().create({
            'name':      f'📂 {self.name}',
            'parent_id': parent.id if parent else False,
            'action':    f'ir.actions.client,{action.id}',
            'group_ids': [(6, 0, [group_specifique.id])] if group_specifique else [],
            'sequence':  self.sequence or 10,
            'active':    True,
        })
        self._set_generated_id_cd('menu', menu.id)
        _logger.info("SGAO — Menu CD cree : '%s' (id=%d)", menu.name, menu.id)
        return menu

    def _provisionner_interfaces_cd(self):
        """Cree action + menu pour cette division si manquants (idempotent)."""
        self.ensure_one()

        action = self._get_action_cd()
        if not action.exists():
            action = self._creer_action_cd()

        menu = self._get_menu_cd()
        if not menu.exists():
            menu = self._creer_menu_cd(action)

        # Donner le groupe générique ET le groupe spécifique au chef de division
        if self.chef_division_id:
            self._ajouter_groupe(self.chef_division_id, self._get_group_cd())
            group_spec = self._get_or_create_group_cd_specifique()
            self._ajouter_groupe(self.chef_division_id, group_spec)

    def _deprovisionner_interfaces_cd(self):
        """Archive le menu et retire les droits du chef."""
        self.ensure_one()
        menu = self._get_menu_cd()
        if menu.exists():
            menu.write({'active': False})

    # ── ORM hooks ─────────────────────────────────────────────────────────────

    @api.model_create_multi
    def create(self, vals_list):
        divisions = super().create(vals_list)
        for div in divisions:
            div._provisionner_interfaces_cd()
        return divisions

    def write(self, vals):
        anciens = {d.id: d.chef_division_id for d in self}
        res = super().write(vals)

        for div in self:
            # Nom change → mettre a jour libelles
            if 'name' in vals:
                action = div._get_action_cd()
                if action.exists():
                    action.write({
                        'name':    f'Coordinateur Etude — {div.name}',
                        'context': str({
                            'sgao_division_id':   div.id,
                            'sgao_division_name': div.name,
                            'sgao_pole_name':     div.pole_id.name if div.pole_id else '',
                        }),
                    })
                menu = div._get_menu_cd()
                if menu.exists():
                    menu.write({'name': f'📂 {div.name}'})

            # Chef change → gerer groupes
            if 'chef_division_id' in vals:
                ancien  = anciens.get(div.id)
                nouveau = div.chef_division_id
                if ancien and ancien != nouveau:
                    div._retirer_groupe_cd(ancien)
                if nouveau:
                    div._ajouter_groupe(nouveau, div._get_group_cd())

            # Archive
            if 'active' in vals:
                if not div.active:
                    div._deprovisionner_interfaces_cd()
                else:
                    menu = div._get_menu_cd()
                    if menu.exists():
                        menu.write({'active': True})
                    div._provisionner_interfaces_cd()

        return res

    def unlink(self):
        for div in self:
            div._deprovisionner_interfaces_cd()
        return super().unlink()

    # ── Computes ──────────────────────────────────────────────────────────────

    @api.depends('collaborateur_ids')
    def _compute_nb_collaborateurs(self):
        for div in self:
            div.nb_collaborateurs = len(div.collaborateur_ids)

    def name_get(self):
        result = []
        for rec in self:
            name = "%s / %s" % (rec.pole_id.code or '', rec.name) if rec.pole_id else rec.name
            result.append((rec.id, name))
        return result