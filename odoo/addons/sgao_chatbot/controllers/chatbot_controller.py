import logging
from odoo import http
from odoo.http import request
from odoo.addons.sgao_chatbot.services.rag_service import RagService
from odoo.addons.sgao_chatbot.services.llm_service import LLMService

_logger = logging.getLogger('sgao.chatbot.controller')

# Groupes autorisés à interroger le chatbot (matrice habilitations)
CHATBOT_GROUPS = [
    'sgao_base.group_decisionnaire_strategique',
    'sgao_base.group_veilleur_opp',
    'sgao_base.group_responsable_opp',
    'sgao_base.group_coordinateur_etude',
    'sgao_base.group_evaluateur_opp',
    'sgao_base.group_validateur_budgetaire',
]


class SgaoChatbotController(http.Controller):
    """
    Contrôleur chatbot RAG — Interrogation des documents DAO.

    POST /sgao/chat/query    → pose une question sur le DAO d'une opportunité
    POST /sgao/chat/index    → (re)construit l'index RAG pour une opportunité
    GET  /sgao/chat/status   → vérifie si l'index est prêt pour une opportunité
    """

    @http.route('/sgao/chat/query', type='jsonrpc', auth='user',
                methods=['POST'], csrf=False)
    def chat_query(self, **kw):
        """
        Répond à une question sur les documents DAO d'une opportunité.

        Body JSON :
          opp_id   (int)  : ID de l'opportunité
          question (str)  : question posée
          history  (list) : historique des échanges [{role, content}]
          context  (str)  : contexte textuel manuel (optionnel)
        """
        # Vérification des droits
        if not any(request.env.user.has_group(g) for g in CHATBOT_GROUPS):
            return {'status': 'error', 'message': 'Accès refusé au chatbot'}

        question   = (kw.get('question') or '').strip()
        opp_id     = kw.get('opp_id')
        history    = kw.get('history') or []
        manual_ctx = kw.get('context') or ''

        if not question:
            return {'status': 'error', 'message': 'Question vide'}

        try:
            context        = manual_ctx
            opp_data       = {}
            pdf_bytes_list = []  # pour Gemini Vision (PDFs scannés)

            if opp_id:
                opp = request.env['sgao.opportunite'].browse(int(opp_id))
                if opp.exists():
                    opp_data = {
                        'id':            opp.id,
                        'reference':     opp.reference,
                        'objet':         opp.objet,
                        'client':        opp.client,
                        'budget_estime': opp.budget_estime,
                        'date_remise':   str(opp.date_remise) if opp.date_remise else '',
                        'domaine':       opp.domaine,
                        'financement':   opp.financement,
                    }
                    # RAG : récupérer le contexte depuis les documents
                    rag = RagService(request.env)

                    # Détecter si la question demande un contenu spécifique de page ou document complet
                    FULL_DOC_KEYWORDS = [
                        'page 1', 'première page', 'premier', 'page1',
                        'tout le', 'toutes les', 'ensemble du', 'intégral',
                        'début', 'introduction', 'titre', 'entête', 'en-tête',
                        'résumé', 'resume', 'résume', 'synthèse', 'global',
                        'tout ce qui', 'tout ce qu', 'contenu exact', 'contenu précis',
                        'article 1', 'article1', 'objet du marché', 'objet du rc',
                    ]
                    q_lower = question.lower()
                    # Note: variable de boucle nommée 'keyword' pour ne pas écraser le paramètre 'kw'
                    needs_full_context = any(keyword in q_lower for keyword in FULL_DOC_KEYWORDS)

                    if needs_full_context:
                        # Donner tout le contexte indexé pour les questions générales/page 1
                        chunks = rag.retrieve(int(opp_id), question, k=999)
                        if chunks:
                            context = rag.build_context(chunks, max_chars=20000)
                            _logger.info('Chatbot: contexte COMPLET %d chunks pour opp %s', len(chunks), opp_id)
                    else:
                        chunks = rag.retrieve(int(opp_id), question, k=15)
                        if chunks:
                            context = rag.build_context(chunks, max_chars=18000)
                            _logger.info('Chatbot: RAG trouvé %d chunks pour opp %s', len(chunks), opp_id)

                    if not chunks:
                        # RAG vide → essayer de lire les PDFs directement (scannés)
                        _logger.info('Chatbot: RAG vide — tentative lecture PDF directe')
                        dao = opp.dao_ids[:1]
                        if dao and dao.attachment_ids:
                            import base64 as _b64
                            MAX_PDF_SIZE = 4 * 1024 * 1024  # 4 MB max par PDF
                            for att in dao.attachment_ids:
                                if 'pdf' in (att.mimetype or '') or att.name.lower().endswith('.pdf'):
                                    try:
                                        raw = None
                                        try:
                                            raw = att.raw
                                        except Exception:
                                            pass
                                        if not raw and att.datas:
                                            raw = _b64.b64decode(att.datas)
                                        if raw and raw[:4] == b'%PDF':
                                            if len(raw) > MAX_PDF_SIZE:
                                                _logger.info(
                                                    'Chatbot: PDF %s trop grand (%d MB), tentative troncature',
                                                    att.name, len(raw) // 1024 // 1024
                                                )
                                                raw = self._truncate_pdf(raw, max_pages=8)
                                            pdf_b64 = _b64.b64encode(raw).decode('ascii')
                                            pdf_bytes_list.append({
                                                'name': att.name,
                                                'data': pdf_b64,
                                            })
                                            _logger.info(
                                                'Chatbot: PDF chargé pour vision: %s (%d bytes)',
                                                att.name, len(raw)
                                            )
                                    except Exception as e:
                                        _logger.warning('Chatbot: erreur lecture PDF %s: %s', att.name, e)
                        if not pdf_bytes_list and not manual_ctx:
                            context = self._build_text_context(opp)

            llm = LLMService()
            # Si on a des PDFs scannés, utiliser Gemini Vision
            if pdf_bytes_list and not context:
                result = llm.answer_with_pdf(question, pdf_bytes_list, opp_data, history)
            else:
                result = llm.answer(question, context, opp_data, history, env=request.env)

            # ── Post-processing : retry si le LLM signale un contexte insuffisant ──────
            INSUFFICIENT_MARKERS = [
                "ne sont pas dans les extraits",
                "pas dans les extraits fournis",
                "les détails ne sont pas",
                "informations ne sont pas disponibles dans",
                "extraits ne contiennent pas",
                "pas mentionné dans les extraits",
                "je n'ai pas accès aux détails",
                "l'article existe mais",
                "pas assez d'informations",
            ]
            answer_lower = result.get('answer', '').lower()
            needs_retry = any(marker in answer_lower for marker in INSUFFICIENT_MARKERS)

            if needs_retry and opp_id and chunks:
                _logger.info(
                    'Chatbot: réponse insuffisante détectée — retry avec contexte élargi (k=30, max_chars=25000)'
                )
                wide_chunks = rag.retrieve(int(opp_id), question, k=30)
                if wide_chunks and len(wide_chunks) > len(chunks):
                    wide_context = rag.build_context(wide_chunks, max_chars=25000)
                    retry_result = llm.answer(question, wide_context, opp_data, history, env=request.env)
                    # Utiliser la nouvelle réponse seulement si elle est meilleure
                    retry_lower = retry_result.get('answer', '').lower()
                    if not any(marker in retry_lower for marker in INSUFFICIENT_MARKERS):
                        result = retry_result
                        result['answer'] = '🔍 *[Réponse obtenue après recherche élargie]*\n\n' + result['answer']
                        _logger.info('Chatbot: retry réussi — nouvelle réponse utilisée')

            return {
                'status':      'ok',
                'answer':      result['answer'],
                'source':      result['source'],
                'tokens_used': result.get('tokens_used', 0),
                'tools_used':  result.get('tools_used', []),
                'has_context': bool(context),
            }

        except Exception as e:
            _logger.exception('Chatbot query error: %s', e)
            return {'status': 'error', 'message': str(e)}

    @http.route('/sgao/chat/index', type='jsonrpc', auth='user',
                methods=['POST'], csrf=False)
    def build_index(self, **kw):
        """(Re)construit l'index RAG pour une opportunité."""
        if not any(request.env.user.has_group(g) for g in CHATBOT_GROUPS):
            return {'status': 'error', 'message': 'Accès refusé'}
        opp_id = kw.get('opp_id')
        if not opp_id:
            return {'status': 'error', 'message': 'opp_id requis'}
        try:
            rag   = RagService(request.env)
            count = rag.build_index(int(opp_id), force=True)
            return {
                'status':  'ok',
                'chunks':  count,
                'message': f'Index construit — {count} chunk(s) indexé(s)',
            }
        except Exception as e:
            _logger.exception('Chatbot index error: %s', e)
            return {'status': 'error', 'message': str(e)}

    @http.route('/sgao/chat/status', type='http', auth='user',
                methods=['GET'], csrf=False)
    def index_status(self, opp_id=None, **kw):
        """Vérifie si l'index RAG est disponible pour une opportunité."""
        try:
            rag   = RagService(request.env)
            ready = rag.is_indexed(int(opp_id)) if opp_id else False
            opp   = request.env['sgao.opportunite'].browse(int(opp_id)) if opp_id else None
            return request.make_json_response({
                'status':          'ok',
                'indexed':         ready,
                'has_rc':          bool(opp and opp.dao_rc),
                'has_cps':         bool(opp and opp.dao_cps),
                'has_veille_docs': bool(
                    opp and opp.veille_source_id and
                    (opp.veille_source_id.doc_rc or opp.veille_source_id.doc_cps)
                ),
            })
        except Exception as e:
            return request.make_json_response({'status': 'error', 'message': str(e)})

    # ─────────────────────────────────────────────────────────────────
    #  HELPERS PRIVÉS
    # ─────────────────────────────────────────────────────────────────

    def _truncate_pdf(self, pdf_bytes, max_pages=8):
        """
        Tronque un PDF aux N premières pages pour réduire la taille.
        Utilise pypdf si disponible, sinon retourne les premiers 3 MB bruts.
        """
        try:
            import io
            try:
                from pypdf import PdfReader, PdfWriter
            except ImportError:
                try:
                    from PyPDF2 import PdfReader, PdfWriter
                except ImportError:
                    _logger.warning('pypdf non installé — troncature basique 3 MB')
                    return pdf_bytes[:3 * 1024 * 1024]

            reader = PdfReader(io.BytesIO(pdf_bytes))
            writer = PdfWriter()
            n = min(max_pages, len(reader.pages))
            for i in range(n):
                writer.add_page(reader.pages[i])
            out = io.BytesIO()
            writer.write(out)
            result = out.getvalue()
            _logger.info('PDF tronqué: %d pages, %d bytes', n, len(result))
            return result
        except Exception as e:
            _logger.warning('Erreur troncature PDF: %s — retour 3 MB bruts', e)
            return pdf_bytes[:3 * 1024 * 1024]

    def _build_text_context(self, opp):
        """
        Construit un contexte textuel de base depuis les champs de l'opportunité
        quand aucun document PDF n'est disponible.
        """
        parts = [
            f"Opportunité : {opp.objet}",
            f"Client / Maître d'ouvrage : {opp.client}",
            f"Source : {opp.source}",
        ]
        if opp.commentaire:
            parts.append(f"Observations : {opp.commentaire}")
        if opp.veille_source_id and opp.veille_source_id.description:
            parts.append(f"Description veille : {opp.veille_source_id.description}")
        if opp.veille_source_id and opp.veille_source_id.ai_extracted_data:
            import json
            try:
                ai = json.loads(opp.veille_source_id.ai_extracted_data)
                if ai.get('commentaire'):
                    parts.append(f"Données IA extraites : {ai['commentaire']}")
            except Exception:
                pass
        return '\n'.join(parts)