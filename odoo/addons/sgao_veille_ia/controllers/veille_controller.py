import json
import logging
import threading

from odoo import http, fields
from odoo.http import request
from odoo.addons.sgao_veille_ia.services.veille_service import VeilleService

_logger = logging.getLogger('sgao.veille_ia.controller')

# ─── État global du sync en cours ────────────────────────────────────────────
# Partagé entre les requêtes pour savoir si un sync tourne déjà.
_SYNC_STATE = {
    'running': False,
    'created': 0,
    'error':   None,
    'done':    False,
}
_SYNC_LOCK = threading.Lock()


class SgaoVeilleController(http.Controller):
    """
    Contrôleur REST — Veille IA SGAO.

    Endpoints :
      POST /sgao/veille/sync         → lance une synchronisation manuelle (async)
      GET  /sgao/veille/sync_status  → état du sync en cours
      GET  /sgao/veille/list         → retourne les entrées de veille paginées
      GET  /sgao/veille/<id>/data    → détail + documents base64 (RC/CPS)
      POST /sgao/veille/<id>/import  → importe comme opportunité
      POST /sgao/veille/<id>/scrape  → scrape les documents DAO depuis l'URL source
      GET  /sgao/veille/suggest      → recommandations IA pour l'utilisateur courant

    Sources supportées : 'portail_ao', 'maroc_business'.
    """

    ALLOWED_SOURCES = {'portail_ao', 'maroc_business'}

    # ── Synchronisation (asynchrone) ──────────────────────────────────

    @http.route('/sgao/veille/sync', type='jsonrpc', auth='user',
                methods=['POST'], csrf=False)
    def sync_veille(self, **kw):
        """
        Lance une synchronisation manuelle en arrière-plan.
        Répond IMMÉDIATEMENT au navigateur avec status='started'
        pour éviter le timeout ERR_EMPTY_RESPONSE.
        Le frontend poll /sgao/veille/sync_status pour suivre l'avancement.
        """
        global _SYNC_STATE

        if not request.env.user.has_group('sgao_base.group_veilleur_opp'):
            return {'status': 'error', 'message': 'Accès refusé'}

        # Si un sync tourne déjà, on le signale sans en lancer un second
        if _SYNC_STATE.get('running'):
            return {
                'status':  'running',
                'message': 'Synchronisation déjà en cours…',
            }

        requested = kw.get('sources') or ['portail_ao']
        sources   = [s for s in requested if s in self.ALLOWED_SOURCES]
        if not sources:
            return {
                'status':  'error',
                'message': f"Sources invalides. Sources acceptées : {', '.join(sorted(self.ALLOWED_SOURCES))}",
            }

        # Réinitialiser l'état
        with _SYNC_LOCK:
            _SYNC_STATE['running'] = True
            _SYNC_STATE['created'] = 0
            _SYNC_STATE['error']   = None
            _SYNC_STATE['done']    = False

        # Capturer les variables nécessaires avant de quitter le contexte de la requête
        registry = request.env.registry
        db_name  = request.env.cr.dbname
        uid      = request.env.uid
        context  = dict(request.env.context)

        def _bg_sync():
            global _SYNC_STATE
            try:
                import odoo
                with registry.cursor() as cr:
                    env = odoo.api.Environment(cr, uid, context)
                    svc = VeilleService(env)
                    created, errors = svc.run_full_sync(sources=sources)
                    cr.commit()
                with _SYNC_LOCK:
                    _SYNC_STATE['created'] = created
                    _SYNC_STATE['error']   = errors[0] if errors else None
                    _SYNC_STATE['done']    = True
                    _SYNC_STATE['running'] = False
                _logger.info('sync_veille bg: terminé — %d entrée(s) créée(s)', created)
            except Exception as e:
                _logger.exception('sync_veille bg error: %s', e)
                with _SYNC_LOCK:
                    _SYNC_STATE['error']   = str(e)
                    _SYNC_STATE['done']    = True
                    _SYNC_STATE['running'] = False

        t = threading.Thread(target=_bg_sync, daemon=True)
        t.start()

        # Réponse immédiate — le frontend va poller /sync_status
        return {
            'status':  'started',
            'message': '⏳ Synchronisation lancée… Les nouvelles offres apparaîtront dans quelques minutes.',
        }

    # ── Statut du sync en cours ───────────────────────────────────────

    @http.route('/sgao/veille/sync_status', type='jsonrpc', auth='user',
                methods=['POST'], csrf=False)
    def sync_status(self, **kw):
        """
        Retourne l'état du sync en cours.
        Appelé par le frontend toutes les 5 secondes après un /sync.
        """
        global _SYNC_STATE
        state = dict(_SYNC_STATE)

        if state['running']:
            return {'status': 'running', 'message': '⏳ Synchronisation en cours…'}

        if state['done']:
            # Reset pour le prochain sync
            with _SYNC_LOCK:
                _SYNC_STATE['done'] = False

            if state['error']:
                return {
                    'status':  'warning',
                    'created': state['created'],
                    'message': f"{state['created']} AO créé(s). Avertissement : {state['error']}",
                }
            return {
                'status':  'ok',
                'created': state['created'],
                'message': f"{state['created']} nouvelle(s) opportunité(s) détectée(s)",
            }

        # Pas de sync en cours et rien de terminé récemment
        return {'status': 'idle'}

    # ── Statut général ────────────────────────────────────────────────

    @http.route('/sgao/veille/status', type='http', auth='user',
                methods=['GET'], csrf=False)
    def veille_status(self, **kw):
        """Retourne la date de dernière sync et le nombre d'AO en base."""
        import json as _json
        from odoo.http import Response
        try:
            cfg = request.env['sgao.config'].sudo().get_instance()
            total = request.env['sgao.veille'].sudo().search_count(
                [('statut', 'not in', ['supprime'])]
            )
            data = {
                'status':        'ok',
                'last_sync':     cfg.last_sync_veille.isoformat() if cfg.last_sync_veille else None,
                'sync_source':   cfg.sync_source or '',
                'sync_created':  cfg.sync_created or 0,
                'total_veilles': total,
                'sync_running':  _SYNC_STATE.get('running', False),
            }
        except Exception as e:
            data = {'status': 'error', 'message': str(e)}
        return Response(_json.dumps(data), content_type='application/json')

    # ── Retry RC/CPS ─────────────────────────────────────────────────

    @http.route('/sgao/veille/<int:veille_id>/retry_docs', type='jsonrpc',
                auth='user', methods=['POST'], csrf=False)
    def retry_docs(self, veille_id, **kw):
        """Relance le téléchargement des documents RC/CPS pour un AO (mode async)."""
        try:
            veille = request.env['sgao.veille'].sudo().browse(veille_id)
            if not veille.exists():
                return {'status': 'error', 'message': 'AO introuvable'}
            if not veille.lien_source:
                return {'status': 'error', 'message': 'Aucun lien source pour cet AO'}

            url      = veille.lien_source
            registry = request.env.registry
            uid      = request.env.uid
            context  = dict(request.env.context)
            vid      = veille_id

            def _bg():
                try:
                    import odoo
                    with registry.cursor() as cr:
                        env = odoo.api.Environment(cr, uid, context)
                        svc  = VeilleService(env)
                        docs = svc.extract_dao_documents(url)
                        v    = env['sgao.veille'].sudo().browse(vid)
                        added = 0
                        if docs.get('rc') and not v.has_rc:
                            v._ajouter_piece_ged(docs.get('rc_name', 'RC.pdf'), docs['rc'])
                            added += 1
                        if docs.get('cps') and not v.has_cps:
                            v._ajouter_piece_ged(docs.get('cps_name', 'CPS.pdf'), docs['cps'])
                            added += 1
                        cr.commit()
                        _logger.info('retry_docs bg: %d doc(s) ajouté(s) pour veille %d', added, vid)
                except Exception as e:
                    _logger.exception('retry_docs bg error: %s', e)

            threading.Thread(target=_bg, daemon=True).start()

            return {
                'status':  'ok',
                'added':   0,
                'has_rc':  veille.has_rc,
                'has_cps': veille.has_cps,
                'message': '⏳ Récupération en cours… Actualisez dans 2-3 minutes.',
            }
        except Exception as e:
            _logger.exception('retry_docs error: %s', e)
            return {'status': 'error', 'message': str(e)}

    # ── Liste paginée ─────────────────────────────────────────────────

    @http.route('/sgao/veille/list', type='http', auth='user',
                methods=['GET'], csrf=False)
    def list_veille(self, limit=30, offset=0, source=None, domaine=None,
                    statut=None, **kw):
        """Retourne les entrées de veille filtrées et paginées."""
        try:
            limit  = min(int(limit), 100)
            offset = int(offset)
            domain = [('statut', '!=', 'ignore')]
            if source:
                if source not in self.ALLOWED_SOURCES:
                    return request.make_json_response({
                        'status': 'error',
                        'message': f"Source inconnue : {source}"
                    })
                domain.append(('source', '=', source))
            if domaine:
                domain.append(('domaine', '=', domaine))
            if statut:
                domain.append(('statut', '=', statut))

            Model   = request.env['sgao.veille']
            total   = Model.search_count(domain)
            records = Model.search_read(
                domain,
                fields=['id', 'name', 'source', 'type_ao', 'domaine', 'client',
                        'score_pertinence', 'budget_estime', 'budget_estime_float',
                        'date_remise', 'delai_restant', 'statut',
                        'has_rc', 'has_cps', 'lien_source', 'is_bailleur',
                        'nom_bailleur', 'opportunite_id'],
                limit=limit, offset=offset,
                order='score_pertinence desc, date_detection desc'
            )
            return request.make_json_response({
                'status': 'ok',
                'total':  total,
                'items':  records,
            })
        except Exception as e:
            _logger.exception('Veille list error: %s', e)
            return request.make_json_response({'status': 'error', 'message': str(e)})

    # ── Détail + documents ────────────────────────────────────────────

    @http.route('/sgao/veille/<int:veille_id>/data', type='http',
                auth='user', methods=['GET'], csrf=False)
    def veille_data(self, veille_id, **kw):
        """Retourne le détail d'une entrée de veille + documents RC/CPS en base64."""
        try:
            veille = request.env['sgao.veille'].browse(veille_id)
            if not veille.exists():
                return request.make_json_response(
                    {'status': 'error', 'message': 'Entrée introuvable'}, status=404
                )

            ai_data = {}
            if veille.ai_extracted_data:
                try:
                    ai_data = json.loads(veille.ai_extracted_data)
                except Exception:
                    pass

            rc_b64   = None
            cps_b64  = None
            rc_name  = veille.doc_rc_name  or 'RC.pdf'
            cps_name = veille.doc_cps_name or 'CPS.pdf'

            rc_att = veille.rc_ids[:1]
            if rc_att:
                rc_b64 = rc_att.datas.decode() if rc_att.datas else None

            cps_att = veille.cps_ids[:1]
            if cps_att:
                cps_b64 = cps_att.datas.decode() if cps_att.datas else None

            return request.make_json_response({
                'status':  'ok',
                'id':      veille.id,
                'name':    veille.name,
                'source':  veille.source,
                'score':   veille.score_pertinence,
                'has_rc':  veille.has_rc,
                'has_cps': veille.has_cps,
                'doc_rc':  rc_b64,
                'doc_cps': cps_b64,
                'doc_rc_name':  rc_name,
                'doc_cps_name': cps_name,
                'ai_data': ai_data,
                'budget_estime_float': veille.budget_estime_float or 0.0,
                'date_remise':    str(veille.date_remise) if veille.date_remise else None,
                'lien_source':    veille.lien_source or '',
                'description':    veille.description or '',
            })
        except Exception as e:
            _logger.exception('Veille data error: %s', e)
            return request.make_json_response({'status': 'error', 'message': str(e)})

    # ── Import → Opportunité ──────────────────────────────────────────

    @http.route('/sgao/veille/<int:veille_id>/import', type='jsonrpc',
                auth='user', methods=['POST'], csrf=False)
    def import_veille(self, veille_id, **kw):
        """Importe l'entrée de veille comme opportunité sgao.opportunite."""
        if not request.env.user.has_group('sgao_base.group_veilleur_opp'):
            return {'status': 'error', 'message': 'Accès refusé'}
        try:
            veille = request.env['sgao.veille'].browse(veille_id)
            if not veille.exists():
                return {'status': 'error', 'message': 'Entrée introuvable'}
            if veille.statut == 'importe':
                return {'status': 'error', 'message': 'Déjà importé',
                        'opp_id': veille.opportunite_id.id}
            veille.action_importer()
            opp = veille.opportunite_id
            return {
                'status':    'ok',
                'opp_id':    opp.id,
                'reference': opp.reference,
                'message':   f'Opportunité {opp.reference} créée',
            }
        except Exception as e:
            _logger.exception('Veille import error: %s', e)
            return {'status': 'error', 'message': str(e)}

    # ── Scraping documents ─────────────────────────────────────────────

    @http.route('/sgao/veille/<int:veille_id>/scrape', type='jsonrpc',
                auth='user', methods=['POST'], csrf=False)
    def scrape_dao(self, veille_id, **kw):
        """
        Lance le scraping des documents DAO (RC/CPS) depuis l'URL source.
        """
        if not request.env.user.has_group('sgao_base.group_veilleur_opp'):
            return {'status': 'error', 'message': 'Accès refusé'}
        try:
            veille = request.env['sgao.veille'].browse(veille_id)
            if not veille.exists():
                return {'status': 'error', 'message': 'Entrée introuvable'}
            if not veille.lien_source:
                return {'status': 'error', 'message': 'Aucun lien source défini'}

            svc  = VeilleService(request.env)
            docs = svc.extract_dao_documents(veille.lien_source)

            if docs.get('rc'):
                veille._ajouter_piece_ged(docs.get('rc_name', 'RC.pdf'), docs['rc'])
            if docs.get('cps'):
                veille._ajouter_piece_ged(docs.get('cps_name', 'CPS.pdf'), docs['cps'])

            return {
                'status':  'ok',
                'has_rc':  bool(docs.get('rc')),
                'has_cps': bool(docs.get('cps')),
                'message': (
                    f"RC={'✓' if docs.get('rc') else '✗'} — "
                    f"CPS={'✓' if docs.get('cps') else '✗'}"
                ),
            }
        except Exception as e:
            _logger.exception('Veille scrape error: %s', e)
            return {'status': 'error', 'message': str(e)}

    # ── Recommandations ────────────────────────────────────────────────

    @http.route('/sgao/veille/suggest', type='http', auth='user',
                methods=['GET'], csrf=False)
    def suggest(self, limit=10, **kw):
        """Retourne les meilleures opportunités non encore importées."""
        try:
            records = request.env['sgao.veille'].search_read(
                [('statut', '=', 'nouveau'), ('score_pertinence', '>=', 70)],
                fields=['id', 'name', 'source', 'domaine', 'score_pertinence',
                        'budget_estime', 'date_remise', 'has_rc', 'has_cps'],
                limit=int(limit),
                order='score_pertinence desc'
            )
            return request.make_json_response({'status': 'ok', 'items': records})
        except Exception as e:
            return request.make_json_response({'status': 'error', 'message': str(e)})

    # ── Réparation forcée des fiches ─────────────────────────────────

    @http.route('/sgao/fiche/repair', type='jsonrpc', auth='user',
                methods=['POST'], csrf=False)
    def repair_fiches(self, **kw):
        try:
            FicheDAO = request.env['sgao.fiche.analyse.dao'].sudo()
            ParticipationPole = request.env['sgao.participation.pole'].sudo()

            GO_STATES = ['en_attente_ro', 'validee_ro', 'a_valider_budget',
                         'validee_budget', 'en_attente_ro_signature',
                         'en_attente_dg_signature', 'valide']

            repaired = 0

            fiches_go = FicheDAO.search([
                ('statut_circuit', 'in', ['brouillon', 'en_attente_evaluateur']),
                ('decision', '=', 'go'),
            ])
            for f in fiches_go:
                f.write({'statut_circuit': 'en_attente_ro'})
                if f.participation_id:
                    f.participation_id.write({'statut': 'a_valider'})
                repaired += 1

            fiches_nogo = FicheDAO.search([
                ('statut_circuit', 'in', ['brouillon', 'en_attente_evaluateur']),
                ('decision', '=', 'nogo'),
            ])
            for f in fiches_nogo:
                f.write({'statut_circuit': 'rejete_ro'})
                if f.participation_id:
                    f.participation_id.write({'statut': 'rejete'})
                repaired += 1

            fiches_missing = FicheDAO.search([
                ('statut_circuit', 'in', GO_STATES),
                ('decision', 'in', [False, '']),
            ])
            if fiches_missing:
                fiches_missing.write({'decision': 'go'})
                repaired += len(fiches_missing)

            parts_bloquees = ParticipationPole.search([
                ('statut', '=', 'affecte_evaluateur'),
                ('fiche_id.statut_circuit', '=', 'en_attente_ro'),
            ])
            if parts_bloquees:
                parts_bloquees.write({'statut': 'a_valider'})

            fiches_sans_lien = FicheDAO.search([
                ('participation_id', '!=', False),
                ('participation_id.fiche_id', '=', False),
            ])
            for f in fiches_sans_lien:
                f.participation_id.write({'fiche_id': f.id})

            fiches_orphelines = FicheDAO.search([
                ('participation_id', '=', False),
                ('opportunite_id', '!=', False),
                ('statut_circuit', '!=', 'brouillon'),
            ])
            for f_orpha in fiches_orphelines:
                parts = ParticipationPole.search([
                    ('opportunite_id', '=', f_orpha.opportunite_id.id),
                    ('fiche_id', '!=', False),
                ])
                target_part = parts.filtered(lambda p: p.fiche_id.statut_circuit == 'brouillon')[:1]
                if target_part:
                    target_fiche = target_part.fiche_id
                    target_fiche.write({
                        'decision': f_orpha.decision,
                        'justification': f_orpha.justification,
                        'observations_rc_cps': f_orpha.observations_rc_cps,
                        'etude_faisabilite': f_orpha.etude_faisabilite,
                        'equipe_proposee': f_orpha.equipe_proposee,
                        'planning_execution': f_orpha.planning_execution,
                        'statut_circuit': f_orpha.statut_circuit,
                        'date_signature_evaluateur': f_orpha.date_signature_evaluateur,
                        'evaluateur_signe_id': f_orpha.evaluateur_signe_id.id if f_orpha.evaluateur_signe_id else False,
                    })
                    risques = request.env['sgao.risque'].sudo().search([('fiche_id', '=', f_orpha.id)])
                    if risques:
                        risques.write({'fiche_id': target_fiche.id})
                    target_part.write({'statut': 'a_valider'})
                    f_orpha.unlink()
                    repaired += 1

            _logger.info('repair_fiches: %d fiche(s) corrigée(s)', repaired)
            return {'status': 'ok', 'repaired': repaired}

        except Exception as e:
            _logger.exception('repair_fiches error: %s', e)
            return {'status': 'error', 'message': str(e)}

    # ── Soumission fiche évaluateur ──────────────────────────────────

    @http.route('/sgao/fiche/submit', type='jsonrpc', auth='user',
                methods=['POST'], csrf=False)
    def submit_fiche(self, fiche_id=None, decision='go', justification='', **kw):
        if not fiche_id:
            return {'status': 'error', 'message': 'fiche_id manquant'}
        if decision not in ('go', 'nogo'):
            return {'status': 'error', 'message': 'Decision invalide'}
        try:
            env   = request.env
            fiche = env['sgao.fiche.analyse.dao'].sudo().browse(fiche_id)

            if not fiche.exists():
                return {'status': 'error', 'message': f'Fiche {fiche_id} introuvable'}

            new_statut = 'en_attente_ro' if decision == 'go' else 'rejete_ro'
            if fiche.statut_circuit == new_statut:
                return {'status': 'ok', 'message': 'Déjà soumise', 'statut': fiche.statut_circuit}

            fiche.action_soumettre_decision(
                decision=decision,
                justification=justification or None,
            )

            fiche.invalidate_recordset()
            if fiche.participation_id:
                fiche.participation_id.invalidate_recordset()

            _logger.info('submit_fiche: fiche %s → %s (decision=%s)', fiche_id, fiche.statut_circuit, decision)
            return {'status': 'ok', 'statut': fiche.statut_circuit, 'decision': decision}

        except Exception as e:
            _logger.exception('submit_fiche error: %s', e)
            return {'status': 'error', 'message': str(e)}