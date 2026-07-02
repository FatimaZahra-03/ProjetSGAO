"""
sgao_chatbot.services.llm_service
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Service LLM — génère les réponses du chatbot DAO et exécute les outils d'agent.

Priorité des LLMs :
  1. Gemini 2.0 Flash  (si GEMINI_API_KEY défini)
  2. OpenAI GPT-4o     (si OPENAI_API_KEY défini)
  3. Fallback heuristique (sans clé API)
"""
import json
import logging
import os
import re
import time
import urllib.request
import urllib.error

_logger = logging.getLogger('sgao.chatbot.llm')

def _get_gemini_key():
    return os.environ.get('GEMINI_API_KEY', '')

def _get_openai_key():
    return os.environ.get('OPENAI_API_KEY', '')

GEMINI_URL = (
    'https://generativelanguage.googleapis.com/v1beta/models/'
    'gemini-2.5-flash:generateContent?key={key}'
)
OPENAI_URL = 'https://api.openai.com/v1/chat/completions'

SYSTEM_PROMPT = """Tu es un assistant expert en analyse d'appels d'offres marocains,
spécialisé dans les domaines de l'ingénierie (hydraulique, infrastructure, environnement,
bâtiment, SI, énergie). Tu aides les ingénieurs de CID à analyser les dossiers DAO.

Tu disposes d'outils pour interroger directement la base de données d'opportunités Odoo. 
Utilise-les lorsque l'utilisateur te demande des informations sur les opportunités, les budgets, 
les clients, les fiches d'analyse ou les risques liés aux dossiers.

Règles IMPORTANTES :
- Réponds TOUJOURS en français.
- Sois précis, complet et factuel.
- Pour le RAG : les extraits fournis sont des parties du RC et du CPS — utilise-les au maximum.
- Si la question porte sur des détails d'opportunités que tu ne connais pas, utilise l'outil `get_opportunity_details` ou `search_opportunities` pour les trouver.
- Si on te demande de résumer l'évaluation, utilise `get_fiche_analyse_details`.
- Format : texte structuré avec des puces et en gras si nécessaire."""

# Déclarations des outils pour Gemini (format Google)
OPP_TOOLS_GEMINI = [
    {
        "function_declarations": [
            {
                "name": "search_opportunities",
                "description": (
                    "Rechercher des opportunités d'appels d'offres dans la base de données Odoo "
                    "en filtrant par domaine, client, budget minimum/maximum, ou statut."
                ),
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "domaine": {
                            "type": "STRING",
                            "description": "Domaine de l'offre (ex: hydraulique, assainissement, infrastructure, batiment, environnement, si, energie, conseil, autre)"
                        },
                        "client": {"type": "STRING", "description": "Nom ou partie du nom du maître d'ouvrage/client"},
                        "statut": {
                            "type": "STRING",
                            "description": "Statut de l'opportunité (ex: nouveau, initialise, selectionne_etude, affecte_ro, affecte_evaluateur, a_valider, validee, rejete)"
                        },
                        "budget_min": {"type": "NUMBER", "description": "Budget estimé minimum en MAD"},
                        "budget_max": {"type": "NUMBER", "description": "Budget estimé maximum en MAD"}
                    }
                }
            },
            {
                "name": "get_opportunity_details",
                "description": "Obtenir les détails textuels complets d'une opportunité d'appel d'offres spécifique par son ID ou sa référence.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "opp_id": {"type": "INTEGER", "description": "L'ID numérique de l'opportunité (ex: 42)"},
                        "reference": {"type": "STRING", "description": "La référence unique (ex: AO-2026-0001)"}
                    }
                }
            },
            {
                "name": "get_fiche_analyse_details",
                "description": "Récupérer le contenu complet et les conclusions (GO/NO GO, justification, planning, équipe, risques) d'une Fiche d'Analyse DAO rattachée à une opportunité.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "opp_id": {"type": "INTEGER", "description": "L'ID de l'opportunité liée"}
                    },
                    "required": ["opp_id"]
                }
            },
            {
                "name": "get_opportunity_risks",
                "description": "Obtenir la liste des risques identifiés pour une opportunité spécifique par son ID.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "opp_id": {"type": "INTEGER", "description": "L'ID de l'opportunité liée"}
                    },
                    "required": ["opp_id"]
                }
            }
        ]
    }
]

