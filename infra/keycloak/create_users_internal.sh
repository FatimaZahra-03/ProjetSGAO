#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
#  SGAO — Création des utilisateurs dans Keycloak (realm sgao)
#  Exécuté depuis le conteneur Odoo (réseau Docker: keycloak:8080)
#  Mot de passe : CID@2026!
# ─────────────────────────────────────────────────────────────────────────────
set -e

KEYCLOAK_URL="http://keycloak:8080"
REALM="sgao"
ADMIN_USER="admin"
ADMIN_PASS="admin123"
PASSWORD="CID@2026!"

echo "=== 1. Obtention du token admin ==="
TOKEN=$(curl -s -X POST "${KEYCLOAK_URL}/realms/master/protocol/openid-connect/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  --data-urlencode "client_id=admin-cli" \
  --data-urlencode "username=${ADMIN_USER}" \
  --data-urlencode "password=${ADMIN_PASS}" \
  --data-urlencode "grant_type=password" \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])" 2>/dev/null)

if [ -z "$TOKEN" ]; then
  echo "ERREUR: Impossible d'obtenir le token admin."
  exit 1
fi
echo "Token obtenu avec succès."

echo ""
echo "=== 2. Rôles disponibles dans le realm ${REALM} ==="
curl -s -X GET "${KEYCLOAK_URL}/admin/realms/${REALM}/roles" \
  -H "Authorization: Bearer ${TOKEN}" \
  | python3 -c "import sys,json; [print(' -', r['name']) for r in json.load(sys.stdin)]"
echo ""

# ─────────────────────────────────────────────────────────────────────────────
create_user() {
  local EMAIL="$1"
  local FIRST="$2"
  local LAST="$3"
  local ROLE="$4"

  echo "--- ${EMAIL} (${FIRST} ${LAST}) ---"

  HTTP_CODE=$(curl -s -o /tmp/kcresp.txt -w "%{http_code}" \
    -X POST "${KEYCLOAK_URL}/admin/realms/${REALM}/users" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    -d "{\"username\":\"${EMAIL}\",\"email\":\"${EMAIL}\",\"firstName\":\"${FIRST}\",\"lastName\":\"${LAST}\",\"enabled\":true,\"emailVerified\":true}")

  if [ "$HTTP_CODE" = "201" ]; then
    echo "  ✅ Créé (201)"
  elif [ "$HTTP_CODE" = "409" ]; then
    echo "  ⚠️  Déjà existant (409)"
  else
    echo "  ❌ Erreur HTTP ${HTTP_CODE}: $(cat /tmp/kcresp.txt)"
    return
  fi

  USER_ID=$(curl -s -X GET "${KEYCLOAK_URL}/admin/realms/${REALM}/users?email=${EMAIL}&exact=true" \
    -H "Authorization: Bearer ${TOKEN}" \
    | python3 -c "import sys,json; u=json.load(sys.stdin); print(u[0]['id']) if u else print('')" 2>/dev/null)

  if [ -z "$USER_ID" ]; then
    echo "  ❌ ID introuvable pour ${EMAIL}"
    return
  fi
  echo "  ID: ${USER_ID}"

  # Définir le mot de passe
  PW_CODE=$(curl -s -o /dev/null -w "%{http_code}" \
    -X PUT "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${USER_ID}/reset-password" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    -d "{\"type\":\"password\",\"value\":\"${PASSWORD}\",\"temporary\":false}")
  echo "  🔑 Mot de passe défini: HTTP ${PW_CODE}"

  # Assigner le rôle
  if [ -n "$ROLE" ]; then
    ROLE_RESP=$(curl -s -X GET "${KEYCLOAK_URL}/admin/realms/${REALM}/roles/${ROLE}" \
      -H "Authorization: Bearer ${TOKEN}")
    ROLE_ID=$(echo "$ROLE_RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('id',''))" 2>/dev/null)

    if [ -n "$ROLE_ID" ] && [ "$ROLE_ID" != "None" ]; then
      ROLE_CODE=$(curl -s -o /dev/null -w "%{http_code}" \
        -X POST "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${USER_ID}/role-mappings/realm" \
        -H "Authorization: Bearer ${TOKEN}" \
        -H "Content-Type: application/json" \
        -d "[{\"id\":\"${ROLE_ID}\",\"name\":\"${ROLE}\"}]")
      echo "  🎭 Rôle '${ROLE}': HTTP ${ROLE_CODE}"
    else
      echo "  ⚠️  Rôle '${ROLE}' non trouvé — créé sans rôle"
    fi
  fi
  echo ""
}

echo "=== 3. Création des utilisateurs SGAO ==="
create_user "fatimazahrakasmi2003@gmail.com" "Fatima Zahra" "Kasmi"       "COORDINATEUR"
create_user "coordinateur2@cid.ma"           "Coordinateur" "2"           "COORDINATEUR"
create_user "coordinateur3@gmail.com"        "Coordinateur" "3"           "COORDINATEUR"
create_user "fzkas2026@gmail.com"            "Decisionnaire" "Strategique" "DECISIONNAIRE"
create_user "fzkas2006@gmail.com"            "Evaluateur"   "1"           "EVALUATEUR_OPP"
create_user "fzkasmi@insea.ac.ma"            "Evaluateur"   "2"           "EVALUATEUR_OPP"
create_user "kasmifz397@gmail.com"           "Responsable"  "Offre1"      "RESP_OFFRE"
create_user "kasfati7@gmail.com"             "Responsable"  "Offre2"      "RESP_OFFRE"
create_user "dts@cid.ma"                     "Validateur"   "Budget"      "VALIDATEUR_BUDGET"
create_user "veilleur@gmail.com"             "Veilleur"     "Opportunite" "VEILLEUR_OPP"

echo "=== ✅ Terminé — Mot de passe : ${PASSWORD} ==="
