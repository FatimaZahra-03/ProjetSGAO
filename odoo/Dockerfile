# ─── Image de base Odoo 19 officielle ────────────────────────────────────────
FROM odoo:19

USER root

# ── Dépendances système supplémentaires ──────────────────────────────────────
RUN apt-get update && apt-get install -y --no-install-recommends \
    netcat-openbsd \
    curl \
    && rm -rf /var/lib/apt/lists/*

# ── Dépendances Python SGAO ───────────────────────────────────────────────────
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# ── Configuration Odoo ────────────────────────────────────────────────────────
COPY config/odoo.conf /etc/odoo/odoo.conf

# ── Addons SGAO (baked dans l'image) ─────────────────────────────────────────
COPY addons/ /mnt/extra-addons/

# ── auth_oidc addon (si présent dans addons/) ─────────────────────────────────
RUN chown -R odoo:odoo /mnt/extra-addons

USER odoo

EXPOSE 8069 8072
