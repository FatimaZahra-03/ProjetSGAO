# Guide de Déploiement SGAO → Kubernetes
## (Instance Odoo 19 existante)

---

## Vue d'ensemble

L'approche choisie est de **construire une image Docker custom** contenant :
- ✅ Odoo 19 (base officielle)
- ✅ Toutes les dépendances système (Tesseract OCR, Poppler)
- ✅ Toutes les dépendances Python SGAO (python-jose, openai, pdfminer, etc.)
- ✅ Les 8 modules SGAO pré-copiés dans `/mnt/extra-addons/`

Cette image est ensuite poussée dans votre registry et référencée dans le Deployment K8s existant.

---

## Contenu du dossier `k8s/`

```
k8s/
├── Dockerfile              ← Image Docker complète (TOUT est dedans)
├── requirements-sgao.txt   ← Dépendances Python avec commentaires d'origine
├── odoo-k8s.conf           ← Configuration Odoo adaptée K8s
├── .dockerignore           ← Fichiers exclus du contexte de build
├── sgao-secrets.yaml.template ← Template Secret K8s (API Keys)
├── env-patch.yaml          ← Patch variables d'env pour Deployment existant
└── README.md               ← Ce fichier
```

---

## Dépendances installées dans l'image

### Dépendances système (apt) — Étape 1 du Dockerfile

| Package système | Pourquoi |
|---|---|
| `netcat-openbsd` | Healthcheck réseau (entrypoint Odoo) |
| `curl`, `wget` | Appels HTTP dans scripts |
| `poppler-utils` | Requis par `pdf2image` pour convertir PDF→images |
| `tesseract-ocr` | Moteur OCR pour les PDFs scannés |
| `tesseract-ocr-fra` | Pack langue française pour l'OCR |
| `tesseract-ocr-ara` | Pack langue arabe pour l'OCR |
| `libjpeg-dev`, `zlib1g-dev`, `libpng-dev` | Libs images pour Pillow/pdf2image |
| `libssl-dev` | Cryptographie pour python-jose |

### Dépendances Python (pip) — Étape 2 du Dockerfile

| Package Python | Version | Module SGAO | Usage |
|---|---|---|---|
| `python-jose[cryptography]` | ≥ 3.3.0 | `auth_oidc` | Décodage JWT tokens Keycloak |
| `openai` | ≥ 1.0.0 | `sgao_chatbot` | Chatbot LLM (fallback GPT-4o) |
| `pdfminer.six` | ≥ 20221105 | `sgao_chatbot` | Extraction texte PDFs RC/CPS |
| `pdf2image` | ≥ 1.16.0 | `sgao_chatbot` | Conversion PDF→image pour OCR |
| `pytesseract` | ≥ 0.3.10 | `sgao_chatbot` | OCR sur PDFs scannés (fra+ara) |

### Déjà présentes dans `odoo:19` (pas besoin de réinstaller)

| Package | Usage dans SGAO |
|---|---|
| `requests` | `auth_oidc` — appels HTTP JWKS/token Keycloak |
| `lxml` | Parsing XML, vues Odoo |
| `cryptography` | Base de `python-jose` |
| `Pillow` | Traitement images (logo, PDF) |
| `psycopg2` | Connecteur PostgreSQL |

---

## Étapes de déploiement

### Étape 1 — Construire l'image Docker

Se placer à la **racine du projet** (pas dans k8s/) :

```powershell
# Windows PowerShell
cd "d:\hp\Nouveau dossier\ProjetSGAO"

docker build -t sgao-odoo:19 -f k8s/Dockerfile .
```

```bash
# Linux / Mac
cd /path/to/ProjetSGAO
docker build -t sgao-odoo:19 -f k8s/Dockerfile .
```

> Le build prend environ **5-10 minutes** (Tesseract + dépendances sont lourds).
> Les couches sont mises en cache — les rebuilds suivants sont beaucoup plus rapides.

---

### Étape 2 — Pousser l'image dans votre Registry

