#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
#  SGAO — Récupération des sub (UUID) Keycloak de chaque utilisateur
#  Pour les lier aux comptes Odoo (oauth_uid)
# ─────────────────────────────────────────────────────────────────────────────
KEYCLOAK_URL="http://keycloak:8080"
REALM="sgao"

echo "=== Token admin ==="
TOKEN=$(curl -s -X POST "${KEYCLOAK_URL}/realms/master/protocol/openid-connect/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  --data-urlencode "client_id=admin-cli" \
  --data-urlencode "username=admin" \
  --data-urlencode "password=admin123" \
  --data-urlencode "grant_type=password" \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])" 2>/dev/null)
echo "Token OK"
echo ""

get_sub() {
  local EMAIL="$1"
  local SUB=$(curl -s -X GET "${KEYCLOAK_URL}/admin/realms/${REALM}/users?email=${EMAIL}&exact=true" \
    -H "Authorization: Bearer ${TOKEN}" \
    | python3 -c "import sys,json; u=json.load(sys.stdin); print(u[0]['id'] if u else '')" 2>/dev/null)
  echo "${EMAIL}=${SUB}"
}

echo "=== SUBs Keycloak ==="
get_sub "fatimazahrakasmi2003@gmail.com"
get_sub "coordinateur2@cid.ma"
get_sub "coordinateur3@gmail.com"
get_sub "fzkas2026@gmail.com"
get_sub "fzkas2006@gmail.com"
get_sub "fzkasmi@insea.ac.ma"
get_sub "kasmifz397@gmail.com"
get_sub "kasfati7@gmail.com"
get_sub "dts@cid.ma"
get_sub "veilleur@gmail.com"
