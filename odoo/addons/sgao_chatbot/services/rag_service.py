"""
sgao_chatbot.services.rag_service
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Service RAG (Retrieval-Augmented Generation) pour le chatbot DAO.

Fonctionnement :
  1. build_index(opp_id)   → extrait le texte des documents RC/CPS,
                              le découpe en chunks de ~500 tokens,
                              calcule des embeddings Gemini/OpenAI sémantiques,
                              calcule les embeddings TF-IDF,
                              et persiste le tout dans /app/external_pipeline/chatbot_indexes/.
  2. retrieve(query, k=5)  → effectue une recherche hybride combinant
                              similarité sémantique (70%) et lexicale TF-IDF (30%).
  3. build_context(chunks) → formate les chunks en contexte pour le LLM.
"""
import logging
import re
import io
import math
import os
import time
import json
import urllib.request
import urllib.error

_logger = logging.getLogger('sgao.chatbot.rag')

# Index en mémoire : {opp_id: {'chunks': [...], 'dense_vectors': [...], 'tfidf_vectors': [...], 'method': 'hybrid'|'tfidf'}}
_INDEX_CACHE = {}

CHUNK_SIZE    = 1500  # caractères par chunk (agrandi pour capturer les articles complets)
CHUNK_OVERLAP = 250   # chevauchement entre chunks (augmenté pour ne pas couper titre/contenu)

# Patterns de détection des frontières d'articles dans les documents juridiques/contractuels
# Reconnaît : Article 1, ARTICLE 1, Art. 1, Chapitre I, Section 1, I -, II -, etc.
_ARTICLE_PATTERN = re.compile(
    r'^(?:Article|ARTICLE|Art\.?|Chapitre|CHAPITRE|Section|SECTION|§)\s*[\dIVXivx]+'
    r'|^[IVX]{1,4}\s*[-–—.]\s*\S',
    re.MULTILINE
)


def _call_url(req, timeout=45):
    """
    Exécute une requête HTTP avec retry exponentiel sur quota dépassé (HTTP 429).
    Tentatives : immédiate, puis 5s, 15s, 30s, 60s d'attente.
    Lève l'exception si toutes les tentatives échouent.
    """
    delays = [0, 5, 15, 30, 60]
    last_exc = None
    for i, delay in enumerate(delays):
        if delay:
            _logger.warning("RAG: quota 429 — attente %ss avant tentative %d/%d", delay, i + 1, len(delays))
            time.sleep(delay)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode('utf-8')
        except urllib.error.HTTPError as he:
            if he.code == 429:
                last_exc = he
                continue
            raise
    raise last_exc


