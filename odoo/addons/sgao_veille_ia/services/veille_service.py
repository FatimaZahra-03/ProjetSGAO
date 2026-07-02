"""
sgao_veille_ia.services.veille_service
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Service de veille intelligente — source : Portail National des Marchés Publics.

Fonctionnement :
  Le pipeline de scraping (Selenium + classification + Groq) tourne en dehors
  d'Odoo dans external_pipeline/. Ce service le déclenche via scrape_quick.py,
  puis consomme le fichier results_new_format.json qu'il produit.

  Maroc Business : stub — à implémenter quand le pipeline sera prêt.
"""
import logging
import json
import re
import os
import subprocess
import base64
from datetime import date

_logger = logging.getLogger('sgao.veille_ia')

# ─── Mots-clés domaines ───────────────────────────────────────────────────────
DOMAIN_KEYWORDS = {
    'hydraulique':    ['hydraulique', 'barrage', 'eau potable', 'aep', 'irrigation',
                       'oued', 'bassin versant', 'station pompage'],
    'assainissement': ['assainissement', 'step', 'station épuration', 'égout',
                       'eaux usées', 'réseau collecteur'],
    'infrastructure': ['route', 'autoroute', 'piste', 'voirie', 'pont',
                       'ouvrage d\'art', 'vrd', 'terrassement'],
    'batiment':       ['bâtiment', 'construction', 'génie civil', 'immeuble',
                       'réhabilitation bâtiment', 'logement'],
    'environnement':  ['environnement', 'impact', 'eie', 'étude environnementale',
                       'dépollution', 'déchets'],
    'geotechnique':   ['géotechnique', 'sol', 'topographie', 'sondage',
                       'reconnaissance géologique', 'levé topographique'],
    'si':             ['système d\'information', 'informatique', 'logiciel',
                       'application web', 'intranet', 'erp', 'sig', 'sige'],
    'energie':        ['énergie', 'solaire', 'photovoltaïque', 'renouvelable',
                       'électrique', 'efficacité énergétique'],
    'conseil':        ['audit', 'conseil', 'assistance technique', 'formation',
                       'étude stratégique', 'management'],
}

# ─── Chemins du pipeline externe ─────────────────────────────────────────────
PIPELINE_ROOT = os.environ.get(
    'SGAO_PIPELINE_ROOT',
    os.path.normpath(os.path.join(
        os.path.dirname(__file__),
        '..', '..', '..', '..', 'external_pipeline'
    ))
)

QUICK_SCRAPER_SCRIPT = os.path.join(PIPELINE_ROOT, 'scrape_quick.py')

PORTAIL_AO_SOURCE  = 'marche_public'
PORTAIL_RESULTS_FILE = os.path.join(
    PIPELINE_ROOT, 'csv_files', PORTAIL_AO_SOURCE, 'results_new_format.json'
)
PORTAIL_DOCS_DIR = os.path.join(
    PIPELINE_ROOT, 'csv_files', PORTAIL_AO_SOURCE, 'docs'
)

SCRAPE_SINGLE_SCRIPT = os.path.join(PIPELINE_ROOT, 'scrape_single.py')
SCRAPE_SINGLE_OUT    = os.path.join(PIPELINE_ROOT, 'csv_files', 'single_scrape_out')

# URL du micro-service scrape (tourne sur la machine hôte Windows)
# /sync  → scraping complet du portail (nouveau endpoint)
# /scrape, /scrape_async, /result → scraping RC/CPS d'une URL
SCRAPE_API_BASE      = os.environ.get('SGAO_SCRAPE_API_BASE', 'http://host.docker.internal:7842')
SCRAPE_API_SYNC_URL  = os.environ.get('SGAO_SCRAPE_API_SYNC_URL',  f'{SCRAPE_API_BASE}/sync')
SCRAPE_API_URL       = os.environ.get('SGAO_SCRAPE_API_URL',       f'{SCRAPE_API_BASE}/scrape')
SCRAPE_API_ASYNC_URL = os.environ.get('SGAO_SCRAPE_API_ASYNC_URL', f'{SCRAPE_API_BASE}/scrape_async')
SCRAPE_API_RESULT_URL = os.environ.get('SGAO_SCRAPE_API_RESULT_URL', f'{SCRAPE_API_BASE}/result')

