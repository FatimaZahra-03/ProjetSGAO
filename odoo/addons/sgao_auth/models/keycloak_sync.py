import logging
from odoo import models, api

_logger = logging.getLogger('sgao.auth')

ROLE_GROUP_MAP = {
    'DECISIONNAIRE_STRATEGIQUE': 'sgao_base.group_decisionnaire_strategique',
    'VEILLEUR_OPPORTUNITE':       'sgao_base.group_veilleur_opp',
    'VALIDATEUR_BUDGETAIRE':      'sgao_base.group_validateur_budgetaire',
    'RESPONSABLE_OPP':            'sgao_base.group_responsable_opp',
    'CORDONATEUR_ETUDE_OPP':      'sgao_base.group_coordinateur_etude',
    'EVALUATEUR_OPP':             'sgao_base.group_evaluateur_opp',
    'CADRE_ADMINISTRATIF':        'sgao_base.group_cadre_administratif',
}


class ResUsers(models.Model):
    """
    Synchronisation roles Keycloak -> groupes Odoo apres connexion SSO.
    Compatible Odoo 19 : _auth_oauth_signin retourne le login (string), pas l'id.
    """
    _inherit = 'res.users'

    @api.model
    def _auth_oauth_signin(self, provider, validation, params):
        email = validation.get('email')
        username = validation.get('preferred_username')
        oauth_uid = validation.get('user_id') or validation.get('sub')
        
        if oauth_uid:
            user = self.env['res.users'].sudo()
            
            # 1. Essayer de trouver par login = username (ex: responsable_offre1)
            if username:
                user = self.sudo().search([('login', '=', username)], limit=1)
                
            # 2. Par login = email (ex: kasmifz397@gmail.com)
            if not user and email:
                user = self.sudo().search([('login', '=', email)], limit=1)
                
            # 3. Par l'adresse email de son partenaire lié (partner_id.email = email)
            if not user and email:
                user = self.sudo().search([('partner_id.email', '=', email)], limit=1)
                
            if user:
                user.write({
                    'oauth_provider_id': provider,
                    'oauth_uid': oauth_uid
                })
                _logger.info('SGAO Auth: Liaison/Mise à jour de l\'utilisateur %s avec Keycloak (UID: %s)', user.login, oauth_uid)

        login = super()._auth_oauth_signin(provider, validation, params)
        if login:
            try:
                user = self.sudo().search([('login', '=', login)], limit=1)
                if user:
                    self._fix_user_group(user)
                    self._sync_keycloak_roles(user, validation)
            except Exception as e:
                _logger.warning('SGAO Auth: erreur post-signin login=%s : %s', login, e)
        return login


    @api.model
    def _fix_user_group(self, user):
        group_portal = self.env.ref('base.group_portal')
        group_user   = self.env.ref('base.group_user')
        if group_portal in user.group_ids:
            user.sudo().write({
                'group_ids': [(3, group_portal.id), (4, group_user.id)]
            })
            _logger.info('SGAO Auth: %s Portal -> Interne', user.login)

    @api.model
    def _sync_keycloak_roles(self, user, validation: dict):
        keycloak_roles = self._extract_roles_from_token(validation)
        groups_to_add, groups_to_remove = [], []
        current_groups = user.group_ids
        for role_name, group_xml_id in ROLE_GROUP_MAP.items():
            group = self.env.ref(group_xml_id, raise_if_not_found=False)
            if not group:
                continue
            if role_name in keycloak_roles:
                if group not in current_groups:
                    groups_to_add.append(group.id)
            else:
                if group in current_groups:
                    groups_to_remove.append(group.id)
        if groups_to_add or groups_to_remove:
            user.sudo().write({'group_ids':
                [(4, g) for g in groups_to_add] + [(3, g) for g in groups_to_remove]})
            _logger.info('SGAO Auth: %s groupes mis a jour', user.login)

    @staticmethod
    def _extract_roles_from_token(validation: dict) -> set:
        if not validation:
            return set()
        roles = set()
        raw = validation.get('roles')
        if isinstance(raw, list):
            roles.update(raw)
        elif isinstance(raw, str) and raw:
            roles.add(raw)
        realm_access = validation.get('realm_access', {})
        if isinstance(realm_access, dict):
            roles.update(realm_access.get('roles', []))
        return roles & set(ROLE_GROUP_MAP.keys())