class RagService:
    """Service RAG pour l'interrogation des documents DAO."""

    def __init__(self, env):
        self.env = env

    def _get_gemini_key(self):
        return os.environ.get('GEMINI_API_KEY', '')

    def _get_openai_key(self):
        return os.environ.get('OPENAI_API_KEY', '')

    # ─────────────────────────────────────────────────────────────────
    #  PERSISTANCE DE L'INDEX
    # ─────────────────────────────────────────────────────────────────

    def _get_index_filepath(self, opp_id):
        directory = "/app/external_pipeline/chatbot_indexes"
        if not os.path.exists(directory):
            try:
                os.makedirs(directory, exist_ok=True)
            except Exception as e:
                _logger.warning("RAG: Impossible de créer le dossier d'indexation %s: %s", directory, e)
                directory = "/tmp/chatbot_indexes"
                os.makedirs(directory, exist_ok=True)
        return os.path.join(directory, f"opp_{opp_id}.json")

    def _save_index_to_disk(self, opp_id, data):
        filepath = self._get_index_filepath(opp_id)
        try:
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False)
            _logger.info("RAG: Index sauvegardé sur disque: %s", filepath)
        except Exception as e:
            _logger.warning("RAG: Erreur lors de la sauvegarde de l'index sur disque: %s", e)

    def _load_index_from_disk(self, opp_id):
        filepath = self._get_index_filepath(opp_id)
        if not os.path.exists(filepath):
            return None
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            _logger.info("RAG: Index chargé depuis le disque: %s", filepath)
            return data
        except Exception as e:
            _logger.warning("RAG: Erreur lors du chargement de l'index depuis le disque: %s", e)
            return None

    # ─────────────────────────────────────────────────────────────────
    #  CALCUL D'EMBEDDINGS DENSES
    # ─────────────────────────────────────────────────────────────────

    def _embed_gemini_batch(self, texts, api_key):
        """Génère des embeddings Gemini pour une liste de textes (batchEmbedContents)."""
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:batchEmbedContents?key={api_key}"
        requests_list = [
            {
                "model": "models/gemini-embedding-001",
                "content": {"parts": [{"text": text}]}
            }
            for text in texts
        ]
        body = json.dumps({"requests": requests_list}).encode('utf-8')
        req = urllib.request.Request(
            url, data=body,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        res_data = json.loads(_call_url(req, timeout=45))
        return [emb["values"] for emb in res_data.get("embeddings", [])]

    def _embed_openai_batch(self, texts, api_key):
        """Génère des embeddings OpenAI pour une liste de textes."""
        url = "https://api.openai.com/v1/embeddings"
        body = json.dumps({
            "model": "text-embedding-3-small",
            "input": texts
        }).encode('utf-8')
        req = urllib.request.Request(
            url, data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}"
            },
            method="POST"
        )
        res_data = json.loads(_call_url(req, timeout=45))
        return [emb["embedding"] for emb in res_data.get("data", [])]

    def _get_embeddings_for_chunks(self, texts):
        """Génère les embeddings par batch de 50 pour éviter les limites de taille de payload."""
        gemini_key = self._get_gemini_key()
        openai_key = self._get_openai_key()
        if not gemini_key and not openai_key:
            return None

        embeddings = []
        batch_size = 50
        for i in range(0, len(texts), batch_size):
            if i > 0:
                time.sleep(10)  # Pause pour éviter de saturer la limite de requêtes par minute (RPM)
            batch = texts[i:i + batch_size]
            try:
                if gemini_key:
                    batch_embs = self._embed_gemini_batch(batch, gemini_key)
                else:
                    batch_embs = self._embed_openai_batch(batch, openai_key)
                embeddings.extend(batch_embs)
            except Exception as e:
                _logger.warning("RAG: Échec du calcul d'un batch d'embeddings: %s", e)
                return None
        return embeddings

    # ─────────────────────────────────────────────────────────────────
    #  CONSTRUCTION DE L'INDEX
    # ─────────────────────────────────────────────────────────────────

    def build_index(self, opp_id, force=False):
        """
        Construit l'index RAG pour une opportunité.
        Extrait RC + CPS, découpe en chunks, calcule les vecteurs (dense + tfidf).
        Retourne le nombre de chunks indexés.
        """
        if force:
            self.clear_index(opp_id)
        else:
            disk_data = self._load_index_from_disk(opp_id)
            if disk_data:
                _INDEX_CACHE[opp_id] = disk_data
                return len(disk_data.get('chunks', []))

        opp = self.env['sgao.opportunite'].browse(opp_id)
        if not opp.exists():
            return 0

        texts = []
        # [GED] Lecture des documents depuis la GED (ir.attachment via sgao.dossier.dao)
        dao = opp.dao_ids[:1]
        if dao:
            for att in dao.attachment_ids:
                if att.mimetype == 'application/pdf' or att.name.lower().endswith('.pdf'):
                    doc_type = dao._guess_type(att)
                    label = doc_type.upper() if doc_type != 'autre' else att.name
                    try:
                        pdf_bytes = att._file_read(att.store_fname) if att.store_fname else None
                        if not pdf_bytes and att.db_datas:
                            import base64
                            pdf_bytes = base64.b64decode(att.db_datas)
                        if pdf_bytes:
                            text = self._extract_pdf_text(pdf_bytes, label)
                            if text:
                                texts.append((f'[{label}] ' + text, label))
                    except Exception as e:
                        _logger.debug('RAG: erreur lecture GED attachment %s : %s', att.name, e)

        # Fallback : veille source
        if not texts and opp.veille_source_id:
            v = opp.veille_source_id
            for att in v.attachment_ids:
                if att.mimetype == 'application/pdf' or att.name.lower().endswith('.pdf'):
                    doc_type = v._guess_type(att)
                    label = doc_type.upper() if doc_type != 'autre' else att.name
                    try:
                        pdf_bytes = att._file_read(att.store_fname) if att.store_fname else None
                        if not pdf_bytes and att.db_datas:
                            import base64
                            pdf_bytes = base64.b64decode(att.db_datas)
                        if pdf_bytes:
                            text = self._extract_pdf_text(pdf_bytes, label)
                            if text:
                                texts.append((f'[{label}] ' + text, label))
                    except Exception as e:
                        _logger.debug('RAG: erreur lecture veille attachment %s : %s', att.name, e)

        if not texts:
            _logger.warning('RAG: aucun document pour opp %s', opp_id)
            return 0

        chunks = []
        for full_text, doc_type in texts:
            chunks.extend(self._chunk_text(full_text, doc_type))

        if not chunks:
            return 0

        texts_to_embed = [c['text'] for c in chunks]
        dense_vectors  = self._get_embeddings_for_chunks(texts_to_embed)
        tfidf_vectors  = [self._vectorize_tfidf(chunk['text']) for chunk in chunks]

        data = {
            'chunks':        chunks,
            'tfidf_vectors': tfidf_vectors,
            'dense_vectors': dense_vectors,
            'method':        'hybrid' if dense_vectors else 'tfidf'
        }

        _INDEX_CACHE[opp_id] = data
        self._save_index_to_disk(opp_id, data)

        _logger.info('RAG: index opp %s — %d chunks (method=%s)', opp_id, len(chunks), data['method'])
        return len(chunks)

    def is_indexed(self, opp_id):
        if opp_id in _INDEX_CACHE:
            return True
        filepath = self._get_index_filepath(opp_id)
        if os.path.exists(filepath):
            data = self._load_index_from_disk(opp_id)
            if data:
                _INDEX_CACHE[opp_id] = data
                return True
        return False

    def clear_index(self, opp_id):
        _INDEX_CACHE.pop(opp_id, None)
        filepath = self._get_index_filepath(opp_id)
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
                _logger.info("RAG: Index supprimé du disque: %s", filepath)
            except Exception as e:
                _logger.warning("RAG: Impossible de supprimer l'index du disque: %s", e)

    # ─────────────────────────────────────────────────────────────────
    #  RECHERCHE SÉMANTIQUE / HYBRIDE
    # ─────────────────────────────────────────────────────────────────

    def retrieve(self, opp_id, query, k=5):
        """
        Retourne les chunks les plus pertinents.
        Recherche hybride combinant dense embeddings sémantiques et TF-IDF lexical.
        """
        if not self.is_indexed(opp_id):
            count = self.build_index(opp_id)
            if count == 0:
                return []

        cache  = _INDEX_CACHE[opp_id]
        chunks = cache['chunks']
        method = cache.get('method', 'tfidf')

        if not chunks:
            return []

        # Détecter les questions générales pour élargir k
        GENERAL_KEYWORDS = [
            'page 1', 'première page', 'premier', 'résumé', 'resume',
            'résume', 'résumer', 'synthèse', 'synthese', 'global',
            'général', 'general', 'tout', 'entier', 'complet',
            'overview', 'présentation', 'introduction', 'objet',
            'marché', 'sujet', 'titre', 'intitulé'
        ]
        q_lower    = query.lower()
        is_general = any(keyword in q_lower for keyword in GENERAL_KEYWORDS)
        k_use      = 20 if is_general else k

        # Vecteur TF-IDF de la requête
        q_tfidf      = self._vectorize_tfidf(query)
        tfidf_vectors = cache.get('tfidf_vectors') or cache.get('vectors')  # compatibilité ascendante

        # Embedding dense de la requête (avec retry via _call_url)
        gemini_key    = self._get_gemini_key()
        openai_key    = self._get_openai_key()
        q_dense       = None
        dense_vectors = cache.get('dense_vectors')

        if method == 'hybrid' and dense_vectors and (gemini_key or openai_key):
            try:
                if gemini_key:
                    url  = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:embedContent?key={gemini_key}"
                    body = json.dumps({
                        "model":   "models/gemini-embedding-001",
                        "content": {"parts": [{"text": query}]}
                    }).encode('utf-8')
                    req     = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
                    res     = json.loads(_call_url(req, timeout=15))
                    q_dense = res.get("embedding", {}).get("values")
                else:
                    url  = "https://api.openai.com/v1/embeddings"
                    body = json.dumps({"model": "text-embedding-3-small", "input": query}).encode('utf-8')
                    req     = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", "Authorization": f"Bearer {openai_key}"}, method="POST")
                    res     = json.loads(_call_url(req, timeout=15))
                    q_dense = res.get("data", [{}])[0].get("embedding")
            except Exception as e:
                _logger.warning("RAG: Erreur embedding requête (bascule TF-IDF seul): %s", e)

        # Calcul des scores hybrides
        scores = []
        for i in range(len(chunks)):
            tfidf_score = 0.0
            if tfidf_vectors and i < len(tfidf_vectors):
                tfidf_score = self._cosine_sim(q_tfidf, tfidf_vectors[i])

            dense_score = 0.0
            if q_dense and dense_vectors and i < len(dense_vectors) and dense_vectors[i]:
                dense_score = self._cosine_sim_dense(q_dense, dense_vectors[i])

            # 70% sémantique dense, 30% lexical TF-IDF
            if q_dense and dense_vectors:
                score = 0.7 * dense_score + 0.3 * tfidf_score
            else:
                score = tfidf_score
            scores.append(score)

        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)

        relevant_idx = set(i for i, _ in ranked[:k_use] if scores[i] > 0.0)

        # ── Expansion de voisinage ──────────────────────────────────────────
        # Quand un chunk est sélectionné, inclure aussi le chunk suivant.
        # Cela garantit que si le chunk N contient le titre "Article 27 — PÉNALITÉS"
        # le chunk N+1 contenant le corps de l'article sera aussi présent.
        neighbor_idx = set()
        for i in list(relevant_idx):
            if i + 1 < len(chunks):
                neighbor_idx.add(i + 1)  # chunk suivant (contenu après le titre)
            if i > 0 and scores[i] > 0.3:  # chunk précédent seulement si score fort
                neighbor_idx.add(i - 1)
        relevant_idx.update(neighbor_idx)

        # ── Toujours inclure les 3 premiers chunks de chaque source (début de doc) ──
        sources_seen = {}
        for i, chunk in enumerate(chunks):
            src = chunk.get('source', '')
            sources_seen.setdefault(src, 0)
            if sources_seen[src] < 3:
                relevant_idx.add(i)
                sources_seen[src] += 1

        result = [chunks[i] for i in sorted(relevant_idx)]
        _logger.info(
            'RAG: retrieve opp %s — %d chunks (is_general=%s, hybrid=%s, neighbors_added=%d)',
            opp_id, len(result), is_general, bool(q_dense and dense_vectors), len(neighbor_idx)
        )
        return result

    def build_context(self, chunks, max_chars=20000):
        """Formate les chunks en contexte pour le LLM."""
        if not chunks:
            return ''
        parts = []
        total = 0
        for chunk in chunks:
            text = chunk['text']
            # Ajouter l'étiquette de l'article si disponible
            article_label = chunk.get('article', '')
            header = f"[{chunk.get('source', 'DAO')}]"
            if article_label:
                header += f" — {article_label}"
            if total + len(text) > max_chars:
                remaining = max_chars - total
                if remaining > 100:
                    parts.append(f"{header}\n{text[:remaining]}...")
                break
            parts.append(f"{header}\n{text}")
            total += len(text)
        return '\n\n---\n\n'.join(parts)

    # ─────────────────────────────────────────────────────────────────
    #  EXTRACTION PDF & UTILS
    # ─────────────────────────────────────────────────────────────────

    def _extract_pdf_text(self, pdf_bytes, label='', max_chars=1000000):
        """Extrait le texte d'un PDF (pdfminer → OCR → regex fallback)."""
        try:
            text = ''
            try:
                from pdfminer.high_level import extract_text as pm_extract
                text = (pm_extract(io.BytesIO(pdf_bytes)) or '').strip()
            except ImportError:
                _logger.warning('RAG: pdfminer non installé')
            except Exception as e:
                _logger.debug('RAG: pdfminer erreur %s: %s', label, e)

            if len(text) > 200:
                _logger.info('RAG: pdfminer extrait %d chars pour %s', len(text), label)
                return text[:max_chars]

            _logger.info('RAG: PDF %s scanné, tentative OCR...', label)
            try:
                import pytesseract
                from pdf2image import convert_from_bytes
                pages     = convert_from_bytes(pdf_bytes, dpi=200, fmt='jpeg')
                ocr_parts = []
                for i, page in enumerate(pages):
                    page_text = pytesseract.image_to_string(page, lang='fra+ara', config='--psm 3')
                    if page_text.strip():
                        ocr_parts.append(f'[Page {i+1}]\n{page_text.strip()}')
                    if sum(len(p) for p in ocr_parts) > max_chars:
                        break
                ocr_text = '\n\n'.join(ocr_parts)
                if ocr_text.strip():
                    _logger.info('RAG: OCR extrait %d chars pour %s', len(ocr_text), label)
                    return ocr_text[:max_chars]
            except Exception as e:
                _logger.warning('RAG: OCR non disponible ou en erreur pour %s : %s', label, e)

            # No fallback regex (binary data in compressed PDFs is junk)
            return ''

        except Exception as e:
            _logger.warning('RAG: erreur extraction PDF %s : %s', label, e)
            return ''

    def _split_fixed(self, text, source, current_page, start_order):
        """Découpe un texte par taille fixe (fallback)."""
        chunks = []
        order  = start_order
        start  = 0
        text_len = len(text)
        while start < text_len:
            end   = min(start + CHUNK_SIZE, text_len)
            chunk = text[start:end].strip()
            if len(chunk) > 30:
                prefixed = f"{current_page}\n{chunk}" if current_page else chunk
                chunks.append({'text': prefixed, 'source': source, 'start': start, 'order': order})
                order += 1
            start += CHUNK_SIZE - CHUNK_OVERLAP
        return chunks, order

    def _chunk_by_articles(self, text, source, current_page, start_order):
        """
        Découpe le texte en respectant les frontières d'articles.
        Chaque chunk = un article complet (titre + contenu ensemble).
        Les articles trop longs (>3000 chars) sont re-découpés avec chevauchement.
        Retourne (chunks, next_order).
        """
        matches = list(_ARTICLE_PATTERN.finditer(text))
        if len(matches) < 2:
            return None, start_order  # Pas assez d'articles → fallback

        chunks = []
        order  = start_order
        MAX_ARTICLE_SIZE = 3000  # Si un article dépasse ça, on le re-découpe

        for idx, match in enumerate(matches):
            art_start = match.start()
            art_end   = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
            art_text  = text[art_start:art_end].strip()

            if not art_text or len(art_text) < 20:
                continue

            prefix = f"{current_page}\n" if current_page else ""

            if len(art_text) <= MAX_ARTICLE_SIZE:
                # Article entier dans un seul chunk
                chunks.append({
                    'text':   prefix + art_text,
                    'source': source,
                    'start':  art_start,
                    'order':  order,
                    'article': match.group(0).strip()
                })
                order += 1
            else:
                # Article trop long : sous-découpage avec chevauchement
                # Toujours préfixer avec le titre de l'article pour garder le contexte
                title_end = art_text.find('\n') + 1 if '\n' in art_text else min(100, len(art_text))
                article_title = art_text[:title_end].strip()
                body = art_text
                sub_start = 0
                sub_overlap = 150  # Overlap intra-article
                while sub_start < len(body):
                    sub_end  = min(sub_start + MAX_ARTICLE_SIZE, len(body))
                    sub_text = body[sub_start:sub_end].strip()
                    if sub_start > 0:
                        # Rappeler le titre de l'article dans chaque sous-chunk
                        sub_text = f"[Suite de {article_title}]\n{sub_text}"
                    if len(sub_text) > 30:
                        chunks.append({
                            'text':   prefix + sub_text,
                            'source': source,
                            'start':  art_start + sub_start,
                            'order':  order,
                            'article': article_title
                        })
                        order += 1
                    sub_start += MAX_ARTICLE_SIZE - sub_overlap

        return chunks, order

    def _chunk_text(self, text, source='DAO'):
        """
        Découpe le texte en chunks intelligents :
        1. Essaie d'abord le découpage par article (documents juridiques/CPS/RC)
        2. Sinon, découpage par page OCR
        3. Sinon, découpage fixe avec CHUNK_SIZE/CHUNK_OVERLAP augmentés
        """
        chunks       = []
        page_sections = re.split(r'(\[Page \d+\])', text)
        current_page  = ''
        global_order  = 0

        if len(page_sections) <= 1:
            # Texte sans marqueurs de pages (pdfminer) → essai chunking par article
            art_chunks, global_order = self._chunk_by_articles(text, source, '', 0)
            if art_chunks:
                _logger.info('RAG: découpage PAR ARTICLE — %d articles détectés pour %s', len(art_chunks), source)
                return art_chunks
            # Fallback : taille fixe
            fixed_chunks, _ = self._split_fixed(text, source, '', 0)
            return fixed_chunks
        else:
            for part in page_sections:
                if re.match(r'\[Page \d+\]', part):
                    current_page = part
                    continue
                if not part.strip():
                    continue
                section_text = part.strip()
                # Essai découpage par article dans chaque page
                art_chunks, new_order = self._chunk_by_articles(
                    section_text, source, current_page, global_order
                )
                if art_chunks:
                    chunks.extend(art_chunks)
                    global_order = new_order
                else:
                    # Fallback : taille fixe
                    fixed, new_order = self._split_fixed(section_text, source, current_page, global_order)
                    chunks.extend(fixed)
                    global_order = new_order
        return chunks

    def _tokenize(self, text):
        stop_words = {
            'le', 'la', 'les', 'de', 'du', 'des', 'un', 'une', 'et', 'en', 'à', 'au', 'aux',
            'pour', 'par', 'sur', 'dans', 'avec', 'que', 'qui', 'il', 'elle', 'ils', 'elles',
            'ce', 'se', 'sa', 'son', 'ses', 'leur', 'leurs', 'est', 'sont', 'a', 'ont',
            'the', 'of', 'and', 'in', 'to', 'a', 'an', 'for', 'is', 'are', 'with',
        }
        tokens = re.findall(r'[a-zàâäéèêëîïôùûüç0-9]+', text.lower())
        return [t for t in tokens if t not in stop_words and len(t) > 2]

    def _vectorize_tfidf(self, text):
        tokens = self._tokenize(text)
        if not tokens:
            return {}
        freq  = {}
        for t in tokens:
            freq[t] = freq.get(t, 0) + 1
        total = len(tokens)
        return {t: c / total for t, c in freq.items()}

    def _cosine_sim(self, vec_a, vec_b):
        if not vec_a or not vec_b:
            return 0.0
        dot    = sum(vec_a.get(t, 0) * vec_b.get(t, 0) for t in vec_a)
        norm_a = math.sqrt(sum(v ** 2 for v in vec_a.values()))
        norm_b = math.sqrt(sum(v ** 2 for v in vec_b.values()))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    def _cosine_sim_dense(self, vec_a, vec_b):
        if not vec_a or not vec_b:
            return 0.0
        dot    = sum(a * b for a, b in zip(vec_a, vec_b))
        norm_a = math.sqrt(sum(a ** 2 for a in vec_a))
        norm_b = math.sqrt(sum(b ** 2 for b in vec_b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)