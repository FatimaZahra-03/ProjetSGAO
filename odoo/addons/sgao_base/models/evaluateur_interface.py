from odoo import models, fields, api, _
import logging

_logger = logging.getLogger('sgao.evaluateur.interface')

_OWL_TAG_EV       = 'sgao_evaluateur_view'
_MENU_EV_PARENT   = 'sgao_frontend.menu_sgao_evaluateur'
_GROUP_EV_XMLID   = 'sgao_base.group_evaluateur_opp'
_PARAM_PREFIX     = 'sgao.evaluateur.interface.'


class SgaoEvaluateurInterface(models.Model):
    """
    Gestion des interfaces dédiées par évaluateur.

    Chaque fois qu'un utilisateur est désigné évaluateur sur une participation,
    ce modèle crée automatiquement :
      - Une action client OWL avec sgao_evaluateur_uid en contexte
      - Un menu sous "Mes Évaluations" (menu_sgao_evaluateur)
        protégé par un groupe DÉDIÉ à cet évaluateur uniquement
      - L'ajout du groupe group_evaluateur_opp à l'utilisateur

    [FIX SECURITE] Le menu parent menu_sgao_evaluateur n'a PAS de groupe commun
    (visible par tous les admins/gestionnaires), mais chaque sous-menu enfant
    est protégé par un groupe dédié à UN SEUL évaluateur.
    Résultat : Évaluateur 1 ne voit QUE son propre sous-menu.

    Un seul enregistrement par utilisateur évaluateur (pas un par participation).
    """
    _name        = 'sgao.evaluateur.interface'
    _description = 'Interface dédiée par évaluateur'
    _rec_name    = 'user_id'

    user_id = fields.Many2one(
        'res.users', string='Évaluateur',
        required=True, ondelete='cascade', index=True,
    )
    action_id = fields.Many2one(
        'ir.actions.client', string='Action OWL',
        ondelete='set null',
    )
    menu_id = fields.Many2one(
        'ir.ui.menu', string='Menu',
        ondelete='set null',
    )
    active = fields.Boolean(default=True)

    _unique_user = models.Constraint(
        'UNIQUE(user_id)',
        'Un seul enregistrement par évaluateur.',
    )

    @api.model
    def provisionner(self, user):
        """Crée ou réactive l'interface pour un évaluateur.
        Appelé depuis participation_pole.py lors de l'affectation d'un évaluateur.
        """
        if not user or not user.id:
            return
        existing = self.sudo().search([('user_id', '=', user.id)], limit=1)
        if existing:
            # Réactiver si archivé
            if not existing.active:
                existing.write({'active': True})
                if existing.menu_id:
                    existing.menu_id.write({'active': True})
            # Ajouter le groupe si manquant
            self._ajouter_groupe_ev(user)
            return existing

        # Créer l'action OWL avec le contexte de l'évaluateur
        action = self.env['ir.actions.client'].sudo().create({
            'name':    f'Mes Évaluations — {user.name}',
            'tag':     _OWL_TAG_EV,
            'target':  'main',
            'context': str({
                'sgao_evaluateur_uid':  user.id,
                'sgao_evaluateur_nom':  user.name,
            }),
        })

        # Créer le groupe dédié à CET évaluateur uniquement
        group_spec = self._get_or_create_group_ev_specifique(user)

        # Créer le sous-menu enfant de menu_sgao_evaluateur
        # protégé UNIQUEMENT par le groupe dédié à cet évaluateur
        parent = self.env.ref(_MENU_EV_PARENT, raise_if_not_found=False)
        menu = self.env['ir.ui.menu'].sudo().create({
            'name':      f'👤 {user.name}',
            'parent_id': parent.id if parent else False,
            'action':    f'ir.actions.client,{action.id}',
            # [FIX SECURITE] group_ids contient UNIQUEMENT le groupe dédié
            # => seul cet évaluateur voit ce sous-menu
            'group_ids': [(6, 0, [group_spec.id])],
            'sequence':  10,
            'active':    True,
        })

        interface = self.sudo().create({
            'user_id':   user.id,
            'action_id': action.id,
            'menu_id':   menu.id,
        })

        # Ajouter les groupes à l'utilisateur
        self._ajouter_groupe_ev(user)

        _logger.info("SGAO — Interface évaluateur créée pour %s (action=%d, menu=%d)",
                     user.name, action.id, menu.id)
        return interface

    @api.model
    def _get_or_create_group_ev_specifique(self, user):
        """Crée ou récupère le groupe Odoo dédié pour cet évaluateur.
        Ce groupe est assigné à l'utilisateur ET au menu — garantissant
        qu'un seul utilisateur peut voir son propre menu.
        """
        group_name = f'SGAO — Évaluateur : {user.name}'
        group = self.env['res.groups'].sudo().search([('name', '=', group_name)], limit=1)
        if not group:
            privilege = self.env.ref('sgao_base.sgao_privilege', raise_if_not_found=False)
            group_ev = self.env.ref(_GROUP_EV_XMLID, raise_if_not_found=False)
            vals = {'name': group_name}
            if privilege:
                vals['privilege_id'] = privilege.id
            if group_ev:
                vals['implied_ids'] = [(4, group_ev.id)]
            group = self.env['res.groups'].sudo().create(vals)
            _logger.info("SGAO — Groupe EV dédié créé : '%s' (id=%d)", group_name, group.id)
        return group

    @api.model
    def _ajouter_groupe_ev(self, user):
        """Ajoute group_evaluateur_opp ET le groupe spécifique à l'utilisateur."""
        group = self.env.ref(_GROUP_EV_XMLID, raise_if_not_found=False)
        if group and group not in user.sudo().group_ids:
            user.sudo().write({'group_ids': [(4, group.id)]})

        group_spec = self._get_or_create_group_ev_specifique(user)
        if group_spec and group_spec not in user.sudo().group_ids:
            user.sudo().write({'group_ids': [(4, group_spec.id)]})

    def deprovisionner(self):
        """Archive le menu (ne supprime pas l'action pour conserver l'historique)."""
        self.ensure_one()
        if self.menu_id:
            self.menu_id.write({'active': False})
        self.write({'active': False})
        _logger.info("SGAO — Interface évaluateur archivée pour %s", self.user_id.name)

    def action_synchroniser_interfaces(self):
        """Met à jour les groupes et menus de tous les enregistrements sélectionnés."""
        for interface in self:
            user = interface.user_id
            group_spec = interface._get_or_create_group_ev_specifique(user)
            interface._ajouter_groupe_ev(user)
            if interface.menu_id:
                # [FIX] Forcer le menu à n'avoir QUE le groupe dédié
                interface.menu_id.sudo().write({
                    'group_ids': [(6, 0, [group_spec.id])],
                    'active': True,
                })
        return True