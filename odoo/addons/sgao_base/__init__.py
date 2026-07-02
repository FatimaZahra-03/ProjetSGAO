from . import models


def post_init_hook(env):
    """Charge les motifs de rejet par défaut au premier install."""
    env['sgao.justification.type']._load_default_motifs()
    _restrict_menus_for_sgao_users(env)


def _restrict_menus_for_sgao_users(env):
    """
    Masque les apps Odoo natives pour les utilisateurs SGAO.
    Seule l'application SGAO reste visible.
    Appelé au post_init et à chaque mise à jour via post_load.
    """
    import logging
    _logger = logging.getLogger(__name__)

    # Groupes SGAO — seuls utilisateurs concernés
    sgao_group_xmlids = [
        'sgao_base.group_veilleur_opp',
        'sgao_base.group_decisionnaire_strategique',
        'sgao_base.group_responsable_opp',
        'sgao_base.group_coordinateur_etude',
        'sgao_base.group_evaluateur_opp',
        'sgao_base.group_validateur_budgetaire',
        'sgao_base.group_cadre_administratif',
    ]
    sgao_groups = env['res.groups']
    for xmlid in sgao_group_xmlids:
        try:
            g = env.ref(xmlid, raise_if_not_found=False)
            if g:
                sgao_groups |= g
        except Exception:
            pass

    if not sgao_groups:
        return

    admin_group = env.ref('base.group_system', raise_if_not_found=False)
    if not admin_group:
        return

    # Menus racines à masquer (recherche par nom ou par parent=False)
    # On cherche les menus racines qui ne sont PAS SGAO
    sgao_menu = env.ref('sgao_frontend.menu_sgao_root', raise_if_not_found=False)
    sgao_menu_id = sgao_menu.id if sgao_menu else None

    root_menus = env['ir.ui.menu'].sudo().search([('parent_id', '=', False)])
    for menu in root_menus:
        if menu.id == sgao_menu_id:
            continue  # Ne pas toucher au menu SGAO
        # Restreindre ce menu aux admins seulement
        try:
            menu.sudo().write({'groups_id': [(6, 0, [admin_group.id])]})
        except Exception as e:
            _logger.warning('_restrict_menus: impossible de restreindre %s: %s', menu.name, e)

    _logger.info('_restrict_menus_for_sgao_users: menus natifs masqués pour utilisateurs SGAO')