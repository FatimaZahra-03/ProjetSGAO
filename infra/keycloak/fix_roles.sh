#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
#  SGAO — Correction des rôles Keycloak (noms exacts du realm sgao)
# ─────────────────────────────────────────────────────────────────────────────
KEYCLOAK_URL="http://keycloak:8080"
REALM="sgao"

echo "=== Obtention du token admin ==="
TOKEN=$(curl -s -X POST "${KEYCLOAK_URL}/realms/master/protocol/openid-connect/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  --data-urlencode "client_id=admin-cli" \
  --data-urlencode "username=admin" \
  --data-urlencode "password=admin123" \
  --data-urlencode "grant_type=password" \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])" 2>/dev/null)

echo "Token OK"

assign_role() {
  local EMAIL="$1"
  local ROLE="$2"

  USER_ID=$(curl -s -X GET "${KEYCLOAK_URL}/admin/realms/${REALM}/users?email=${EMAIL}&exact=true" \
    -H "Authorization: Bearer ${TOKEN}" \
    | python3 -c "import sys,json; u=json.load(sys.stdin); print(u[0]['id']) if u else print('')" 2>/dev/null)

  ROLE_RESP=$(curl -s -X GET "${KEYCLOAK_URL}/admin/realms/${REALM}/roles/${ROLE}" \
    -H "Authorization: Bearer ${TOKEN}")
  ROLE_ID=$(echo "$ROLE_RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('id',''))" 2>/dev/null)

  if [ -z "$USER_ID" ]; then
    echo "  ❌ Utilisateur introuvable: ${EMAIL}"
    return
  fi
  if [ -z "$ROLE_ID" ] || [ "$ROLE_ID" = "None" ]; then
    echo "  ❌ Rôle introuvable: ${ROLE}"
    return
  fi

  CODE=$(curl -s -o /dev/null -w "%{http_code}" \
    -X POST "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${USER_ID}/role-mappings/realm" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    -d "[{\"id\":\"${ROLE_ID}\",\"name\":\"${ROLE}\"}]")
  echo "  ✅ ${EMAIL} → ${ROLE} (HTTP ${CODE})"
}

echo ""
echo "=== Assignation des rôles corrects ==="

# Coordinateurs → CORDONATEUR_ETUDE_OPP
assign_role "fatimazahrakasmi2003@gmail.com" "CORDONATEUR_ETUDE_OPP"
assign_role "coordinateur2@cid.ma"           "CORDONATEUR_ETUDE_OPP"
assign_role "coordinateur3@gmail.com"        "CORDONATEUR_ETUDE_OPP"

# Décisionnaire → DECISIONNAIRE_STRATEGIQUE
assign_role "fzkas2026@gmail.com" "DECISIONNAIRE_STRATEGIQUE"

# Responsables Offre → RESPONSABLE_OPP
assign_role "kasmifz397@gmail.com" "RESPONSABLE_OPP"
assign_role "kasfati7@gmail.com"   "RESPONSABLE_OPP"

# Validateur Budget → VALIDATEUR_BUDGETAIRE
assign_role "dts@cid.ma" "VALIDATEUR_BUDGETAIRE"

# Veilleur → VEILLEUR_OPPORTUNITE
assign_role "veilleur@gmail.com" "VEILLEUR_OPPORTUNITE"

echo ""
echo "=== ✅ Rôles corrigés ==="
