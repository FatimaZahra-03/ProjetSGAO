#!/usr/bin/env bash
# =============================================================================
# deploy.sh — Script de déploiement SGAO sur Kubernetes
# =============================================================================
# Usage :
#   ./deploy.sh [--registry <REGISTRY>] [--tag <TAG>] [--skip-build] [--skip-pipeline]
#
# Exemples :
#   ./deploy.sh --registry ghcr.io/mon-org --tag v1.0.0
#   ./deploy.sh --skip-build   (si les images sont déjà dans le registry)
#   ./deploy.sh --skip-pipeline (pour ne pas déployer le pipeline externe)
# =============================================================================

set -euo pipefail

# ── Valeurs par défaut ────────────────────────────────────────────────────────
REGISTRY="${REGISTRY:-docker.io/votre-username}"
TAG="${TAG:-latest}"
SKIP_BUILD=false
SKIP_PIPELINE=false
NAMESPACE="sgao"

# ── Parser les arguments ──────────────────────────────────────────────────────
while [[ $# -gt 0 ]]; do
  case "$1" in
    --registry) REGISTRY="$2"; shift 2 ;;
    --tag)      TAG="$2";      shift 2 ;;
    --skip-build) SKIP_BUILD=true; shift ;;
    --skip-pipeline) SKIP_PIPELINE=true; shift ;;
    *) echo "Argument inconnu: $1"; exit 1 ;;
  esac
done

ODOO_IMAGE="${REGISTRY}/sgao-odoo:${TAG}"
PIPELINE_IMAGE="${REGISTRY}/sgao-pipeline:${TAG}"

echo "╔══════════════════════════════════════════════════════════╗"
echo "║         Déploiement SGAO sur Kubernetes                  ║"
echo "╠══════════════════════════════════════════════════════════╣"
echo "║  Registry : ${REGISTRY}"
echo "║  Tag      : ${TAG}"
echo "║  Namespace: ${NAMESPACE}"
echo "║  Pipeline : $( [ "$SKIP_PIPELINE" = true ] && echo "Ignoré" || echo "Activé" )"
echo "╚══════════════════════════════════════════════════════════╝"

# ─── ÉTAPE 1 : Build et Push des images Docker ───────────────────────────────
if [ "$SKIP_BUILD" = false ]; then
  echo ""
  echo "▶ [1/7] Build image Odoo..."
  docker build -t "${ODOO_IMAGE}" ./odoo
  docker push "${ODOO_IMAGE}"

  if [ "$SKIP_PIPELINE" = false ]; then
    echo "▶ [1/7] Build image Pipeline externe..."
    docker build -t "${PIPELINE_IMAGE}" ./external_pipeline
    docker push "${PIPELINE_IMAGE}"
  else
    echo "▶ [1/7] Build image Pipeline externe ignoré (--skip-pipeline)."
  fi

  echo "✅ Images construites et poussées."
else
  echo "▶ [1/7] Build ignoré (--skip-build)."
fi

# ─── ÉTAPE 2 : Mettre à jour les références d'image dans les manifests ───────
echo ""
echo "▶ [2/7] Mise à jour des références d'images..."
sed -i "s|votre-registry/sgao-odoo:latest|${ODOO_IMAGE}|g" k8s/06-odoo.yaml
if [ "$SKIP_PIPELINE" = false ]; then
  sed -i "s|votre-registry/sgao-pipeline:latest|${PIPELINE_IMAGE}|g" k8s/05-pipeline-app.yaml
fi
sed -i "s|value: \"[a-z]*\" # MODIFIED BY DEPLOY.SH|value: \"${SKIP_PIPELINE}\" # MODIFIED BY DEPLOY.SH|g" k8s/06-odoo.yaml
echo "✅ Manifests mis à jour."

# ─── ÉTAPE 3 : Namespace ─────────────────────────────────────────────────────
echo ""
echo "▶ [3/7] Création du namespace..."
kubectl apply -f k8s/00-namespace.yaml

# ─── ÉTAPE 4 : Secrets ───────────────────────────────────────────────────────
echo ""
echo "▶ [4/7] Application des secrets..."
echo "⚠️  ATTENTION : Modifier k8s/01-secrets.yaml avec vos vraies valeurs avant!"
kubectl apply -f k8s/01-secrets.yaml

# ─── ÉTAPE 5 : ConfigMaps ────────────────────────────────────────────────────
echo ""
echo "▶ [5/7] Création des ConfigMaps..."
kubectl apply -f k8s/02-configmap-odoo.yaml
kubectl apply -f k8s/02-configmap-nginx.yaml

# ConfigMap Keycloak realm (depuis le fichier JSON du projet)
kubectl create configmap keycloak-realm \
  --from-file=realm-sgao.json=infra/keycloak/realm-sgao.json \
  -n "${NAMESPACE}" \
  --dry-run=client -o yaml | kubectl apply -f -

# ConfigMap Nginx HTML (demo_login.html)
kubectl create configmap nginx-html \
  --from-file=demo_login.html=infra/keycloak/demo_login.html \
  -n "${NAMESPACE}" \
  --dry-run=client -o yaml | kubectl apply -f -

echo "✅ ConfigMaps créés."

# ─── ÉTAPE 6 : PostgreSQL ────────────────────────────────────────────────────
echo ""
echo "▶ [6/7] Déploiement de PostgreSQL..."
kubectl apply -f k8s/03-postgres.yaml
echo "  Attente que PostgreSQL soit prêt..."
kubectl wait --for=condition=ready pod -l app=postgres \
  -n "${NAMESPACE}" --timeout=180s
echo "✅ PostgreSQL est prêt."

# ─── ÉTAPE 7 : Tous les services applicatifs ─────────────────────────────────
echo ""
echo "▶ [7/7] Déploiement de Keycloak, Pipeline, Odoo, Nginx..."
kubectl apply -f k8s/04-keycloak.yaml
kubectl apply -f k8s/05-pipeline-pvc.yaml
if [ "$SKIP_PIPELINE" = false ]; then
  kubectl apply -f k8s/05-pipeline-app.yaml
fi
kubectl apply -f k8s/06-odoo.yaml
kubectl apply -f k8s/07-nginx.yaml

# ─── Attente et vérification ─────────────────────────────────────────────────
echo ""
echo "⏳ Attente que tous les pods soient prêts (timeout: 5min)..."
kubectl wait --for=condition=ready pod -l app=keycloak \
  -n "${NAMESPACE}" --timeout=300s || echo "⚠️ Keycloak timeout - vérifier les logs"
if [ "$SKIP_PIPELINE" = false ]; then
  kubectl wait --for=condition=ready pod -l app=scrape-api \
    -n "${NAMESPACE}" --timeout=180s || echo "⚠️ Pipeline timeout - vérifier les logs"
fi
kubectl wait --for=condition=ready pod -l app=odoo \
  -n "${NAMESPACE}" --timeout=300s || echo "⚠️ Odoo timeout - vérifier les logs"

echo ""
echo "╔══════════════════════════════════════════════════════════╗"
echo "║          Déploiement terminé !                           ║"
echo "╚══════════════════════════════════════════════════════════╝"
echo ""
echo "📋 État des pods :"
kubectl get pods -n "${NAMESPACE}"
echo ""
echo "🌐 Services :"
kubectl get services -n "${NAMESPACE}"
echo ""
echo "📍 Pour accéder à l'application :"
echo "   - Minikube  : minikube tunnel  →  http://localhost"
echo "   - NodePort  : kubectl get svc nginx -n sgao"
echo "   - Cloud     : Récupérer l'EXTERNAL-IP du service nginx"
