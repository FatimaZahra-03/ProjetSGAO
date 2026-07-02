#!/bin/bash
# Fix email du Décisionnaire dans Keycloak + liaison Odoo
KEYCLOAK_URL="http://keycloak:8080"
REALM="sgao"
USER_ID="50a2ea4b-2fe9-49b9-805f-d13efabff8d3"

TOKEN=$(curl -s -X POST "${KEYCLOAK_URL}/realms/master/protocol/openid-connect/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  --data-urlencode "client_id=admin-cli" \
  --data-urlencode "username=admin" \
  --data-urlencode "password=admin123" \
  --data-urlencode "grant_type=password" \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

echo "Token OK"

# Mettre à jour uniquement l'email (sans toucher au username en readonly)
CODE=$(curl -s -o /tmp/upd.txt -w "%{http_code}" \
  -X PUT "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${USER_ID}" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"email":"fzks2026@gmail.com","emailVerified":true}')

echo "Update Keycloak email: HTTP ${CODE} $(cat /tmp/upd.txt)"

echo "Done."
