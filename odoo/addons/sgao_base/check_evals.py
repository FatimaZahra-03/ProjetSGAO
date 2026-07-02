# -*- coding: utf-8 -*-

def run_check(self):
    print("--- RUNNING SYNCHRONIZATION ---")
    interfaces = self.env['sgao.evaluateur.interface'].search([])
    interfaces.action_synchroniser_interfaces()
    
    print("--- VERIFYING GROUPS AND MENUS ---")
    for i in interfaces:
        menu = i.menu_id
        groups = menu.group_ids if menu else []
        group_names = [g.name for g in groups]
        user_groups = [g.name for g in i.user_id.group_ids]
        
        print(f"User: {i.user_id.name}")
        print(f"  Menu: {menu.name if menu else 'None'} (Groups: {group_names})")
        print(f"  User Specific Group in User Groups?: {'SGAO — Évaluateur : ' + i.user_id.name in user_groups}")
    print("------------------------------")
