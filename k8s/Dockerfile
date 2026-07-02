# ═══════════════════════════════════════════════════════════════════════════════
#  SGAO — Dockerfile de production pour déploiement Kubernetes
#  Base : Odoo 19 officielle
#  Ce Dockerfile installe TOUTES les dépendances système et Python
#  nécessaires aux 8 modules SGAO, et copie les addons dans l'image.
#
#  Build :
#    docker build -t sgao-odoo:19 -f k8s/Dockerfile .
#
#  Push vers votre registry :
#    docker tag  sgao-odoo:19 <votre-registry>/sgao-odoo:19
#    docker push <votre-registry>/sgao-odoo:19
# ═══════════════════════════════════════════════════════════════════════════════

# ── Image de base : Odoo 19 officielle ───────────────────────────────────────
FROM odoo:19

# Passer en root pour installer les dépendances
USER root

# ═══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 1 — Dépendances système (apt)
#  Nécessaires pour :
#   - pdfminer.six  : lecture PDF texte (natif, pas de dep système)
#   - pdf2image     : conversion PDF→image pour OCR (nécessite poppler)
#   - pytesseract   : OCR sur PDFs scannés (nécessite tesseract + langues)
#   - netcat        : healthcheck réseau (entrypoint Odoo)
#   - curl          : appels HTTP dans scripts
# ═══════════════════════════════════════════════════════════════════════════════
RUN apt-get update && apt-get install -y --no-install-recommends \
    # ── Outils système de base ───────────────────────────────────────
    netcat-openbsd \
    curl \
    wget \
    # ── Poppler — requis par pdf2image pour convertir PDF en images ──
    poppler-utils \
    # ── Tesseract OCR — requis par pytesseract ───────────────────────
    tesseract-ocr \
    tesseract-ocr-fra \
    tesseract-ocr-ara \
    # ── Librairies image — requis par Pillow/pdf2image ───────────────
    libjpeg-dev \
    zlib1g-dev \
    libpng-dev \
    libfreetype6-dev \
    # ── Dépendances cryptographie — requis par python-jose ───────────
    libssl-dev \
    # ── Cleanup ──────────────────────────────────────────────────────
    && rm -rf /var/lib/apt/lists/*

# ═══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 2 — Dépendances Python (pip)
#  Installées VIA requirements.txt (voir k8s/requirements-sgao.txt)
#
#  Déjà présentes dans odoo:19 (PAS besoin de les réinstaller) :
#    requests, lxml, beautifulsoup4, cryptography, Pillow
#
#  Manquantes → à installer obligatoirement :
#    python-jose[cryptography]   : décodage JWT pour auth_oidc / SSO Keycloak
#    openai>=1.0.0               : chatbot LLM (fallback si GEMINI_API_KEY vide)
#    pdfminer.six                : extraction texte des PDF RC/CPS (RAG chatbot)
#    pdf2image                   : conversion PDF→image pour OCR (PDFs scannés)
#    pytesseract                 : OCR sur PDFs scannés (français + arabe)
# ═══════════════════════════════════════════════════════════════════════════════
COPY k8s/requirements-sgao.txt /tmp/requirements-sgao.txt
RUN pip install --no-cache-dir -r /tmp/requirements-sgao.txt

# ═══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 3 — Configuration Odoo
#  On copie la configuration adaptée K8s (variables via env, pas hardcodées)
# ═══════════════════════════════════════════════════════════════════════════════
COPY k8s/odoo-k8s.conf /etc/odoo/odoo.conf

# ═══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 4 — Addons SGAO
#  Tous les modules sont copiés dans /mnt/extra-addons/
#  Ils remplacent le dossier vide ou existant dans l'image de base.
#
#  Ordre de copie (de bas en haut dans la chaîne de dépendances) :
#    auth_oidc → sgao_auth → sgao_base → sgao_opportunite
#    → sgao_fiche_dao → sgao_chatbot → sgao_veille_ia → sgao_frontend
# ═══════════════════════════════════════════════════════════════════════════════
COPY odoo/addons/auth_oidc        /mnt/extra-addons/auth_oidc
COPY odoo/addons/sgao_auth        /mnt/extra-addons/sgao_auth
COPY odoo/addons/sgao_base        /mnt/extra-addons/sgao_base
COPY odoo/addons/sgao_opportunite /mnt/extra-addons/sgao_opportunite
COPY odoo/addons/sgao_fiche_dao   /mnt/extra-addons/sgao_fiche_dao
COPY odoo/addons/sgao_chatbot     /mnt/extra-addons/sgao_chatbot
COPY odoo/addons/sgao_veille_ia   /mnt/extra-addons/sgao_veille_ia
COPY odoo/addons/sgao_frontend    /mnt/extra-addons/sgao_frontend

# ── Droits sur les addons ─────────────────────────────────────────────────────
RUN chown -R odoo:odoo /mnt/extra-addons

# ═══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 5 — Dossier GED (chatbot index + pipeline externe)
#  Le service RAG persiste ses index dans /app/external_pipeline/chatbot_indexes/
#  Ce dossier doit exister et être accessible en écriture par l'utilisateur odoo.
# ═══════════════════════════════════════════════════════════════════════════════
RUN mkdir -p /app/external_pipeline/chatbot_indexes \
    && chown -R odoo:odoo /app/external_pipeline

# ═══════════════════════════════════════════════════════════════════════════════
#  ÉTAPE 6 — Retour à l'utilisateur Odoo (sécurité)
# ═══════════════════════════════════════════════════════════════════════════════
USER odoo

# Ports exposés :
#   8069 → HTTP Odoo principal (interface web + RPC)
#   8072 → Longpolling (live chat, notifications temps réel)
EXPOSE 8069 8072
