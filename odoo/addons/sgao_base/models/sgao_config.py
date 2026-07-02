"""
sgao_config.py — Paramètres globaux SGAO (singleton).
Stocke notamment la date/heure de la dernière synchronisation veille.
"""
from odoo import models, fields, api


class SgaoConfig(models.Model):
    _name        = 'sgao.config'
    _description = 'Configuration SGAO'
    _rec_name    = 'name'

    name              = fields.Char(default='SGAO Config', readonly=True)
    last_sync_veille  = fields.Datetime(string='Dernière synchro veille', readonly=True)
    sync_source       = fields.Char(string='Dernière source synchronisée', readonly=True)
    sync_created      = fields.Integer(string='Derniers AO créés', readonly=True)

    @api.model
    def get_instance(self):
        """Retourne le singleton (crée si absent)."""
        rec = self.search([], limit=1)
        if not rec:
            rec = self.create({'name': 'SGAO Config'})
        return rec

    @api.model
    def set_last_sync(self, source, created):
        """Met à jour la date de synchro et le nombre d'AO créés."""
        rec = self.get_instance()
        rec.write({
            'last_sync_veille': fields.Datetime.now(),
            'sync_source':      source,
            'sync_created':     created,
        })

    @api.model
    def _restrict_native_menus(self):
        """
        Masque tous les menus racines Odoo non-SGAO pour les utilisateurs internes.
        Appelé à chaque démarrage via init() du modèle.
        """
        import logging
        _logger = logging.getLogger(__name__)

        try:
            admin_group = self.env.ref('base.group_system', raise_if_not_found=False)
            sgao_root   = self.env.ref('sgao_frontend.menu_sgao_root', raise_if_not_found=False)
            if not admin_group or not sgao_root:
                return

            root_menus = self.env['ir.ui.menu'].sudo().search([('parent_id', '=', False)])
            for menu in root_menus:
                if menu.id == sgao_root.id:
                    continue
                if admin_group not in menu.groups_id:
                    menu.sudo().write({'groups_id': [(4, admin_group.id)]})
            _logger.info('SGAO: menus natifs restreints aux admins')
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning('SGAO _restrict_native_menus: %s', e)

    def init(self):
        """Exécuté à chaque mise à jour du module."""
        self._restrict_native_menus()