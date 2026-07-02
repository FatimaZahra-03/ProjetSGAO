import sys
import os
os.environ['ODOO_RC'] = '/etc/odoo/odoo.conf'

from odoo.tools import config
config.parse_config(['-c', '/etc/odoo/odoo.conf'])
config['db_host'] = 'db'
config['db_port'] = 5432
config['db_user'] = 'odoo'
config['db_password'] = 'odoo123'

from odoo import api
from odoo.modules.registry import Registry

print("=== DEBUT DE L'ANALYSE DU PROBLEME D'ACCÈS ===")

reg = Registry('sgao_db')
with reg.cursor() as cr:
    # 1. En tant que user 12
    env_12 = api.Environment(cr, 12, {})
    user_12 = env_12.user
    print(f"Evaluateur 1 User: ID={user_12.id}, Name={user_12.name}, Login={user_12.login}")
    print(f"  Company of user: {user_12.company_id.name} (ID: {user_12.company_id.id})")
    print(f"  Allowed Companies of user: {user_12.company_ids.mapped('name')}")
    
    # Search all opportunites as user 12
    opps_12 = env_12['sgao.opportunite'].search([])
    print(f"Total opportunites visible to uid=12 (search []): {len(opps_12)}")
    
    # Let's inspect the query that Odoo runs
    # In Odoo 17, a search is performed using _search which returns a query object or list of ids.
    # Let's call _search and print the query SQL.
    try:
        query = env_12['sgao.opportunite']._search([])
        print(f"Query class: {query.__class__}")
        sql, params = query.select()
        print(f"SQL SELECT:")
        print(sql)
        print(params)
    except Exception as e:
        print(f"Failed to print SQL query: {e}")
        
    # Let's see if the record rule itself has a problem
    # Let's run a search as superuser, but manually evaluate the record rule domain for each opportunity
    env_su = api.Environment(cr, 1, {})
    opps_su = env_su['sgao.opportunite'].with_context(active_test=False).search([])
    
    print("\n--- Evaluation manuelle des critères de la règle pour chaque opp ---")
    for o in opps_su:
        # evaluate the rule condition:
        # participation_ids.evaluateur_id = user.id OR evaluateur_id = user.id
        eval_principal_match = (o.evaluateur_id.id == 12)
        participations_match = any(p.evaluateur_id.id == 12 for p in o.participation_ids)
        matched = eval_principal_match or participations_match
        
        # also check company or anything else
        print(f"Opp ID={o.id}, Ref={o.reference}, Objet={o.objet[:30]}...")
        print(f"  Evaluateur principal match? {eval_principal_match} (Evaluateur principal ID: {o.evaluateur_id.id})")
        print(f"  Participations match? {participations_match} (Participations: {[(p.pole_id.name, p.evaluateur_id.id) for p in o.participation_ids]})")
        print(f"  Match total? {matched}")
        
        # Let's check why search of env_12 didn't find it if matched is True.
        if matched:
            print("  Checking if user 12 can read this opp specifically:")
            try:
                # Try to read it using env_12
                opp_12 = env_12['sgao.opportunite'].browse(o.id)
                # Access a field to trigger access rule
                ref = opp_12.reference
                print(f"    -> Can read: Yes! (ref={ref})")
            except Exception as read_err:
                print(f"    -> Can read: No! Error: {read_err}")

print("=== FIN DE L'ANALYSE ===")