# Déclarations des outils pour OpenAI
OPP_TOOLS_OPENAI = [
    {
        "type": "function",
        "function": {
            "name": "search_opportunities",
            "description": "Rechercher des opportunités d'appels d'offres dans la base de données Odoo en filtrant par domaine, client, budget ou statut.",
            "parameters": {
                "type": "object",
                "properties": {
                    "domaine": {"type": "string", "description": "Domaine de l'offre"},
                    "client": {"type": "string", "description": "Nom du maître d'ouvrage"},
                    "statut": {"type": "string", "description": "Statut de l'opportunité"},
                    "budget_min": {"type": "number", "description": "Budget minimum"},
                    "budget_max": {"type": "number", "description": "Budget maximum"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_opportunity_details",
            "description": "Obtenir les détails complets d'une opportunité d'appel d'offres spécifique par ID ou référence.",
            "parameters": {
                "type": "object",
                "properties": {
                    "opp_id": {"type": "integer", "description": "L'ID de l'opportunité"},
                    "reference": {"type": "string", "description": "La référence unique"}
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_fiche_analyse_details",
            "description": "Récupérer le contenu complet et les conclusions d'une Fiche d'Analyse DAO rattachée à une opportunité.",
            "parameters": {
                "type": "object",
                "properties": {
                    "opp_id": {"type": "integer", "description": "L'ID de l'opportunité liée"}
                },
                "required": ["opp_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_opportunity_risks",
            "description": "Obtenir la liste des risques identifiés pour une opportunité spécifique.",
            "parameters": {
                "type": "object",
                "properties": {
                    "opp_id": {"type": "integer", "description": "L'ID de l'opportunité liée"}
                },
                "required": ["opp_id"]
            }
        }
    }
]


def _call_url(req, timeout=45):
    """
    Exécute une requête HTTP avec retry exponentiel sur quota dépassé (HTTP 429).
    Tentatives : immédiate, puis 1s, 3s, 8s d'attente.
    Lève l'exception si toutes les tentatives échouent.
    """
    delays = [0, 1, 3, 8]
    last_exc = None
    for i, delay in enumerate(delays):
        if delay:
            _logger.warning("Quota 429 — attente %ss avant tentative %d/4", delay, i + 1)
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


class LLMService:
    """Service LLM pour le chatbot DAO avec support d'agents (Function Calling)."""

    def answer(self, question, context, opp_data=None, history=None, env=None):
        """
        Génère une réponse à la question en utilisant le contexte RAG et les outils.
        """
        gemini_key = _get_gemini_key()
        openai_key = _get_openai_key()

        if gemini_key:
            return self._answer_gemini(question, context, opp_data, history, gemini_key, env)
        elif openai_key:
            return self._answer_openai(question, context, opp_data, history, openai_key, env)
        else:
            _logger.warning('LLMService: aucune clé API trouvée. Fallback heuristique.')
            return self._answer_fallback(question, context, opp_data)

    def answer_with_pdf(self, question, pdf_list, opp_data=None, history=None):
        """Envoie les PDFs directement à Gemini Vision (pour PDFs scannés)."""
        gemini_key = _get_gemini_key()
        if not gemini_key:
            return self._answer_fallback(question, '', opp_data)

        opp_info = ''
        if opp_data:
            opp_info = (
                f"Opportunite : {opp_data.get('objet', '—')}\n"
                f"Client : {opp_data.get('client', '—')}\n"
                f"Budget : {opp_data.get('budget_estime', 0):,.0f} MAD\n"
            )

        parts = []
        if opp_info:
            parts.append({'text': f"Contexte :\n{opp_info}\n"})

        for pdf in pdf_list[:2]:
            parts.append({
                'inline_data': {
                    'mime_type': 'application/pdf',
                    'data': pdf['data'],
                }
            })
            parts.append({'text': f"[Document : {pdf['name']}]\n"})

        parts.append({'text': f"Question : {question}"})

        body = json.dumps({
            'system_instruction': {'parts': [{'text': SYSTEM_PROMPT}]},
            'contents': [{'role': 'user', 'parts': parts}],
            'generationConfig': {'temperature': 0.3, 'maxOutputTokens': 8192},
        }).encode('utf-8')

        url = (
            'https://generativelanguage.googleapis.com/v1beta/models/'
            f'gemini-2.5-flash:generateContent?key={gemini_key}'
        )
        req = urllib.request.Request(
            url, data=body,
            headers={'Content-Type': 'application/json'},
            method='POST'
        )
        try:
            raw = _call_url(req, timeout=120)
            result = json.loads(raw)
            candidates = result.get('candidates', [])
            if not candidates:
                return self._answer_fallback(question, '', opp_data)
            text = candidates[0].get('content', {}).get('parts', [{}])[0].get('text', '')
            return {'answer': text.strip(), 'source': 'gemini-vision', 'tokens_used': 0, 'tools_used': []}
        except Exception as e:
            _logger.error('Gemini Vision erreur: %s', e)
            return self._answer_fallback(question, '', opp_data)

    # ─────────────────────────────────────────────────────────────────
    #  GEMINI (Function Calling)
    # ─────────────────────────────────────────────────────────────────

    def _answer_gemini(self, question, context, opp_data, history, api_key, env=None):
        prompt = self._build_prompt(question, context, opp_data)
        messages = []
        if history:
            for msg in history[-6:]:
                role = 'user' if msg.get('role') == 'user' else 'model'
                content = msg.get('content', '')
                if content:
                    messages.append({'role': role, 'parts': [{'text': content}]})

        messages.append({'role': 'user', 'parts': [{'text': prompt}]})
        tools_used = []

        payload = {
            'system_instruction': {'parts': [{'text': SYSTEM_PROMPT}]},
            'contents': messages,
            'generationConfig': {
                'temperature':     0.3,
                'maxOutputTokens': 4096,
                'topP':            0.8,
            }
        }
        if env:
            payload['tools'] = OPP_TOOLS_GEMINI

        body = json.dumps(payload).encode('utf-8')
        req = urllib.request.Request(
            GEMINI_URL.format(key=api_key),
            data=body,
            headers={'Content-Type': 'application/json'},
            method='POST'
        )

        try:
            result = json.loads(_call_url(req, timeout=45))

            candidates = result.get('candidates', [])
            if not candidates:
                return self._answer_fallback(question, context, opp_data)

            parts = candidates[0].get('content', {}).get('parts', [])
            if not parts:
                return self._answer_fallback(question, context, opp_data)

            # Traitement d'un appel de fonction
            function_call = parts[0].get('functionCall')
            if function_call and env:
                func_name = function_call.get('name')
                func_args = function_call.get('args', {})
                _logger.info("Gemini: functionCall detecte: %s(%s)", func_name, func_args)

                tool_res = self._execute_tool(func_name, func_args, env)
                tools_used.append({
                    "name": func_name,
                    "args": func_args,
                    "status": "success" if "error" not in tool_res else "error"
                })

                messages.append({
                    'role': 'model',
                    'parts': [{'functionCall': {'name': func_name, 'args': func_args}}]
                })
                messages.append({
                    'role': 'function',
                    'parts': [{
                        'functionResponse': {
                            'name': func_name,
                            'response': {'output': tool_res}
                        }
                    }]
                })

                second_payload = {
                    'system_instruction': {'parts': [{'text': SYSTEM_PROMPT}]},
                    'contents': messages,
                    'tools': OPP_TOOLS_GEMINI,
                    'generationConfig': {
                        'temperature':     0.3,
                        'maxOutputTokens': 4096,
                    }
                }

                second_body = json.dumps(second_payload).encode('utf-8')
                second_req = urllib.request.Request(
                    GEMINI_URL.format(key=api_key),
                    data=second_body,
                    headers={'Content-Type': 'application/json'},
                    method='POST'
                )

                second_result = json.loads(_call_url(second_req, timeout=45))
                sec_candidates = second_result.get('candidates', [])
                if sec_candidates:
                    sec_parts = sec_candidates[0].get('content', {}).get('parts', [])
                    if sec_parts:
                        text = sec_parts[0].get('text', '')
                        return {
                            'answer': text.strip(),
                            'source': 'gemini',
                            'tokens_used': 0,
                            'tools_used': tools_used
                        }

            # Cas normal sans function call
            text = parts[0].get('text', '')
            return {
                'answer': text.strip(),
                'source': 'gemini',
                'tokens_used': 0,
                'tools_used': tools_used
            }

        except urllib.error.HTTPError as he:
            if he.code == 429:
                _logger.warning("LLM Gemini: quota dépassé après retries (HTTP 429), bascule fallback.")
                res = self._answer_fallback(question, context, opp_data)
                res['answer'] = (
                    "⚠️ **[Quota API Gemini temporairement dépassé (Limites de requêtes)]**\n\n"
                    "Le moteur de recherche IA Gemini est temporairement saturé ou a atteint sa limite de requêtes gratuite.\n"
                    "Affichage des résultats à l'aide de l'analyse locale intégrée :\n\n"
                    + res['answer']
                )
                return res
            _logger.exception('LLM Gemini HTTP erreur: %s', he)
            return self._answer_fallback(question, context, opp_data)
        except Exception as e:
            _logger.exception('LLM Gemini erreur: %s', e)
            return self._answer_fallback(question, context, opp_data)

    # ─────────────────────────────────────────────────────────────────
    #  OPENAI (Tool Calling)
    # ─────────────────────────────────────────────────────────────────

    def _answer_openai(self, question, context, opp_data, history, api_key, env=None):
        prompt = self._build_prompt(question, context, opp_data)
        messages = [{'role': 'system', 'content': SYSTEM_PROMPT}]
        if history:
            for msg in history[-6:]:
                role = msg.get('role', 'user')
                content = msg.get('content', '')
                if content:
                    messages.append({'role': role, 'content': content})
        messages.append({'role': 'user', 'content': prompt})

        payload = {
            'model':       'gpt-4o-mini',
            'messages':    messages,
            'temperature': 0.3,
            'max_tokens':  1024,
        }
        if env:
            payload['tools'] = OPP_TOOLS_OPENAI

        body = json.dumps(payload).encode('utf-8')
        req = urllib.request.Request(
            OPENAI_URL, data=body,
            headers={
                'Content-Type':  'application/json',
                'Authorization': f'Bearer {api_key}',
            },
            method='POST'
        )

        tools_used = []
        try:
            result = json.loads(_call_url(req, timeout=45))

            message_res = result['choices'][0]['message']
            tool_calls = message_res.get('tool_calls')

            if tool_calls and env:
                messages.append(message_res)
                for tc in tool_calls:
                    func_name = tc['function']['name']
                    func_args = json.loads(tc['function']['arguments'])
                    _logger.info("OpenAI: toolCall detecte: %s(%s)", func_name, func_args)

                    tool_res = self._execute_tool(func_name, func_args, env)
                    tools_used.append({
                        "name": func_name,
                        "args": func_args,
                        "status": "success" if "error" not in tool_res else "error"
                    })

                    messages.append({
                        'role': 'tool',
                        'tool_call_id': tc['id'],
                        'name': func_name,
                        'content': json.dumps(tool_res)
                    })

                second_payload = {
                    'model':       'gpt-4o-mini',
                    'messages':    messages,
                    'temperature': 0.3,
                    'max_tokens':  1024,
                }
                second_body = json.dumps(second_payload).encode('utf-8')
                second_req = urllib.request.Request(
                    OPENAI_URL, data=second_body,
                    headers={
                        'Content-Type':  'application/json',
                        'Authorization': f'Bearer {api_key}',
                    },
                    method='POST'
                )

                second_result = json.loads(_call_url(second_req, timeout=45))
                text = second_result['choices'][0]['message']['content']
                tokens = second_result.get('usage', {}).get('total_tokens', 0)
                return {
                    'answer': text.strip(),
                    'source': 'openai',
                    'tokens_used': tokens,
                    'tools_used': tools_used
                }

            text = message_res['content']
            tokens = result.get('usage', {}).get('total_tokens', 0)
            return {
                'answer': text.strip(),
                'source': 'openai',
                'tokens_used': tokens,
                'tools_used': tools_used
            }

        except urllib.error.HTTPError as he:
            if he.code == 429:
                _logger.warning("LLM OpenAI: quota dépassé après retries (HTTP 429), bascule fallback.")
                res = self._answer_fallback(question, context, opp_data)
                res['answer'] = (
                    "⚠️ **[Quota API OpenAI temporairement dépassé (Limites de requêtes)]**\n\n"
                    "Le moteur de recherche IA OpenAI est temporairement saturé ou a atteint sa limite de requêtes.\n"
                    "Affichage des résultats à l'aide de l'analyse locale intégrée :\n\n"
                    + res['answer']
                )
                return res
            _logger.error('LLM OpenAI HTTP error: %s', he)
            return self._answer_fallback(question, context, opp_data)
        except Exception as e:
            _logger.error('LLM OpenAI erreur: %s', e)
            return self._answer_fallback(question, context, opp_data)

    # ─────────────────────────────────────────────────────────────────
    #  EXÉCUTION DES OUTILS ODOO (Backend Agent)
    # ─────────────────────────────────────────────────────────────────

    def _execute_tool(self, name, args, env):
        if not env:
            return {"error": "L'environnement Odoo n'est pas disponible."}
        try:
            if name == "search_opportunities":
                domain = []
                if args.get("domaine"):
                    domain.append(("domaine", "=", args["domaine"]))
                if args.get("client"):
                    domain.append(("client", "ilike", args["client"]))
                if args.get("statut"):
                    domain.append(("statut", "=", args["statut"]))
                if args.get("budget_min"):
                    domain.append(("budget_estime", ">=", float(args["budget_min"])))
                if args.get("budget_max"):
                    domain.append(("budget_estime", "<=", float(args["budget_max"])))

                opps = env["sgao.opportunite"].sudo().search_read(
                    domain,
                    ["id", "reference", "objet", "client", "budget_estime", "statut", "date_remise"],
                    limit=15
                )
                results = []
                for opp in opps:
                    results.append({
                        "id": opp["id"],
                        "reference": opp["reference"] or "—",
                        "objet": opp["objet"] or "—",
                        "client": opp["client"] or "—",
                        "budget": opp["budget_estime"] or 0,
                        "statut": opp["statut"] or "—",
                        "date_remise": str(opp["date_remise"]) if opp["date_remise"] else "—"
                    })
                return {"opportunities": results}

            elif name == "get_opportunity_details":
                opp_id = args.get("opp_id")
                reference = args.get("reference")
                opp = None
                if opp_id:
                    opp = env["sgao.opportunite"].sudo().browse(int(opp_id))
                elif reference:
                    opp = env["sgao.opportunite"].sudo().search([("reference", "=", reference)], limit=1)

                if not opp or not opp.exists():
                    return {"error": "Opportunité non trouvée."}

                return {
                    "id": opp.id,
                    "reference": opp.reference or "—",
                    "code_affaire": opp.code_affaire or "—",
                    "objet": opp.objet or "—",
                    "client": opp.client or "—",
                    "budget": opp.budget_estime or 0,
                    "devise": opp.devise or "MAD",
                    "statut": opp.statut or "—",
                    "date_remise": str(opp.date_remise) if opp.date_remise else "—",
                    "domaine": opp.domaine or "—",
                    "financement": opp.financement or "—",
                    "responsable": opp.responsable_offre_id.name if opp.responsable_offre_id else "—",
                    "evaluateur": opp.evaluateur_id.name if opp.evaluateur_id else "—",
                    "description": opp.description or "—",
                    "observations": opp.commentaire or "—"
                }

            elif name == "get_fiche_analyse_details":
                opp_id = args.get("opp_id")
                fiches = env["sgao.fiche.analyse.dao"].sudo().search([("opportunite_id", "=", int(opp_id))])
                if not fiches:
                    return {"error": "Aucune fiche d'analyse trouvée."}
                results = []
                for f in fiches:
                    results.append({
                        "id": f.id,
                        "reference": f.reference or "—",
                        "pole": f.pole_id.name if f.pole_id else "—",
                        "decision_evaluateur": f.decision or "—",
                        "decision_ro": f.decision_ro or "—",
                        "justification_evaluateur": f.justification or "—",
                        "justification_ro": f.justification_ro or "—",
                        "observations_rc_cps": f.observations_rc_cps or "—",
                        "faisabilite": f.etude_faisabilite or "—",
                        "equipe_proposee": f.equipe_proposee or "—",
                        "planning": f.planning_execution or "—"
                    })
                return {"fiches_analyse": results}

            elif name == "get_opportunity_risks":
                opp_id = args.get("opp_id")
                risques = env["sgao.risque"].sudo().search_read(
                    [("opportunite_id", "=", int(opp_id))],
                    ["id", "code", "description", "criticite", "impact", "mitigation"]
                )
                return {"risks": risques}

            else:
                return {"error": f"Outil '{name}' inconnu."}

        except Exception as e:
            _logger.exception("Erreur lors de l'exécution de l'outil %s: %s", name, e)
            return {"error": str(e)}

    # ─────────────────────────────────────────────────────────────────
    #  FALLBACK & PROMPT BUILDER
    # ─────────────────────────────────────────────────────────────────

    def _answer_fallback(self, question, context, opp_data):
        # Pas de contexte et pas de données : service indisponible
        if not context and not opp_data:
            return {
                'answer': (
                    "Le service IA est momentanément indisponible.\n"
                    "Vérifiez votre connexion ou réessayez dans quelques instants."
                ),
                'source': 'fallback',
                'tokens_used': 0,
                'tools_used': []
            }

        # Pas de contexte mais des données d'opportunité
        if not context:
            return {
                'answer': (
                    "Je n'ai pas accès aux documents DAO pour cette opportunité. "
                    "Veuillez importer les fichiers RC/CPS pour activer l'analyse."
                ),
                'source': 'fallback',
                'tokens_used': 0,
                'tools_used': []
            }

        q_words = set(re.findall(r'[a-zàâäéèêëîïôùûüç]+', question.lower()))
        q_words -= {'le', 'la', 'les', 'de', 'du', 'des', 'un', 'une', 'et', 'en', 'est', 'que', 'qui'}

        sentences = re.split(r'[.!?\n]+', context)
        scored = []
        for sent in sentences:
            s_lower = sent.lower()
            score = sum(1 for w in q_words if w in s_lower)
            if score > 0:
                scored.append((score, sent.strip()))

        scored.sort(key=lambda x: x[0], reverse=True)
        relevant = [s for _, s in scored[:5] if len(s) > 20]

        if relevant:
            answer = "D'après les documents DAO disponibles :\n\n"
            answer += '\n'.join(f'• {s}' for s in relevant)
        else:
            answer = (
                f"Je n'ai pas trouvé d'information directe sur « {question} » "
                "dans les documents DAO disponibles.\n\n"
                "Suggestion : reformulez la question en utilisant des termes "
                "présents dans le RC ou le CPS."
            )

        return {'answer': answer, 'source': 'fallback', 'tokens_used': 0, 'tools_used': []}

    def _build_prompt(self, question, context, opp_data):
        parts = []
        if opp_data:
            parts.append(
                f"ID Opportunité : {opp_data.get('id', '—')}\n"
                f"Référence : {opp_data.get('reference', '—')}\n"
                f"Objet : {opp_data.get('objet', '—')}\n"
                f"Client : {opp_data.get('client', '—')}\n"
                f"Budget estimé : {opp_data.get('budget_estime', 0):,.0f} MAD\n"
                f"Date limite : {opp_data.get('date_remise', '—')}\n"
            )
        if context:
            parts.append(f"=== EXTRAITS DOCUMENTS DAO ===\n{context}\n=== FIN EXTRAITS ===\n")
        parts.append(f"Question : {question}")
        return '\n\n'.join(parts)