```bash
# Remplacer <votre-registry> par votre registry réel
# Exemples :
#   Docker Hub        : monentreprise/sgao-odoo:19
#   GitLab Registry   : registry.gitlab.com/mongroupe/sgao/sgao-odoo:19
#   Harbor privé      : harbor.cid.ma/sgao/sgao-odoo:19

docker tag sgao-odoo:19 <votre-registry>/sgao-odoo:19
docker push <votre-registry>/sgao-odoo:19
```

---

### Étape 3 — Créer le Secret K8s (API Keys)

```bash
kubectl create secret generic sgao-secrets \
  --namespace=<votre-namespace> \
  --from-literal=gemini-api-key="VOTRE_CLE_GEMINI" \
  --from-literal=openai-api-key="VOTRE_CLE_OPENAI" \
  --from-literal=keycloak-secret="VOTRE_SECRET_KEYCLOAK"
```

---

### Étape 4 — Mettre à jour le Deployment Odoo existant

#### Option A — Mettre à jour l'image du Deployment existant

```bash
# Mettre à jour l'image du conteneur Odoo avec la nouvelle image SGAO
kubectl set image deployment/<nom-deployment-odoo> \
  odoo=<votre-registry>/sgao-odoo:19 \
  --namespace=<votre-namespace>

# Ajouter les variables d'environnement SGAO
kubectl patch deployment/<nom-deployment-odoo> \
  --namespace=<votre-namespace> \
  --patch-file k8s/env-patch.yaml
```

#### Option B — Vérifier le rollout

```bash
kubectl rollout status deployment/<nom-deployment-odoo> -n <votre-namespace>
kubectl logs -f deployment/<nom-deployment-odoo> -n <votre-namespace>
```

---

### Étape 5 — Installer les modules dans Odoo

Une fois le pod redémarré avec la nouvelle image :

#### Via l'interface Web (recommandé)

1. Connectez-vous à Odoo en tant qu'**administrateur**
2. **Paramètres → Activer le mode développeur** (Debug)
3. **Applications → Mettre à jour la liste des applications**
4. Rechercher et installer dans cet ordre :

```
1. Authentication OpenID Connect  (auth_oidc)
2. SGAO Base — Fondations         (sgao_base)
3. SGAO Auth — SSO Keycloak       (sgao_auth)
4. SGAO Opportunité               (sgao_opportunite)
5. SGAO Fiche Analyse DAO         (sgao_fiche_dao)
6. SGAO Chatbot — LLM sur DAO     (sgao_chatbot)
7. SGAO Veille IA                 (sgao_veille_ia)
8. SGAO Frontend                  (sgao_frontend)   ← En dernier
```

#### Via CLI kubectl exec

```bash
POD=$(kubectl get pod -n <namespace> -l app=odoo -o jsonpath='{.items[0].metadata.name}')

kubectl exec -n <namespace> $POD -- odoo \
  -d <nom-base-odoo> \
  --update=auth_oidc,sgao_base,sgao_auth,sgao_opportunite,sgao_fiche_dao,sgao_chatbot,sgao_veille_ia,sgao_frontend \
  --stop-after-init \
  --no-http
```

---

## Vérification

```bash
# Vérifier que le pod est Running
kubectl get pods -n <namespace>

# Suivre les logs en temps réel
kubectl logs -f deployment/<nom-deployment> -n <namespace>

# Chercher les erreurs liées aux modules SGAO
kubectl logs deployment/<nom-deployment> -n <namespace> | grep -E "(sgao|ERROR|Cannot find)"
```

---

## Structure de l'image finale

```
/
├── etc/odoo/odoo.conf              ← Configuration Odoo K8s
├── mnt/extra-addons/               ← Tous les modules SGAO
│   ├── auth_oidc/
│   ├── sgao_auth/
│   ├── sgao_base/
│   ├── sgao_opportunite/
│   ├── sgao_fiche_dao/
│   ├── sgao_chatbot/
│   ├── sgao_veille_ia/
│   └── sgao_frontend/
└── app/external_pipeline/
    └── chatbot_indexes/            ← Index RAG persistés (monter sur PVC)
```
