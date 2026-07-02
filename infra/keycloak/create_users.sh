#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
#  SGAO — Création des utilisateurs dans Keycloak (realm sgao)
#  Mot de passe : CID@2026!
# ─────────────────────────────────────────────────────────────────────────────
set -e

KEYCLOAK_URL="http://localhost:8080"
REALM="sgao"
ADMIN_USER="admin"
ADMIN_PASS="admin123"
PASSWORD="CID@2026!"

echo "=== 1. Obtention du token admin ==="
TOKEN=$(curl -s -X POST "${KEYCLOAK_URL}/realms/master/protocol/openid-connect/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "client_id=admin-cli" \
  -d "username=${ADMIN_USER}" \
  -d "password=${ADMIN_PASS}" \
  -d "grant_type=password" \
  | grep -o '"access_token":"[^"]*"' | cut -d'"' -f4)

if [ -z "$TOKEN" ]; then
  echo "ERREUR: Impossible d'obtenir le token admin."
  exit 1
fi
echo "Token obtenu avec succès."

echo ""
echo "=== 2. Rôles disponibles dans le realm ${REALM} ==="
curl -s -X GET "${KEYCLOAK_URL}/admin/realms/${REALM}/roles" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  | grep -o '"name":"[^"]*"' | cut -d'"' -f4
echo ""

# ─────────────────────────────────────────────────────────────────────────────
# Fonction pour créer un utilisateur et lui assigner un rôle
# create_user <email> <firstName> <lastName> <role>
# ─────────────────────────────────────────────────────────────────────────────
create_user() {
  local EMAIL="$1"
  local FIRST="$2"
  local LAST="$3"
  local ROLE="$4"

  echo "--- Création de : ${EMAIL} (${FIRST} ${LAST}) ---"

  # Créer l'utilisateur
  HTTP_CODE=$(curl -s -o /tmp/create_resp.json -w "%{http_code}" \
    -X POST "${KEYCLOAK_URL}/admin/realms/${REALM}/users" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    -d "{
      \"username\": \"${EMAIL}\",
      \"email\": \"${EMAIL}\",
      \"firstName\": \"${FIRST}\",
      \"lastName\": \"${LAST}\",
      \"enabled\": true,
      \"emailVerified\": true
    }")

  if [ "$HTTP_CODE" = "201" ]; then
    echo "  ✅ Utilisateur créé (HTTP 201)"
  elif [ "$HTTP_CODE" = "409" ]; then
    echo "  ⚠️  Utilisateur déjà existant (HTTP 409) — mise à jour du mot de passe uniquement"
  else
    echo "  ❌ Erreur création (HTTP ${HTTP_CODE}): $(cat /tmp/create_resp.json)"
    return
  fi

  # Récupérer l'ID de l'utilisateur
  USER_ID=$(curl -s -X GET "${KEYCLOAK_URL}/admin/realms/${REALM}/users?email=${EMAIL}" \
    -H "Authorization: Bearer ${TOKEN}" \
    | grep -o '"id":"[^"]*"' | head -1 | cut -d'"' -f4)

  if [ -z "$USER_ID" ]; then
    echo "  ❌ Impossible de récupérer l'ID utilisateur pour ${EMAIL}"
    return
  fi
  echo "  ID: ${USER_ID}"

  # Définir le mot de passe
  curl -s -o /dev/null -w "  🔑 Mot de passe: HTTP %{http_code}\n" \
    -X PUT "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${USER_ID}/reset-password" \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Content-Type: application/json" \
    -d "{\"type\": \"password\", \"value\": \"${PASSWORD}\", \"temporary\": false}"

  # Assigner le rôle si spécifié
  if [ -n "$ROLE" ]; then
    ROLE_JSON=$(curl -s -X GET "${KEYCLOAK_URL}/admin/realms/${REALM}/roles/${ROLE}" \
      -H "Authorization: Bearer ${TOKEN}")
    ROLE_ID=$(echo "$ROLE_JSON" | grep -o '"id":"[^"]*"' | head -1 | cut -d'"' -f4)

    if [ -n "$ROLE_ID" ]; then
      curl -s -o /dev/null -w "  🎭 Rôle '${ROLE}': HTTP %{http_code}\n" \
        -X POST "${KEYCLOAK_URL}/admin/realms/${REALM}/users/${USER_ID}/role-mappings/realm" \
        -H "Authorization: Bearer ${TOKEN}" \
        -H "Content-Type: application/json" \
        -d "[{\"id\": \"${ROLE_ID}\", \"name\": \"${ROLE}\"}]"
    else
      echo "  ⚠️  Rôle '${ROLE}' non trouvé dans Keycloak — utilisateur créé sans rôle."
    fi
  fi
  echo ""
}

echo "=== 3. Création des utilisateurs SGAO ==="

# Coordinateurs
create_user "fatimazahrakasmi2003@gmail.com" "Fatima Zahra" "Kasmi" "COORDINATEUR"
create_user "coordinateur2@cid.ma"           "Coordinateur"  "2"      "COORDINATEUR"
create_user "coordinateur3@gmail.com"        "Coordinateur"  "3"      "COORDINATEUR"

# Décisionnaire Stratégique
create_user "fzkas2026@gmail.com"  "Décisionnaire" "Stratégique" "DECISIONNAIRE"

# Évaluateurs
create_user "fzkas2006@gmail.com"    "Evaluateur" "1" "EVALUATEUR_OPP"
create_user "fzkasmi@insea.ac.ma"    "Evaluateur" "2" "EVALUATEUR_OPP"

# Responsables Offre
create_user "kasmifz397@gmail.com" "Responsable" "Offre1" "RESP_OFFRE"
create_user "kasfati7@gmail.com"   "Responsable" "Offre2" "RESP_OFFRE"

# Validateur Budget
create_user "dts@cid.ma" "Validateur" "Budget" "VALIDATEUR_BUDGET"

# Veilleur Opportunité
create_user "veilleur@gmail.com" "Veilleur" "Opportunité" "VEILLEUR_OPP"

echo "=== ✅ Création terminée ==="
echo "Mot de passe uniforme : ${PASSWORD}"
