# 📦 Demande d'Installation — Modules SGAO sur Odoo 19
**Destinataire :** Administrateur Kubernetes / Responsable instance Odoo 19  
**Expéditeur :** Équipe CID Développement  
**Date :** Juillet 2026  

---

## 1. Contexte

Le projet **SGAO** (Système de Gestion des Appels d'Offres) est une application métier développée sur mesure pour la société **CID**. Il s'agit d'un ensemble de **8 modules Odoo personnalisés** (addons) à installer sur l'instance Odoo 19 existante dans le cluster Kubernetes.

Ces modules ajoutent les fonctionnalités suivantes à Odoo :
- Gestion complète du cycle de vie des Appels d'Offres (workflow multi-rôles)
- Veille automatique sur le Portail National des Marchés Publics marocains
- Chatbot IA d'analyse de documents (RC/CPS) basé sur un LLM (Gemini/OpenAI)
- Interfaces utilisateur OWL dédiées par type d'acteur
- Authentification SSO via Keycloak (OpenID Connect)

---

## 2. Liste des Modules à Installer

Les 8 modules sont fournis dans le dossier `odoo/addons/` du projet.  
Ils doivent être copiés dans le dossier `extra-addons` de l'instance Odoo.

| # | Nom du dossier | Nom dans Odoo | Description |
|---|---|---|---|
| 1 | `auth_oidc` | Authentication OpenID Connect | Authentification SSO via OpenID Connect (module OCA) |
| 2 | `sgao_auth` | SGAO Auth — SSO Keycloak | Synchronisation Keycloak ↔ Odoo, mapping rôles |
| 3 | `sgao_base` | SGAO Base — Fondations | Modèles métier, groupes de sécurité, règles d'accès |
| 4 | `sgao_opportunite` | SGAO Opportunité | Machine d'états du cycle de vie AO (RG01→RG08) |
| 5 | `sgao_fiche_dao` | SGAO Fiche Analyse DAO | Fiches d'analyse, signatures électroniques, PDF |
| 6 | `sgao_chatbot` | SGAO Chatbot — LLM sur DAO | Chatbot RAG (IA) sur documents RC/CPS |
| 7 | `sgao_veille_ia` | SGAO Veille IA | Veille automatique Portail AO + Maroc Business |
| 8 | `sgao_frontend` | SGAO Frontend | Interfaces OWL dédiées par acteur |

> ⚠️ **L'ordre d'installation est obligatoire** (chaîne de dépendances).  
> Installer dans l'ordre du tableau ci-dessus, de 1 à 8.

---

## 3. Dépendances à Installer

### 3.1 Dépendances Système (apt)

Ces packages système doivent être présents dans le conteneur Odoo :

| Package | Pourquoi obligatoire |
|---|---|
| `poppler-utils` | Requis par `pdf2image` pour convertir les PDFs en images (OCR) |
| `tesseract-ocr` | Moteur OCR pour lire les PDFs scannés (Documents RC/CPS) |
| `tesseract-ocr-fra` | Pack langue **française** pour Tesseract |
| `tesseract-ocr-ara` | Pack langue **arabe** pour Tesseract |

**Vérification dans le pod :**
```bash
kubectl exec -n <namespace> <pod-odoo> -- tesseract --version
kubectl exec -n <namespace> <pod-odoo> -- pdfinfo --version
```

**Installation si absent :**
```bash
kubectl exec -n <namespace> <pod-odoo> -- bash -c "
  apt-get update && apt-get install -y --no-install-recommends \
    poppler-utils \
    tesseract-ocr \
    tesseract-ocr-fra \
    tesseract-ocr-ara \
  && rm -rf /var/lib/apt/lists/*
"
```

> 💡 **Recommandation :** Intégrer ces packages dans une image Docker custom basée sur `odoo:19` pour qu'ils soient permanents. Un `Dockerfile` prêt à l'emploi est fourni dans `k8s/Dockerfile`.

---

### 3.2 Dépendances Python (pip)

Ces 5 packages Python doivent être installés dans l'environnement Python du conteneur Odoo :

| Package Python | Version minimale | Obligatoire pour |
|---|---|---|
| `python-jose[cryptography]` | ≥ 3.3.0 | Module `auth_oidc` — décodage des tokens JWT Keycloak |
| `openai` | ≥ 1.0.0 | Module `sgao_chatbot` — appels API OpenAI GPT-4o |
| `pdfminer.six` | ≥ 20221105 | Module `sgao_chatbot` — extraction texte des PDFs RC/CPS |
| `pdf2image` | ≥ 1.16.0 | Module `sgao_chatbot` — conversion PDF→image pour OCR |
| `pytesseract` | ≥ 0.3.10 | Module `sgao_chatbot` — OCR sur PDFs scannés |

> ℹ️ Les packages suivants sont **déjà dans `odoo:19`** et ne nécessitent pas d'installation :  
> `requests`, `lxml`, `cryptography`, `Pillow`, `psycopg2`, `beautifulsoup4`

**Installation dans le pod :**
```bash
kubectl exec -n <namespace> <pod-odoo> -- pip install \
  "python-jose[cryptography]>=3.3.0" \
  "openai>=1.0.0" \
  "pdfminer.six>=20221105" \
  "pdf2image>=1.16.0" \
  "pytesseract>=0.3.10"
```

**Vérification :**
```bash
kubectl exec -n <namespace> <pod-odoo> -- python3 -c "
import jose; print('✓ python-jose', jose.__version__)
import openai; print('✓ openai', openai.__version__)
from pdfminer.high_level import extract_text; print('✓ pdfminer OK')
from pdf2image import convert_from_bytes; print('✓ pdf2image OK')
import pytesseract; print('✓ pytesseract OK')
"
```

---

## 4. Variables d'Environnement à Configurer

Ces variables d'environnement doivent être ajoutées au **Deployment Kubernetes** du pod Odoo :

| Variable | Valeur | Obligatoire | Description |
|---|---|---|---|
| `GEMINI_API_KEY` | `AIzaSy...` | ⭐ Recommandé | Clé API Google Gemini 2.5 Flash (chatbot IA prioritaire) |
| `OPENAI_API_KEY` | `sk-...` | Optionnel | Clé API OpenAI (fallback si Gemini non configuré) |
| `KEYCLOAK_URL` | `http://keycloak:8080` | Optionnel | URL interne Keycloak (si SSO activé) |
| `KEYCLOAK_REALM` | `sgao` | Optionnel | Nom du realm Keycloak |
| `KEYCLOAK_CLIENT` | `sgao-odoo` | Optionnel | Client ID Keycloak |
| `KEYCLOAK_SECRET` | `...` | Optionnel | Secret client Keycloak |
| `SGAO_SCRAPE_API_BASE` | `http://<ip>:7842` | Optionnel | URL du service de scraping veille AO |

> 💡 Les variables peuvent être stockées dans un **Secret Kubernetes** :
> ```bash
> kubectl create secret generic sgao-secrets \
>   --namespace=<namespace> \
>   --from-literal=gemini-api-key="VOTRE_CLE_GEMINI" \
>   --from-literal=openai-api-key="VOTRE_CLE_OPENAI" \
>   --from-literal=keycloak-secret="VOTRE_SECRET"
> ```

---

## 5. Configuration `odoo.conf`

Vérifier que le fichier `odoo.conf` du pod contient bien le chemin vers les addons personnalisés :

```ini
addons_path = /usr/lib/python3/dist-packages/odoo/addons,/mnt/extra-addons
```

Et activer le mode proxy si Odoo est derrière un Ingress/Nginx :
```ini
proxy_mode = True
```

---

## 6. Copier les Modules dans le Pod

Une fois les dépendances installées, copier les modules depuis le dossier `odoo/addons/` du projet :

```bash
# Se placer dans le répertoire racine du projet SGAO
# Remplacer <namespace> et <pod-odoo> par les valeurs réelles

kubectl cp odoo/addons/auth_oidc        <namespace>/<pod-odoo>:/mnt/extra-addons/auth_oidc
kubectl cp odoo/addons/sgao_auth        <namespace>/<pod-odoo>:/mnt/extra-addons/sgao_auth
kubectl cp odoo/addons/sgao_base        <namespace>/<pod-odoo>:/mnt/extra-addons/sgao_base
kubectl cp odoo/addons/sgao_opportunite <namespace>/<pod-odoo>:/mnt/extra-addons/sgao_opportunite
kubectl cp odoo/addons/sgao_fiche_dao   <namespace>/<pod-odoo>:/mnt/extra-addons/sgao_fiche_dao
kubectl cp odoo/addons/sgao_chatbot     <namespace>/<pod-odoo>:/mnt/extra-addons/sgao_chatbot
kubectl cp odoo/addons/sgao_veille_ia   <namespace>/<pod-odoo>:/mnt/extra-addons/sgao_veille_ia
kubectl cp odoo/addons/sgao_frontend    <namespace>/<pod-odoo>:/mnt/extra-addons/sgao_frontend
```

**Vérification :**
```bash
kubectl exec -n <namespace> <pod-odoo> -- ls /mnt/extra-addons/
# Résultat attendu :
# auth_oidc  sgao_auth  sgao_base  sgao_chatbot
# sgao_fiche_dao  sgao_frontend  sgao_opportunite  sgao_veille_ia
```

---

## 7. Installer les Modules dans Odoo

### Option A — Via l'interface web Odoo (la plus simple)

1. Se connecter à Odoo en tant qu'**administrateur**
2. Aller dans **Paramètres → Activer le mode développeur**
3. Aller dans **Applications → Mettre à jour la liste des applications**
4. Installer les modules dans cet ordre :

```
1. Authentication OpenID Connect
2. SGAO Base — Fondations
3. SGAO Auth — SSO Keycloak
4. SGAO Opportunité — Machine d'états & Wizards
5. SGAO Fiche Analyse DAO — Signatures & PDF
6. SGAO Chatbot — LLM sur DAO (RAG)
7. SGAO Veille IA — Portail AO & Maroc Business
8. SGAO Frontend — Interfaces OWL par acteur
```

### Option B — Via ligne de commande (kubectl exec)

```bash
# Remplacer <namespace>, <pod-odoo> et <nom-base-odoo>
kubectl exec -n <namespace> <pod-odoo> -- odoo \
  -d <nom-base-odoo> \
  --update=auth_oidc,sgao_base,sgao_auth,sgao_opportunite,sgao_fiche_dao,sgao_chatbot,sgao_veille_ia,sgao_frontend \
  --stop-after-init \
  --no-http
```

---

## 8. Solution Recommandée (Image Docker Custom)

> [!TIP]
> Pour une installation **permanente et reproductible**, la solution idéale est de construire une image Docker custom basée sur `odoo:19` avec toutes les dépendances intégrées.
>
> Le `Dockerfile` complet est fourni dans `k8s/Dockerfile`.
>
> ```bash
> # Depuis la racine du projet
> docker build -t sgao-odoo:19 -f k8s/Dockerfile .
> docker push <votre-registry>/sgao-odoo:19
> ```
>
> Ensuite, mettre à jour l'image dans le Deployment Kubernetes existant :
> ```bash
> kubectl set image deployment/<nom-deployment> \
>   odoo=<votre-registry>/sgao-odoo:19 \
>   -n <namespace>
> ```

---

## 9. Vérification Finale

```bash
# Voir les logs du démarrage Odoo (rechercher erreurs SGAO)
kubectl logs -f <pod-odoo> -n <namespace> | grep -E "(sgao|ERROR|modules)"

# Vérifier l'accès à l'application
curl -I http://<url-odoo>/web
```

---

## 10. Contacts

Pour toute question technique sur les modules SGAO :  
📧 **Équipe CID Développement** — www.cid.ma

---

## Récapitulatif Rapide

```
✅ Copier les 8 dossiers de odoo/addons/ → /mnt/extra-addons/ dans le pod
✅ pip install : python-jose openai pdfminer.six pdf2image pytesseract
✅ apt install : poppler-utils tesseract-ocr tesseract-ocr-fra tesseract-ocr-ara
✅ Ajouter la variable GEMINI_API_KEY dans le Deployment (pour le chatbot IA)
✅ Installer les modules via l'interface Odoo dans l'ordre indiqué
```
