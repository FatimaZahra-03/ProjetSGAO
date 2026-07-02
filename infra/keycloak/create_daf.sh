#!/bin/bash
# Crée l'utilisateur daf@cid.ma dans Keycloak avec le bon sub 
# et met à jour son mot de passe CID@2026!
KEYCLOAK_URL="http://keycloak:8080"
REALM="sgao"

TOKEN=$(curl -s -X POST "${KEYCLOAK_URL}/realms/master/protocol/openid-connect/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  --data-urlencode "client_id=admin-cli" \
  --data-urlencode "username=admin" \
  --data-urlencode "password=admin123" \
  --data-urlencode "grant_type=password" \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
echo "Token OK"

# Créer l'utilisateur daf@cid.ma
CODE=$(curl -s -o /tmp/daf_create.txt -w "%{http_code}" \
  -X POST "${KEYCLOAK_URL}/admin/realms/${REALM}/users" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"username":"daf@cid.ma","email":"daf@cid.ma","firstName":"Veilleur","lastName":"DAF","enabled":true,"emailVerified":true}')
echo "Création daf@cid.ma: HTTP ${CODE} $(cat /tmp/daf_create.txt)"

# Récupérer son ID
USER_ID=$(curl -s -X GET "${KEYCLOAK_URL}/admin/realms/${REALM}/users?email=daf@cid.ma&exact=true" \
  -H "Authorization: Bearer ${TOKEN}" \
  | python3 -c "import sys,json; u=json.load(sys.stdin); print(u[0]['id'] if u else '')")
echo "ID: ${USER_ID}"

# Définir le mot de passe
PW=$(curl -s -o /dev/null -w "%{http_code}" \
  -X PUT "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${USER_ID}/reset-password" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"type":"password","value":"CID@2026!","temporary":false}')
echo "Mot de passe: HTTP ${PW}"

echo ""
echo "SUB Keycloak de daf@cid.ma: ${USER_ID}"
echo "Mettre à jour Odoo DB avec:"
echo "UPDATE res_users SET oauth_uid='${USER_ID}' WHERE login='daf@cid.ma';"
