#!/usr/bin/env bash
# =============================================================================
#  SGAO — Script de copie des addons dans le pod Odoo K8s existant
#  Usage : bash k8s/deploy_addons.sh [namespace] [pod_name] [db_name]
# =============================================================================
set -e

# ── Configuration (peut être passée en arguments ou modifiée ici) ─────────────
NAMESPACE="${1:-default}"
POD_NAME="${2:-}"          # À renseigner : nom exact du pod Odoo
DB_NAME="${3:-}"           # À renseigner : nom de la base Odoo

ADDONS_LOCAL_PATH="odoo/addons"
ADDONS_REMOTE_PATH="/mnt/extra-addons"

# Couleurs
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

echo -e "${CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo -e "${CYAN}  SGAO — Déploiement Addons → Odoo K8s Existant    ${NC}"
echo -e "${CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"

# ── Vérifications préalables ──────────────────────────────────────────────────

if [ -z "$POD_NAME" ]; then
    echo -e "${RED}❌ ERREUR : Nom du pod non spécifié.${NC}"
    echo -e "   Usage: bash k8s/deploy_addons.sh <namespace> <pod_name> <db_name>"
    echo ""
    echo -e "${YELLOW}   Pods disponibles dans le namespace '$NAMESPACE' :${NC}"
    kubectl get pods -n "$NAMESPACE"
    exit 1
fi

if [ -z "$DB_NAME" ]; then
    echo -e "${YELLOW}⚠️  AVERTISSEMENT : Nom de base de données non spécifié.${NC}"
    echo -e "   L'installation des modules via CLI sera ignorée."
    echo -e "   Installez manuellement via l'interface Odoo Web."
    SKIP_INSTALL=true
fi

# ── Vérifier que le pod est Running ──────────────────────────────────────────
echo -e "\n${CYAN}[1/5]${NC} Vérification du pod '$POD_NAME'..."
POD_STATUS=$(kubectl get pod "$POD_NAME" -n "$NAMESPACE" --no-headers -o custom-columns=STATUS:.status.phase 2>/dev/null || echo "NotFound")

if [ "$POD_STATUS" != "Running" ]; then
    echo -e "${RED}❌ Le pod '$POD_NAME' n'est pas en état Running (état : $POD_STATUS)${NC}"
    exit 1
fi
echo -e "${GREEN}   ✓ Pod Running${NC}"

# ── Vérifier les dépendances Python ──────────────────────────────────────────
echo -e "\n${CYAN}[2/5]${NC} Vérification des dépendances Python..."

JOSE_OK=$(kubectl exec -n "$NAMESPACE" "$POD_NAME" -- python3 -c "import jose; print('ok')" 2>/dev/null || echo "missing")
OPENAI_OK=$(kubectl exec -n "$NAMESPACE" "$POD_NAME" -- python3 -c "import openai; print('ok')" 2>/dev/null || echo "missing")

if [ "$JOSE_OK" != "ok" ]; then
    echo -e "${YELLOW}   ⚠️  python-jose manquant — installation en cours...${NC}"
    kubectl exec -n "$NAMESPACE" "$POD_NAME" -- pip install "python-jose[cryptography]" --quiet
    echo -e "${GREEN}   ✓ python-jose installé${NC}"
else
    echo -e "${GREEN}   ✓ python-jose déjà présent${NC}"
fi

if [ "$OPENAI_OK" != "ok" ]; then
    echo -e "${YELLOW}   ⚠️  openai manquant — installation en cours...${NC}"
    kubectl exec -n "$NAMESPACE" "$POD_NAME" -- pip install "openai>=1.0.0" --quiet
    echo -e "${GREEN}   ✓ openai installé${NC}"
else
    echo -e "${GREEN}   ✓ openai déjà présent${NC}"
fi

# ── Copier les addons ─────────────────────────────────────────────────────────
echo -e "\n${CYAN}[3/5]${NC} Copie des addons SGAO vers le pod..."

ADDONS=(
    "auth_oidc"
    "sgao_auth"
    "sgao_base"
    "sgao_opportunite"
    "sgao_fiche_dao"
    "sgao_chatbot"
    "sgao_veille_ia"
    "sgao_frontend"
)

for ADDON in "${ADDONS[@]}"; do
    LOCAL="${ADDONS_LOCAL_PATH}/${ADDON}"
    REMOTE="${NAMESPACE}/${POD_NAME}:${ADDONS_REMOTE_PATH}/${ADDON}"
    
    if [ ! -d "$LOCAL" ]; then
        echo -e "${RED}   ❌ Dossier non trouvé : $LOCAL${NC}"
        continue
    fi
    
    echo -ne "   📦 Copie de ${ADDON}..."
    kubectl cp "$LOCAL" "$REMOTE" 2>/dev/null
    echo -e "${GREEN} ✓${NC}"
done

# ── Vérification de la copie ──────────────────────────────────────────────────
echo -e "\n${CYAN}[4/5]${NC} Vérification des addons copiés..."
REMOTE_ADDONS=$(kubectl exec -n "$NAMESPACE" "$POD_NAME" -- ls "$ADDONS_REMOTE_PATH" 2>/dev/null)

for ADDON in "${ADDONS[@]}"; do
    if echo "$REMOTE_ADDONS" | grep -q "^${ADDON}$"; then
        echo -e "${GREEN}   ✓ ${ADDON}${NC}"
    else
        echo -e "${RED}   ❌ ${ADDON} — non trouvé dans le pod${NC}"
    fi
done

# ── Installer les modules ─────────────────────────────────────────────────────
echo -e "\n${CYAN}[5/5]${NC} Installation des modules Odoo..."

if [ "$SKIP_INSTALL" = "true" ]; then
    echo -e "${YELLOW}   ⚠️  Installation ignorée (DB_NAME non fourni).${NC}"
    echo -e "   Installez manuellement via :"
    echo -e "   ${CYAN}Odoo → Paramètres → Mode développeur → Applications → Mettre à jour la liste${NC}"
else
    echo -e "   Lancement de l'installation sur la base '$DB_NAME'..."
    kubectl exec -n "$NAMESPACE" "$POD_NAME" -- odoo \
        -d "$DB_NAME" \
        --update=auth_oidc,sgao_base,sgao_auth,sgao_opportunite,sgao_fiche_dao,sgao_chatbot,sgao_veille_ia,sgao_frontend \
        --stop-after-init \
        --no-http \
        2>&1 | tail -20
    echo -e "${GREEN}   ✓ Installation terminée${NC}"
fi

echo ""
echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo -e "${GREEN}  ✅ Déploiement SGAO terminé !                     ${NC}"
echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo ""
echo -e "  Consultez les logs : ${CYAN}kubectl logs -f $POD_NAME -n $NAMESPACE${NC}"
