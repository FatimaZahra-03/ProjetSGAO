import os
import re

TARGET_DIR = r"d:\hp\Nouveau dossier\ProjetSGAO\odoo\addons\sgao_frontend"

REPLACEMENTS = [
    # XML fields
    (r'name="client"', r'name="client_id"'),
    (r"name='client'", r"name='client_id'"),
    
    # XML t-esc outputs
    (r't-esc="opp\.client"', r't-esc="opp.client_id ? opp.client_id[1] : \'—\'"'),
    (r't-esc="state\.opp\.client"', r't-esc="state.opp.client_id ? state.opp.client_id[1] : \'—\'"'),
    (r't-esc="v\.client"', r't-esc="v.client_id ? v.client_id[1] : \'—\'"'),
    
    # JS form states
    (r'client: ""', r'client_id: ""'),
    (r'client: imp\.client', r'client_id: imp.client_id'),
    (r'state\.form\.client\b', r'state.form.client_id'),
    
    # JS field arrays
    (r'"client"', r'"client_id"'),
    (r"'client'", r"'client_id'"),
    
    # Validation
    (r'!\s*this\.state\.form\.client_id\b', r'!this.state.form.client_id'), # in case it matches
]

def process_file(filepath):
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()
    
    original = content
    for pattern, repl in REPLACEMENTS:
        # Simple string replace for field arrays where exact match is needed
        if pattern == r'"client"':
            content = content.replace('"client"', '"client_id"')
        elif pattern == r"'client'":
            content = content.replace("'client'", "'client_id'")
        else:
            content = re.sub(pattern, repl, content)
            
    if content != original:
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(content)
        print(f"Updated: {filepath}")

for root, _, files in os.walk(TARGET_DIR):
    for file in files:
        if file.endswith('.xml') or file.endswith('.js'):
            process_file(os.path.join(root, file))

print("Migration done.")
