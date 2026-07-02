#!/bin/bash
# Fixe le Décisionnaire Stratégique : met à jour l'email Keycloak pour correspondre au login Odoo
# Odoo login   : fzks2026@gmail.com   (sans 'a')
# Keycloak email: fzkas2026@gmail.com  (avec 'a')
# On corrige Keycloak → fzks2026@gmail.com  ET on lie le compte Odoo

KEYCLOAK_URL="http://keycloak:8080"
REALM="sgao"

TOKEN=$(curl -s -X POST "${KEYCLOAK_URL}/realms/master/protocol/openid-connect/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  --data-urlencode "client_id=admin-cli" \
  --data-urlencode "username=admin" \
  --data-urlencode "password=admin123" \
  --data-urlencode "grant_type=password" \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])" 2>/dev/null)

echo "Token OK"

# 1. Trouver l'utilisateur Keycloak fzkas2026@gmail.com
USER_ID=$(curl -s -X GET "${KEYCLOAK_URL}/admin/realms/${REALM}/users?email=fzkas2026@gmail.com&exact=true" \
  -H "Authorization: Bearer ${TOKEN}" \
  | python3 -c "import sys,json; u=json.load(sys.stdin); print(u[0]['id'] if u else '')" 2>/dev/null)

echo "Décisionnaire Keycloak ID: ${USER_ID}"

# 2. Mettre à jour l'email + username dans Keycloak
CODE=$(curl -s -o /tmp/kc_update.txt -w "%{http_code}" \
  -X PUT "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${USER_ID}" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d "{\"username\":\"fzks2026@gmail.com\",\"email\":\"fzks2026@gmail.com\",\"emailVerified\":true}")
echo "Mise à jour Keycloak: HTTP ${CODE} $(cat /tmp/kc_update.txt)"

# 3. Afficher le SUB pour liaison Odoo
echo "SUB Keycloak (pour oauth_uid): ${USER_ID}"
echo ""
echo "Commande SQL à exécuter dans Odoo DB:"
echo "UPDATE res_users SET oauth_provider_id=7, oauth_uid='${USER_ID}' WHERE login='fzks2026@gmail.com';"