# Python du venv hôte (gardé pour compatibilité, non utilisé si l'API est disponible)
VENV_PYTHON = os.environ.get(
    'SGAO_VENV_PYTHON',
    os.path.join(PIPELINE_ROOT, '..', '.venv', 'Scripts', 'python.exe')
)

# [FIX] Statuts considérés comme "déjà traités" — on ne touche plus ces entrées
#        lors d'un sync suivant, et elles n'apparaissent plus dans la grille principale.
STATUTS_TRAITES = ['supprime', 'importe', 'ignore']


class VeilleService:
    """Service de veille — utilisé par le contrôleur et les actions Odoo."""

    def __init__(self, env):
        self.env = env

    # ─────────────────────────────────────────────────────────────────
    #  POINT D'ENTRÉE PRINCIPAL
    # ─────────────────────────────────────────────────────────────────

    def run_full_sync(self, sources=None):
        """
        Lance la synchronisation depuis les sources demandées.
        Sources supportées : 'portail_ao', 'maroc_business'.
        Retourne le nombre d'entrées créées.
        """
        sources = sources or ['portail_ao']
        created = 0
        errors  = []
        for source in sources:
            try:
                if source == 'portail_ao':
                    created += self._sync_portail_ao()
                elif source == 'maroc_business':
                    created += self._sync_maroc_business()
                else:
                    _logger.warning('VeilleService: source inconnue %s (ignorée)', source)
            except Exception as e:
                _logger.error('VeilleService: erreur source %s : %s', source, e)
                errors.append(str(e))

        # Enregistrer la date de dernière sync
        try:
            self.env['sgao.config'].sudo().set_last_sync(
                source=','.join(sources),
                created=created,
            )
        except Exception as e:
            _logger.warning('VeilleService: impossible de sauver la date de sync : %s', e)

        _logger.info('VeilleService: sync terminé — %d entrée(s) créée(s)', created)
        return created, errors

    # ─────────────────────────────────────────────────────────────────
    #  PORTAIL AO
    # ─────────────────────────────────────────────────────────────────

    def _sync_portail_ao(self):
        """
        Appelle l'API Windows en mode asynchrone :
          1. POST /sync → reçoit immédiatement un job_id
          2. Poll GET /sync_result/<job_id> toutes les 10s jusqu'à done (max 15 min)
          3. Insère les offres retournées dans sgao.veille
        """
        import urllib.request
        import urllib.error
        import time as _time

        _logger.info('VeilleService: appel API sync → %s', SCRAPE_API_SYNC_URL)

        # Vérifier que l'API est disponible
        try:
            health_req = urllib.request.Request(
                SCRAPE_API_BASE + '/health',
                headers={'User-Agent': 'SGAO-Odoo/1.0'},
            )
            with urllib.request.urlopen(health_req, timeout=5) as resp:
                health = json.loads(resp.read().decode('utf-8'))
                _logger.info('VeilleService: API disponible — %s', health)
        except Exception as e:
            raise RuntimeError(
                f'Le serveur scrape_api_server.py est inaccessible ({SCRAPE_API_BASE}). '
                f'Lancez-le sur votre machine Windows avec : '
                f'python external_pipeline/scrape_api_server.py\n'
                f'Erreur : {e}'
            )

        # Lancer le job async — réponse immédiate avec job_id
        try:
            payload  = json.dumps({'limit': 5}).encode('utf-8')
            sync_req = urllib.request.Request(
                SCRAPE_API_SYNC_URL,
                data=payload,
                headers={'Content-Type': 'application/json', 'User-Agent': 'SGAO-Odoo/1.0'},
                method='POST',
            )
            with urllib.request.urlopen(sync_req, timeout=15) as resp:
                launch = json.loads(resp.read().decode('utf-8'))
        except Exception as e:
            raise RuntimeError(f'Erreur lancement sync API : {e}')

        if launch.get('status') == 'error':
            raise RuntimeError(f'API sync refusé : {launch.get("message")}')

        job_id = launch.get('job_id')
        if not job_id:
            raise RuntimeError('API n\'a pas retourné de job_id')

        _logger.info('VeilleService: job_id=%s lancé, polling résultat…', job_id)

        # Polling du résultat toutes les 10s, max 15 min
        result_url = f'{SCRAPE_API_BASE}/sync_result/{job_id}'
        deadline   = _time.time() + 900
        result     = None

        while _time.time() < deadline:
            _time.sleep(10)
            try:
                with urllib.request.urlopen(result_url, timeout=10) as r:
                    data = json.loads(r.read().decode('utf-8'))
            except Exception:
                continue

            status = data.get('status')
            if status == 'running':
                _logger.info('VeilleService: job %s en cours…', job_id)
                continue

            result = data
            _logger.info('VeilleService: job %s terminé — status=%s', job_id, status)
            break

        if not result:
            raise RuntimeError('Timeout — le scraper n\'a pas répondu en 15 minutes.')

        if result.get('status') == 'error':
            raise RuntimeError(f'Erreur scraper : {result.get("message")}')

        offers = result.get('offers', [])
        _logger.info('VeilleService: %d offre(s) reçue(s)', len(offers))

        if not offers:
            raise RuntimeError('Le scraper n\'a retourné aucune offre.')

        created = 0
        for offer in offers:
            try:
                if self._upsert_veille_entry(offer, 'portail_ao'):
                    created += 1
            except Exception as e:
                _logger.error(
                    'VeilleService: erreur création veille pour %s : %s',
                    offer.get('numeroAppelOffre', '?'), e
                )

        self._cleanup_old_supprime()
        return created

    def _load_results(self):
        """Lit results_new_format.json et retourne la liste d'offres."""
        if not os.path.isfile(PORTAIL_RESULTS_FILE) or os.path.getsize(PORTAIL_RESULTS_FILE) == 0:
            _logger.warning(
                'VeilleService: results_new_format.json introuvable ou vide (%s).',
                PORTAIL_RESULTS_FILE
            )
            return []
        try:
            with open(PORTAIL_RESULTS_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, list) else data.get('offers', [])
        except Exception as e:
            _logger.error('VeilleService: impossible de lire %s : %s', PORTAIL_RESULTS_FILE, e)
            return []

    def _upsert_veille_entry(self, offer, source):
        """
        Crée ou met à jour une entrée sgao.veille depuis une offre du pipeline.

        Le JSON produit par scrape_quick.py utilise des noms de champs mixtes :
          - Phase 1 (scraping liste) : Référence, Objet, Acheteur public, Date limite, Link, UUID
          - Phase 2 (détails)        : title, estimated_budget, deadline_date,
                                       procedure_type, activity_domains, organization,
                                       provisional_deposit, location, fileUuid
        """
        Veille = self.env['sgao.veille'].sudo()

        # ── Référence ─────────────────────────────────────────────────
        reference = (
            offer.get('reference') or
            offer.get('Référence') or
            offer.get('numeroAppelOffre') or
            ''
        )
        if not reference:
            return False

        # ── Objet ─────────────────────────────────────────────────────
        objet = (
            offer.get('title') or          # phase 2 — titre complet
            offer.get('Objet') or          # phase 1
            offer.get('objet') or
            reference
        )

        # ── Client / Acheteur ─────────────────────────────────────────
        client_info = offer.get('client') or {}
        client_name = (
            offer.get('organization') or                                      # phase 2
            offer.get('Acheteur public') or                                   # phase 1
            (client_info.get('nom') if isinstance(client_info, dict) else '') or
            ''
        )

        # ── Budget ────────────────────────────────────────────────────
        # estimated_budget est une chaîne "300 180 000,00" → convertir en float
        budget_float = 0.0
        raw_budget = (
            offer.get('estimated_budget') or
            offer.get('estimationClient') or
            ''
        )
        if raw_budget:
            try:
                budget_float = float(
                    str(raw_budget).replace(' ', '').replace('\u202f', '').replace(',', '.')
                )
            except Exception:
                budget_float = 0.0

        # ── Caution provisoire ────────────────────────────────────────
        caution_float = 0.0
        raw_caution = offer.get('provisional_deposit') or offer.get('montantCaution') or ''
        if raw_caution:
            try:
                caution_float = float(
                    str(raw_caution).replace(' ', '').replace('\u202f', '').replace(',', '.')
                )
            except Exception:
                caution_float = 0.0

        # ── Dates ─────────────────────────────────────────────────────
        # deadline_date peut être "27/07/2026 10:30" → on prend la partie date
        raw_deadline = (
            offer.get('deadline_date') or
            offer.get('dateRemise') or
            offer.get('Date limite') or
            ''
        )
        if raw_deadline:
            raw_deadline = str(raw_deadline).split(' ')[0]  # "27/07/2026 10:30" → "27/07/2026"

        date_remise      = self._parse_date(raw_deadline)
        date_publication = self._parse_date(
            offer.get('date_publication') or   # nouveau champ phase 2
            offer.get('datePublication') or
            offer.get('scraping_date') or
            offer.get('scraped_at') or
            ''
        )

        # ── Domaine ───────────────────────────────────────────────────
        # activity_domains contient la catégorie de l'AO (ex: "Travaux / Travaux hydrauliques…")
        activity_domains = offer.get('activity_domains') or ''
        domaine = self._detect_domain(objet + ' ' + activity_domains)

        # ── Lien source ───────────────────────────────────────────────
        lien = offer.get('link') or offer.get('Link') or ''

        # ── Procédure ─────────────────────────────────────────────────
        procedure_type = offer.get('procedure_type') or ''
        if 'ouvert' in procedure_type.lower():
            type_ao = 'ao_ouvert'
        elif 'restreint' in procedure_type.lower():
            type_ao = 'ao_restreint'
        elif 'gré' in procedure_type.lower():
            type_ao = 'gre_gre'
        else:
            type_ao = 'ao_ouvert'

        # ── Localisation ──────────────────────────────────────────────
        location = offer.get('location') or offer.get('pays') or 'Maroc'

        # ── UUID du dossier téléchargé ────────────────────────────────
        file_uuid = offer.get('fileUuid') or offer.get('UUID') or ''

        # ── Vérification doublon ──────────────────────────────────────
        existing = Veille.with_context(active_test=False).search([
            ('name', '=', reference),
            ('source', '=', source),
            ('statut', 'not in', STATUTS_TRAITES),
        ], limit=1)

        if existing:
            updates = {}
            if objet and objet != existing.objet_ao:
                updates['objet_ao']    = objet[:250]
                updates['description'] = objet
            if date_remise and date_remise != existing.date_remise:
                updates['date_remise'] = date_remise
            if budget_float and budget_float != existing.budget_estime_float:
                updates['budget_estime_float'] = budget_float
                updates['budget_estime']       = f"{budget_float:,.0f} MAD"
            if client_name and client_name != existing.client:
                updates['client'] = client_name
            if updates:
                existing.write(updates)
                _logger.info('VeilleService: AO mis à jour : %s', reference)
            return False

        already_treated = Veille.with_context(active_test=False).search([
            ('name', '=', reference),
            ('source', '=', source),
            ('statut', 'in', STATUTS_TRAITES),
        ], limit=1)
        if already_treated:
            _logger.debug('VeilleService: AO %s déjà traité (statut=%s)', reference, already_treated.statut)
            return False

        # ── Score ─────────────────────────────────────────────────────
        score = offer.get('classification_score')
        if score is None or not isinstance(score, (int, float)):
            score = self._score_offer({
                'name':                objet,
                'description':         objet + ' ' + activity_domains,
                'date_remise':         str(date_remise) if date_remise else None,
                'budget_estime_float': budget_float,
                'domaine':             domaine,
            })
        else:
            score = int(score)

        budget_display = f"{budget_float:,.0f} MAD" if budget_float else 'Non communiqué'

        vals = {
            'name':                reference,
            'source':              source,
            'type_ao':             type_ao,
            'domaine':             domaine or False,
            'client':              client_name,
            'pays':                location,
            'lien_source':         lien,
            'num_ao':              reference,
            'objet_ao':            objet[:250],
            'budget_estime':       budget_display,
            'budget_estime_float': budget_float,
            'caution_provisoire':  caution_float,
            'date_remise':         date_remise,
            'date_publication':    date_publication,
            'description':         objet,
            'score_pertinence':    score,
            'statut':              'nouveau',
            'active':              True,
            'is_bailleur':         False,
            'procedure':           'nationale',
            'financement':         'etat',
        }

        # ── Données extraites IA (dossier_technique, dossier_administratif…) ──
        documents = offer.get('documents', [])
        lots      = offer.get('lots', [])
        dossier_docs = offer.get('dossier_documents', [])
        if documents or lots or dossier_docs:
            try:
                vals['ai_extracted_data'] = json.dumps(
                    {'documents': documents, 'lots': lots, 'dossier': dossier_docs},
                    ensure_ascii=False
                )
            except Exception:
                pass

        veille = Veille.create(vals)

        # ── Attacher RC/CPS depuis le dossier téléchargé ─────────────
        self._attach_documents(veille, offer)

        _logger.info('VeilleService: nouvelle entrée créée : %s (score=%d)', reference, score)
        return True

    def _attach_documents(self, veille, offer):
        """
        Attache RC/CPS depuis les champs rc_b64/cps_b64 inclus dans l'offre
        par scrape_api_server.py (fichiers encodés en base64 sur la machine Windows).
        """
        ref = offer.get('Référence') or offer.get('reference') or offer.get('numeroAppelOffre', '')

        # Priorité 1 : base64 inclus directement dans l'offre par l'API Windows
        rc_b64  = offer.get('rc_b64')
        cps_b64 = offer.get('cps_b64')

        if rc_b64:
            try:
                veille._ajouter_piece_ged(
                    offer.get('rc_name', 'RC.pdf'),
                    rc_b64.encode() if isinstance(rc_b64, str) else rc_b64
                )
                _logger.info('VeilleService: RC attaché pour %s', ref)
            except Exception as e:
                _logger.warning('VeilleService: RC attach error %s : %s', ref, e)

        if cps_b64:
            try:
                veille._ajouter_piece_ged(
                    offer.get('cps_name', 'CPS.pdf'),
                    cps_b64.encode() if isinstance(cps_b64, str) else cps_b64
                )
                _logger.info('VeilleService: CPS attaché pour %s', ref)
            except Exception as e:
                _logger.warning('VeilleService: CPS attach error %s : %s', ref, e)

        if rc_b64 or cps_b64:
            return

        # Fallback : chercher dans le dossier unzipped monté (si accessible)
        file_uuid = offer.get('UUID') or offer.get('fileUuid') or ''
        safe_ref  = re.sub(r'[\\/:*?"<>|]', '_', ref)

        if file_uuid:
            unzipped_dir = os.path.join(
                PIPELINE_ROOT, 'csv_files', PORTAIL_AO_SOURCE,
                'Downloaded_Files', 'unzipped', f'{file_uuid}_doc'
            )
            if os.path.isdir(unzipped_dir):
                docs = self.extract_dao_documents_from_folder(unzipped_dir)
                if docs.get('rc'):
                    veille._ajouter_piece_ged(docs.get('rc_name', 'RC.pdf'), docs['rc'])
                if docs.get('cps'):
                    veille._ajouter_piece_ged(docs.get('cps_name', 'CPS.pdf'), docs['cps'])
                return

        ref_doc_dir = os.path.join(PORTAIL_DOCS_DIR, safe_ref)
        if os.path.isdir(ref_doc_dir):
            docs = self.extract_dao_documents_from_folder(ref_doc_dir)
            if docs.get('rc'):
                veille._ajouter_piece_ged(docs.get('rc_name', 'RC.pdf'), docs['rc'])
            if docs.get('cps'):
                veille._ajouter_piece_ged(docs.get('cps_name', 'CPS.pdf'), docs['cps'])

    # ─────────────────────────────────────────────────────────────────
    #  MAROC BUSINESS — stub
    # ─────────────────────────────────────────────────────────────────

    def _cleanup_old_supprime(self):
        """Supprime définitivement les enregistrements marqués 'supprime' depuis > 30 jours."""
        try:
            from datetime import timedelta
            cutoff = date.today() - timedelta(days=30)
            old = self.env['sgao.veille'].sudo().search([
                ('statut', '=', 'supprime'),
                ('write_date', '<', cutoff.isoformat()),
            ])
            if old:
                old.unlink()
                _logger.info('VeilleService: %d enregistrement(s) supprimé(s) définitivement', len(old))
        except Exception as e:
            _logger.warning('VeilleService: cleanup échoué : %s', e)

    def _sync_maroc_business(self):
        """Stub — à implémenter quand le pipeline Maroc Business sera prêt."""
        _logger.info('VeilleService: Maroc Business — pipeline non implémenté.')
        return 0

    # ─────────────────────────────────────────────────────────────────
    #  SCORING IA
    # ─────────────────────────────────────────────────────────────────

    def _score_offer(self, data):
        """Calcule un score de pertinence (0-100)."""
        score = 50
        text  = f"{data.get('name', '')} {data.get('description', '')}".lower()

        domaine = data.get('domaine', '')
        if domaine and domaine in DOMAIN_KEYWORDS:
            score += 20

        keywords_found = sum(
            1 for kw_list in DOMAIN_KEYWORDS.values()
            for kw in kw_list if kw in text
        )
        score = min(score + min(keywords_found * 5, 20), 100)

        try:
            dr = data.get('date_remise')
            if dr:
                delta = (date.fromisoformat(str(dr)) - date.today()).days
                if delta >= 14:
                    score += 10
                elif delta < 0:
                    score = max(score - 20, 0)
        except Exception:
            pass

        budget = data.get('budget_estime_float', 0)
        if budget and budget < 500_000:
            score = max(score - 10, 0)

        return min(max(score, 0), 100)

    def _detect_domain(self, text):
        """Détecte le domaine le plus probable depuis un texte."""
        text_lower = text.lower()
        best_domain, best_count = None, 0
        for domain, keywords in DOMAIN_KEYWORDS.items():
            count = sum(1 for kw in keywords if kw in text_lower)
            if count > best_count:
                best_count = count
                best_domain = domain
        return best_domain

    # ─────────────────────────────────────────────────────────────────
    #  LECTURE DOCUMENTS DAO (dossier local)
    # ─────────────────────────────────────────────────────────────────

    def extract_dao_documents_from_folder(self, folder_path):
        """
        Lit les fichiers RC/CPS depuis un dossier local extrait par le pipeline.
        Retourne {'rc': b64|None, 'rc_name': str, 'cps': b64|None, 'cps_name': str}.
        """
        result = {'rc': None, 'cps': None, 'rc_name': '', 'cps_name': ''}
        if not os.path.isdir(folder_path):
            return result

        for root, _, files in os.walk(folder_path):
            for fname in files:
                if not fname.lower().endswith(('.pdf', '.docx', '.doc')):
                    continue
                clean  = fname.lower().replace('_', ' ').replace('-', ' ')
                is_rc  = any(k in clean for k in ['rc', 'reglement', 'consultation'])
                is_cps = any(k in clean for k in ['cps', 'prescriptions', 'cahier'])

                if not (is_rc or is_cps):
                    continue
                if is_rc and result['rc']:
                    continue
                if is_cps and result['cps']:
                    continue

                full_path = os.path.join(root, fname)
                try:
                    with open(full_path, 'rb') as f:
                        b64 = base64.b64encode(f.read())
                    if is_rc and not result['rc']:
                        result['rc']      = b64
                        result['rc_name'] = fname
                    elif is_cps and not result['cps']:
                        result['cps']      = b64
                        result['cps_name'] = fname
                except Exception as e:
                    _logger.debug('VeilleService: lecture %s échouée : %s', full_path, e)

        return result

    # ─────────────────────────────────────────────────────────────────
    #  SCRAPING DOCUMENTS DEPUIS URL (endpoint /scrape)
    # ─────────────────────────────────────────────────────────────────

    def extract_dao_documents(self, page_url):
        """
        Télécharge les PDF RC/CPS via le micro-service scrape_api_server.py (async).
        Lance le job, poll toutes les 5s jusqu'à 180s, retourne le résultat.
        """
        import urllib.request
        import urllib.error
        import time as _time
        result = {'rc': None, 'cps': None, 'rc_name': '', 'cps_name': ''}
        if not page_url:
            return result

        try:
            # 1. Lancer le job asynchrone
            payload = json.dumps({'url': page_url}).encode('utf-8')
            req = urllib.request.Request(
                SCRAPE_API_ASYNC_URL,
                data=payload,
                headers={'Content-Type': 'application/json'},
                method='POST',
            )
            _logger.info('VeilleService: lancement scrape async → %s', page_url)
            with urllib.request.urlopen(req, timeout=15) as resp:
                launch = json.loads(resp.read().decode('utf-8'))

            job_id = launch.get('job_id')
            if not job_id:
                _logger.error('VeilleService: pas de job_id dans la réponse: %s', launch)
                return result

            _logger.info('VeilleService: job_id=%s lancé, polling...', job_id)

            # 2. Polling du résultat
            result_url = f"{SCRAPE_API_RESULT_URL}/{job_id}"
            deadline = _time.time() + 180
            while _time.time() < deadline:
                _time.sleep(5)
                try:
                    with urllib.request.urlopen(result_url, timeout=10) as r:
                        data = json.loads(r.read().decode('utf-8'))
                except Exception:
                    continue

                status = data.get('status')
                if status == 'running':
                    continue

                _logger.info('VeilleService: job %s terminé: status=%s rc=%s cps=%s',
                             job_id, status, bool(data.get('rc')), bool(data.get('cps')))

                if data.get('rc'):
                    rc_val = data['rc']
                    result['rc'] = rc_val.encode() if isinstance(rc_val, str) else rc_val
                    result['rc_name'] = data.get('rc_name', 'RC.pdf')
                if data.get('cps'):
                    cps_val = data['cps']
                    result['cps'] = cps_val.encode() if isinstance(cps_val, str) else cps_val
                    result['cps_name'] = data.get('cps_name', 'CPS.pdf')
                break
            else:
                _logger.warning('VeilleService: job %s timeout après 180s', job_id)

        except urllib.error.URLError as e:
            _logger.error(
                'VeilleService: scrape API inaccessible (%s). '
                'Lancez scrape_api_server.py sur la machine hôte.', e
            )
        except Exception as e:
            _logger.error('VeilleService: erreur scrape API : %s', e)

        return result

    def _extract_dao_documents_http(self, page_url):  # ancien stub conservé
        """Ancienne méthode HTTP simple — conservée pour référence."""

    def _download_url(self, url):
        """Télécharge une URL et retourne les bytes, ou None en cas d'erreur."""
        import urllib.request
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 SGAO-CID/1.0'})
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.read()
        except Exception as e:
            _logger.debug('VeilleService: téléchargement %s échoué : %s', url, e)
            return None

    # ─────────────────────────────────────────────────────────────────
    #  UTILITAIRES
    # ─────────────────────────────────────────────────────────────────

    @staticmethod
    def _parse_date(date_str):
        """Convertit une chaîne date ISO ou DD/MM/YYYY en objet date."""
        if not date_str:
            return None
        try:
            return date.fromisoformat(str(date_str)[:10])
        except ValueError:
            pass
        try:
            parts = str(date_str).split('/')
            if len(parts) == 3:
                return date(int(parts[2][:4]), int(parts[1]), int(parts[0]))
        except Exception:
            pass
        return None

    # ─────────────────────────────────────────────────────────────────
    #  COMPATIBILITÉ CONTRÔLEUR
    # ─────────────────────────────────────────────────────────────────

    def fetch_opportunities(self, source):
        """Compatibilité avec l'ancien contrôleur — retourne toujours []."""
        _logger.info('VeilleService.fetch_opportunities appelé pour source=%s', source)
        return []

    def score_opportunity(self, data):
        """Compatibilité avec l'ancien contrôleur."""
        return self._score_offer(data)