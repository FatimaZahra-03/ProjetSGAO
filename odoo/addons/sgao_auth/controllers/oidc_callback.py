import logging
import json
import urllib.request
import urllib.parse
import os

from odoo import http
from odoo.http import request
from odoo.exceptions import AccessDenied

_logger = logging.getLogger('sgao.auth.callback')

KEYCLOAK_URL    = os.environ.get('KEYCLOAK_URL',    'http://keycloak:8080')
KEYCLOAK_REALM  = os.environ.get('KEYCLOAK_REALM',  'sgao')
KEYCLOAK_CLIENT = os.environ.get('KEYCLOAK_CLIENT', 'sgao-odoo')
KEYCLOAK_SECRET = os.environ.get('KEYCLOAK_SECRET', '')


class SgaoOidcCallback(http.Controller):
    """
    Contrôleur OIDC SGAO.

    /sgao/auth/callback  — reçoit le code d'autorisation de Keycloak,
                           l'échange contre un access_token + id_token,
                           en extrait les claims (email, roles…),
                           et redirige vers Odoo avec la session créée.

    Ce contrôleur est un complément au mécanisme auth_oidc d'Odoo 19.
    Il sert principalement à :
      1. Gérer les redirections customisées post-login.
      2. Exposer un endpoint de debug pour tester la configuration OIDC.
      3. Permettre un logout SSO propre vers Keycloak.
    """

    # ─────────────────────────────────────────────────────────────────
    #  Callback principal OIDC
    # ─────────────────────────────────────────────────────────────────

    @http.route('/sgao/auth/callback', type='http', auth='none', csrf=False, methods=['GET'])
    def oidc_callback(self, **kwargs):
        """
        Reçoit le « code » de Keycloak après authentification.
        Odoo 19 + auth_oidc gère nativement le flux PKCE/Authorization Code.
        Ce callback additionnel sert à forcer la synchronisation des rôles
        et à rediriger vers le dashboard SGAO approprié selon le rôle.
        """
        code  = kwargs.get('code')
        state = kwargs.get('state', '')
        error = kwargs.get('error')

        if error:
            _logger.warning('SGAO OIDC: erreur retournée par Keycloak : %s', error)
            return request.redirect('/web/login?error=oidc_error')

        if not code:
            return request.redirect('/web/login?error=missing_code')

        try:
            # Échange du code contre les tokens
            token_data = self._exchange_code_for_tokens(code)
            if not token_data:
                return request.redirect('/web/login?error=token_exchange_failed')

            # Extraction des claims
            userinfo = self._get_userinfo(token_data.get('access_token', ''))
            email    = userinfo.get('email') or userinfo.get('preferred_username', '')

            if not email:
                _logger.error('SGAO OIDC: claim email/preferred_username absente')
                return request.redirect('/web/login?error=no_email')

            # Synchronisation rôles dans Odoo (via ResUsers._sync_keycloak_roles)
            users = request.env['res.users'].sudo().search(
                [('login', '=', email)], limit=1
            )
            if users:
                users._sync_keycloak_roles(users, userinfo)

            # Redirection vers le dashboard SGAO
            return request.redirect('/odoo/sgao')

        except Exception as e:
            _logger.exception('SGAO OIDC callback error: %s', e)
            return request.redirect('/web/login?error=callback_exception')

    # ─────────────────────────────────────────────────────────────────
    #  Logout SSO
    # ─────────────────────────────────────────────────────────────────

    @http.route('/sgao/auth/logout', type='http', auth='user', csrf=False, methods=['GET'])
    def sso_logout(self, **kwargs):
        """
        Déconnexion SSO : invalide la session Odoo ET redirige vers
        l'endpoint de logout Keycloak pour une déconnexion globale.
        """
        request_host = request.httprequest.environ.get('HTTP_HOST', 'localhost:8069')
        request_hostname = request_host.split(':')[0]
        # Le port externe de Keycloak est 8080
        external_keycloak_url = f"http://{request_hostname}:8080"

        logout_url = (
            f"{external_keycloak_url}/realms/{KEYCLOAK_REALM}"
            f"/protocol/openid-connect/logout"
            f"?client_id={KEYCLOAK_CLIENT}"
            f"&post_logout_redirect_uri={urllib.parse.quote(request.httprequest.url_root + 'web/login', safe='')}"
        )
        request.session.logout(keep_db=True)
        return request.redirect(logout_url, local=False)

    @http.route('/sgao/auth/relogin', type='http', auth='none', csrf=False, methods=['GET'])
    def relogin_as_user(self, username='', **kwargs):
        """
        Endpoint appelé après le logout Keycloak (via redirect_uri).
        1. Invalide la session Odoo côté serveur.
        2. Construit l'URL d'authentification Keycloak avec le bon flux OIDC d'Odoo
           (y compris state, redirect_uri et PKCE challenge), ainsi que le login_hint.
        3. Redirige l'utilisateur vers Keycloak pour une connexion transparente.

        Utilisé par demo_login.html pour changer d'utilisateur proprement.
        """
        try:
            # ── 1. Invalider la session Odoo côté serveur ────────────────────
            try:
                request.session.logout(keep_db=True)
            except Exception:
                pass

            # ── 2. Récupérer le provider OIDC sgao-odoo actif ────────────────
            provider = request.env['auth.oauth.provider'].sudo().search([
                ('client_id', '=', KEYCLOAK_CLIENT),
                ('enabled', '=', True)
            ], limit=1)

            if not provider:
                _logger.error("SGAO relogin: aucun provider OIDC actif trouvé pour le client %s", KEYCLOAK_CLIENT)
                return request.redirect('/web/login')

            # ── 3. Construire le state Odoo ─────────────────────────────────
            # d: base de données
            # p: ID du provider (7)
            # r: URL de redirection post-login
            redirect_url = request.httprequest.url_root + 'odoo'
            state_dict = {
                'd': request.session.db or 'sgao_db',
                'p': provider.id,
                'r': urllib.parse.quote_plus(redirect_url),
            }
            state_str = json.dumps(state_dict)

            # ── 4. Calculer le code_challenge pour PKCE ─────────────────────
            import base64
            import hashlib
            import secrets
            
            code_verifier = provider.code_verifier or ''
            code_challenge = base64.urlsafe_b64encode(
                hashlib.sha256(code_verifier.encode("ascii")).digest()
            ).rstrip(b"=").decode('ascii')

            # ── 5. Déterminer l'URL Keycloak externe visible par le navigateur 
            request_host = request.httprequest.environ.get('HTTP_HOST', 'localhost:8069')
            request_hostname = request_host.split(':')[0]
            # Le port externe de Keycloak est 8080
            external_keycloak_url = f"http://{request_hostname}:8080"

            # ── 6. Construire l'URL de redirection avec tous les paramètres ──
            keycloak_auth_endpoint = (
                f"{external_keycloak_url}/realms/{KEYCLOAK_REALM}"
                f"/protocol/openid-connect/auth"
            )
            
            params = urllib.parse.urlencode({
                'response_type':         'code',
                'client_id':             KEYCLOAK_CLIENT,
                'redirect_uri':          request.httprequest.url_root + 'auth_oauth/signin',
                'scope':                 provider.scope or 'openid email profile roles',
                'state':                 state_str,
                'nonce':                 secrets.token_urlsafe(16),
                'code_challenge':        code_challenge,
                'code_challenge_method': 'S256',
                'login_hint':            username,
            })
            
            keycloak_url = f"{keycloak_auth_endpoint}?{params}"
            
            _logger.info('SGAO relogin: redirection vers Keycloak avec login_hint=%s', username)
            return request.redirect(keycloak_url, local=False)

        except Exception as e:
            _logger.exception('SGAO relogin: erreur inattendue : %s', e)
            return request.redirect('/web/login')



    # ─────────────────────────────────────────────────────────────────
    #  Endpoint de diagnostic (admin uniquement)
    # ─────────────────────────────────────────────────────────────────

    @http.route('/sgao/auth/status', type='jsonrpc', auth='user', methods=['POST'], csrf=False)
    def auth_status(self, **kwargs):
        """
        Retourne la configuration OIDC active et les groupes SGAO
        de l'utilisateur connecté. Utile pour déboguer le mapping.
        """
        user = request.env.user
        sgao_groups = user.groups_id.filtered(
            lambda g: g.privilege_id and 'SGAO' in (g.privilege_id.name or '')
        )
        return {
            'status':      'ok',
            'user':        user.login,
            'keycloak_url': KEYCLOAK_URL,
            'realm':       KEYCLOAK_REALM,
            'client_id':   KEYCLOAK_CLIENT,
            'sgao_groups': [{'id': g.id, 'name': g.name} for g in sgao_groups],
        }

    # ─────────────────────────────────────────────────────────────────
    #  Helpers privés
    # ─────────────────────────────────────────────────────────────────

    def _exchange_code_for_tokens(self, code):
        """Échange le code d'autorisation contre access_token + id_token."""
        token_url = (
            f"{KEYCLOAK_URL}/realms/{KEYCLOAK_REALM}"
            f"/protocol/openid-connect/token"
        )
        payload = urllib.parse.urlencode({
            'grant_type':    'authorization_code',
            'code':          code,
            'client_id':     KEYCLOAK_CLIENT,
            'client_secret': KEYCLOAK_SECRET,
            'redirect_uri':  'http://localhost:8069/sgao/auth/callback',
        }).encode('utf-8')

        req = urllib.request.Request(
            token_url, data=payload,
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            method='POST'
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode('utf-8'))
        except Exception as e:
            _logger.error('SGAO OIDC: échec échange token : %s', e)
            return None

    def _get_userinfo(self, access_token):
        """Appelle l'endpoint userinfo Keycloak pour récupérer les claims."""
        userinfo_url = (
            f"{KEYCLOAK_URL}/realms/{KEYCLOAK_REALM}"
            f"/protocol/openid-connect/userinfo"
        )
        req = urllib.request.Request(
            userinfo_url,
            headers={'Authorization': f'Bearer {access_token}'},
            method='GET'
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode('utf-8'))
        except Exception as e:
            _logger.error('SGAO OIDC: échec userinfo : %s', e)
            return {}

    def _get_admin_token(self):
        """Obtient un token admin Keycloak pour les opérations de gestion."""
        admin_user = os.environ.get('KEYCLOAK_ADMIN', 'admin')
        admin_pass = os.environ.get('KEYCLOAK_ADMIN_PASSWORD', 'admin123')
        url = f"{KEYCLOAK_URL}/realms/master/protocol/openid-connect/token"
        data = urllib.parse.urlencode({
            'grant_type': 'password',
            'client_id':  'admin-cli',
            'username':   admin_user,
            'password':   admin_pass,
        }).encode('utf-8')
        req = urllib.request.Request(
            url, data=data,
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
            method='POST'
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return json.loads(resp.read().decode('utf-8')).get('access_token')
        except Exception as e:
            _logger.error('SGAO relogin: impossible d\'obtenir le token admin : %s', e)
            return None

    def _delete_all_realm_sessions(self, admin_token):
        """Supprime toutes les sessions actives du realm via l'API admin Keycloak."""
        # Endpoint : DELETE /admin/realms/{realm}/sessions/{sessionId}
        # Pour supprimer toutes les sessions, on utilise le logout global du realm
        url = f"{KEYCLOAK_URL}/admin/realms/{KEYCLOAK_REALM}/logout-all"
        req = urllib.request.Request(
            url,
            data=b'{}',
            headers={
                'Authorization': f'Bearer {admin_token}',
                'Content-Type': 'application/json',
            },
            method='POST'
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                _logger.info('SGAO relogin: toutes les sessions Keycloak supprimées (HTTP %s)', resp.status)
        except urllib.error.HTTPError as e:
            _logger.warning('SGAO relogin: logout-all HTTP %s : %s', e.code, e.read().decode())
        except Exception as e:
            _logger.error('SGAO relogin: erreur suppression sessions : %s', e)

    def _get_oidc_auth_params(self):
        """Récupère les paramètres OIDC du provider auth_oidc configuré dans Odoo."""
        try:
            # Cherche le provider OIDC qui a le client_id sgao-odoo
            providers = request.env['auth.oauth.provider'].sudo().search([
                ('client_id', '=', KEYCLOAK_CLIENT)
            ], limit=1)
            if providers:
                return {
                    'redirect_uri': providers.mapped('auth_endpoint')[0] if providers else '',
                }
        except Exception as e:
            _logger.debug('SGAO: impossible de lire le provider OIDC : %s', e)
        # Fallback
        return {'redirect_uri': 'http://localhost:8069/auth_oidc'}

