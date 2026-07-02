/** @odoo-module **/
// [FIX] Import utilitaires partagés — supprime les helpers dupliqués localement
import { fmt, urgCls, fmtDate, enrichOpp, statutLabel, statutCls, statutPillCls, budgetPillCls, initiales, fmtDevise, fmtDeviseCourt} from "./sgao_utils";
/**
 * SGAO — SgaoEvaluateur (Évaluateur Opportunité / Ingénieur)
 * Composant OWL principal — router 5 écrans :
 *   - EvEcranListe      : Liste des opportunités affectées + KPIs
 *   - EvEcranDetail     : Détail complet d'une opportunité + Dossier DAO
 *   - EvEcranFiche      : Fiche Analyse DAO (formulaire complet + risques + GO/NOGO)
 *   - EvEcranSignature  : Signature électronique des fiches
 *   - EvEcranChatbot    : Assistant IA SGAO pour analyse du dossier
 *   - SgaoEvaluateur    : Composant racine (action client "sgao_evaluateur_view")
 *
 * CORRECTIONS v2 :
 *   - "name" remplacé par "objet" partout (sgao.opportunite n'a pas de champ name)
 *   - "decision_ro" utilisé à la place du champ inexistant
 *   - "visite_obligatoire" retiré (champ inexistant → utiliser date_visite)
 *   - action_signer_cd() appelée via orm.call sur sgao.opportunite
 */

import { Component, useState, onWillStart, onWillUpdateProps, useRef, markup } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { registry } from "@web/core/registry";
import { session } from "@web/session";
import { user } from "@web/core/user";

function sgaoLog(message) {
    console.log("SGAO LOG:", message);
    fetch('/sgao/js_log', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ jsonrpc: '2.0', params: { message: message } })
    }).catch(err => {});
}

sgaoLog("SgaoEvaluateur.js module loaded at top");

// [GED] Helpers DAO
/* ══════════════════════════════════════════════════════
   ÉCRAN 1 — Liste des opportunités affectées
══════════════════════════════════════════════════════ */

// [GED] Helpers DAO
function guessDaoType(name) {
  const t = (name||'').toLowerCase();
  if (['rc','reglement','règlement','consultation'].some(p=>t.includes(p))) return 'rc';
  if (['cps','prescriptions','special','cahier'].some(p=>t.includes(p))) return 'cps';
  if (['acte','engagement'].some(p=>t.includes(p))) return 'acte';
  if (['bpu','bordereau','prix'].some(p=>t.includes(p))) return 'bpu';
  if (['cca','clauses administratives'].some(p=>t.includes(p))) return 'cca';
  return 'autre';
}
function buildDaoByType(attachments) {
  const byType={rc:null,cps:null,acte:null,bpu:null,cca:null};
  for(const att of(attachments||[])){const type=guessDaoType(att.name);if(type in byType&&!byType[type])byType[type]=att;}
  const otherAttachments = (attachments || []).filter(att => att.id !== byType.rc?.id && att.id !== byType.cps?.id);
  return {
    dao_rc:byType.rc?byType.rc.id:false,dao_rc_name:byType.rc?byType.rc.name:false,
    dao_cps:byType.cps?byType.cps.id:false,dao_cps_name:byType.cps?byType.cps.name:false,
    dao_acte:byType.acte?byType.acte.id:false,dao_acte_name:byType.acte?byType.acte.name:false,
    dao_bpu:byType.bpu?byType.bpu.id:false,dao_bpu_name:byType.bpu?byType.bpu.name:false,
    dao_cca:byType.cca?byType.cca.id:false,dao_cca_name:byType.cca?byType.cca.name:false,
    has_rc:!!byType.rc,has_cps:!!byType.cps,
    dao_others: otherAttachments,
  };
}

/* ══ ÉCRAN 0 — Tableau de bord ═══════════════════════════════ */
export class EvEcranDashboard extends Component {
    static template = "sgao_frontend.EvEcranDashboard";
    static props = ["evaluateurUid", "evaluateuruid", "evaluateurNom", "evaluateurnom", "onNavigate", "onOpenDetail", "*"];
    setup() {
        this.orm = useService("orm");
        this.state = useState({ loading: true, kpi: { total: 0, enAnalyse: 0, soumises: 0 }, oppsRecentes: [] });
        onWillStart(() => this._load());
        onWillUpdateProps((nextProps) => {
            const nextUid = nextProps.evaluateurUid || nextProps.evaluateuruid;
            const currentUid = this.props.evaluateurUid || this.props.evaluateuruid;
            if (nextUid && nextUid !== currentUid) {
                this._load(nextUid);
            }
        });
    }
    async _load(forceUid) {
        this.state.loading = true;
        try {
            // Ne jamais utiliser session.uid comme fallback — peut être l'uid admin
            // Le parent (SgaoEvaluateur) résout l'uid correct dans son onWillStart
            const uid = Number(forceUid || this.props.evaluateurUid || this.props.evaluateuruid || 0);
            if (!uid) { this.state.loading = false; return; }
            const domain = ["&", "|", ["evaluateur_id", "=", uid], ["participation_ids.evaluateur_id", "=", uid], ["statut", "in", ["affecte_evaluateur", "a_valider", "a_valider_budget"]]];
            const opps = await this.orm.searchRead("sgao.opportunite", domain,
                ["id","reference","code_affaire","objet","client","statut","jours_restants"],
                { limit: 50, order: "date_remise asc", context: { active_test: false } });
            let enAnalyse = 0, soumises = 0;
            const recentes = [];
            for (const o of opps) {
                const j = o.jours_restants || 0;
                if (o.statut === "affecte_evaluateur") enAnalyse++;
                if (["a_valider","a_valider_budget"].includes(o.statut)) soumises++;
                if (recentes.length < 5) recentes.push({ ...o, jours: j, urgence_cls: urgCls(j), statut_label: statutLabel(o.statut), statut_cls: statutCls(o.statut) });
            }
            this.state.kpi = { total: opps.length, enAnalyse, soumises };
            this.state.oppsRecentes = recentes;
        } catch(e) { console.error("EvDashboard:", e); }
        finally { this.state.loading = false; }
    }
}
export class EvEcranListe extends Component {
    static template = "sgao_frontend.EvEcranListe";

    get _uid() {
        const uid = this.props.evaluateurUid || this.props.evaluateuruid || session.uid || (this.env && this.env.uid);
        return uid ? Number(uid) : null;
    }
    get _nom() { return this.props.evaluateurNom || this.props.evaluateurnom || session.name; }

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.action = useService("action");
        this.state = useState({
            opps: [],
            loading: true,
            filtreStatut: "",
            filtreSearch: "",
            kpi: { total: 0, nouvelles: 0, enEtude: 0, validees: 0 },
            userName: session.name || "Évaluateur",
        });
        onWillStart(() => this._load());
        onWillUpdateProps(nextProps => {
            const nextUid = nextProps.evaluateurUid || nextProps.evaluateuruid;
            const currentUid = this.props.evaluateurUid || this.props.evaluateuruid;
            if (nextUid !== currentUid && nextUid) {
                this._load(nextUid);
            }
        });
    }

    async _load(forceUid) {
        this.state.loading = true;
        try {
            // [FIX-2] Élargir le domaine : montrer toutes les opportunités où l'évaluateur
            // est impliqué (via evaluateur_id legacy OU participation_ids), sans filtrer
            // sur le statut de l'opportunité principale (qui peut être affecte_cd, affecte_ro
            // quand l'évaluateur est contributeur). La record rule serveur garantit la sécurité.
            let uid = forceUid || this._uid;
            if (uid) uid = Number(uid);
            if (!uid) { this.state.loading = false; return; }

            // Tous statuts pertinents pour l'évaluateur (excluant seulement les brouillons/archivés)
            const STATUTS_EVALUATEUR = [
                "affecte_evaluateur", "a_valider", "a_valider_budget",
                "rejete_budget", "affecte_cd", "affecte_ro", "validee"
            ];
            var opps = await this.orm.searchRead(
                "sgao.opportunite",
                ["&",
                 "|", ["evaluateur_id", "=", uid],
                      ["participation_ids.evaluateur_id", "=", uid],
                 ["statut", "in", STATUTS_EVALUATEUR]
                ],
                ["id", "reference", "code_affaire", "objet", "client", "budget_estime", "devise",
                 "date_remise", "jours_restants", "statut", "active"],
                { limit: 100, order: "date_remise asc", context: { active_test: false } }
            );
            this.state.opps = opps.map(function(o) {
                var j = o.jours_restants || 0;
                return Object.assign({}, o, {
                    // Exposer objet comme titre pour les templates
                    titre:         o.objet || "—",
                    budget_fmt:    fmt(o.budget_estime),
                    budget_cls:    budgetPillCls(o.budget_estime),
                    jours:         j,
                    dl_cls:        urgCls(j),
                    date_remise_fmt: fmtDate(o.date_remise),
                    statut_label:  statutLabel(o.statut),
                    statut_cls:    statutPillCls(o.statut),
                    btn_label:     o.statut === "affecte_evaluateur" ? "Analyser"
                                 : ["a_valider","a_valider_budget"].includes(o.statut) ? "⏳ Attente RO"
                                 : o.statut === "validee" ? "✅ Validée"
                                 : "Voir",
                    btn_cls:       o.statut === "affecte_evaluateur"
                        ? "sgao-btn sgao-btn-primary sgao-btn-xs"
                        : ["a_valider","a_valider_budget"].includes(o.statut)
                        ? "sgao-btn sgao-btn-outline sgao-btn-xs"
                        : o.statut === "validee"
                        ? "sgao-btn sgao-btn-xs" + " sgao-btn-green sgao-btn-xs"
                        : "sgao-btn sgao-btn-warn sgao-btn-xs",
                });
            });
            var nouvelles  = this.state.opps.filter(function(o) { return o.statut === "affecte_evaluateur"; }).length;
            var enEtude    = this.state.opps.filter(function(o) { return o.statut === "a_valider"; }).length;
            var attenteRo  = this.state.opps.filter(function(o) { return ["a_valider","a_valider_budget"].includes(o.statut); }).length;
            var validees   = this.state.opps.filter(function(o) { return o.statut === "validee"; }).length;
            Object.assign(this.state.kpi, {
                total: opps.length, nouvelles: nouvelles, enEtude: enEtude, attenteRo: attenteRo, validees: validees,
            });
        } catch (e) {
            console.warn("EvEcranListe._load:", e);
        }
        this.state.loading = false;
    }

    get oppsFiltrees() {
        var list = this.state.opps;
        if (this.state.filtreStatut === "affect")      list = list.filter(function(o) { return o.statut === "affecte_evaluateur"; });
        if (this.state.filtreStatut === "etude")       list = list.filter(function(o) { return o.statut === "a_valider"; });
        if (this.state.filtreStatut === "attente_ro")  list = list.filter(function(o) { return ["a_valider","a_valider_budget"].includes(o.statut); });
        if (this.state.filtreStatut === "valid")       list = list.filter(function(o) { return o.statut === "validee"; });
        if (this.state.filtreSearch) {
            var q = this.state.filtreSearch.toLowerCase();
            list = list.filter(function(o) {
                return (o.objet || "").toLowerCase().includes(q) ||
                       (o.reference || "").toLowerCase().includes(q) ||
                       (o.code_affaire || "").toLowerCase().includes(q) ||
                       (o.client || "").toLowerCase().includes(q);
            });
        }
        return list;
    }

    setFiltre(s)  { this.state.filtreStatut = s; }
    setSearch(ev) { this.state.filtreSearch = ev.target.value; }

    ouvrirDetail(oppId)  { this.props.onNavigate("detail", { detailOppId: Number(oppId), ficheOppId: Number(oppId) }); }
    ouvrirSignature()    { this.props.onNavigate("signature"); }
    ouvrirChatbot()      { this.props.onNavigate("chatbot"); }
}
EvEcranListe.props = {
    onNavigate:     Function,
    onOpenDetail:   { type: Function, optional: true },
    evaluateurUid:  { type: Number, optional: true },
    evaluateuruid:  { type: Number, optional: true },
    evaluateurNom:  { type: String, optional: true },
    evaluateurnom:  { type: String, optional: true },
};


/* ══════════════════════════════════════════════════════
   ÉCRAN 2 — Détail opportunité
══════════════════════════════════════════════════════ */
export class EvEcranDetail extends Component {
    static template = "sgao_frontend.EvEcranDetail";

    get _uid() {
        const uid = this.props.evaluateurUid || this.props.evaluateuruid || session.uid || (this.env && this.env.uid);
        return uid ? Number(uid) : null;
    }

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            opp: null,
            loading: true,
            docActif: "cps",
            participations: [],
        });
        onWillStart(() => this._load());
    }

    async _load() {
        this.state.loading = true;
        // [FIX-A] oppId déclaré AVANT le try pour être accessible dans tous les blocs
        var oppId = this.props.oppId || this.props.oppid;
        if (!oppId) { this.state.loading = false; return; }
        try {
            var [res, participations] = await Promise.all([
                // FIX DETAIL: ajouter uid dans le domaine pour bypasser la record rule
                // qui bloque quand admin impersonne un évaluateur (user.id != evaluateur uid)
                this.orm.searchRead(
                    "sgao.opportunite",
                    ["&", ["id", "=", oppId],
                          "|", ["evaluateur_id", "=", this._uid],
                               ["participation_ids.evaluateur_id", "=", this._uid]],
                    ["id", "reference", "code_affaire", "objet", "description", "client",
                     "budget_estime","devise", "date_remise", "jours_restants", "statut",
                     "financement", "domaine", "type_ao", "source", "pays", "ville", "is_international",
                     "pole_id", "coordinateur_id", "evaluateur_id",
                     "date_publication", "caution_provisoire", "date_visite",
                     "has_rc","has_cps","dao_ids", "create_date"],
                    { context: { active_test: false } }
                ),
                // Charger toutes les participations (pas filtré par uid pour éviter problème impersonation)
                this.orm.searchRead(
                    "sgao.participation.pole",
                    [["opportunite_id","=",oppId]],
                    ["id","pole_id","company_id","role","responsable_offre_id",
                     "coordinateur_id","evaluateur_id","statut","fiche_id","instructions",
                     "division_ids"],
                    { order: "role desc, id asc" }
                ),
            ]);
            if (res.length > 0) {
                var opp = res[0];
                // Chercher MA participation parmi toutes (par uid exact, sinon première)
                var myUid = this._uid;
                var part = participations.find(p =>
                    p.evaluateur_id && (Array.isArray(p.evaluateur_id)
                        ? p.evaluateur_id[0] === myUid
                        : p.evaluateur_id === myUid)
                ) || participations[0] || null;
                this.state.opp = Object.assign({}, opp, {
                    titre:           opp.objet || "—",
                    budget_fmt:      fmt(opp.budget_estime),
                    date_remise_fmt: fmtDate(opp.date_remise),
                    date_rem_fmt:    opp.date_remise ? fmtDate(opp.date_remise) : "—",
                    date_pub_fmt:    fmtDate(opp.date_publication),
                    date_creation_fmt: opp.create_date ? opp.create_date.split(" ")[0] : "—",
                    date_visite_fmt: fmtDate(opp.date_visite),
                    caution_fmt:     opp.caution_provisoire ? fmtDevise(opp.caution_provisoire, opp.devise) : "Non exigée",
                    jours:           opp.jours_restants || 0,
                    dl_cls:          urgCls(opp.jours_restants || 0),
                    pole_nom:        opp.pole_id ? opp.pole_id[1] : "—",
                    coord_nom:       opp.coordinateur_id ? opp.coordinateur_id[1] : "—",
                    eval_nom:        opp.evaluateur_id ? opp.evaluateur_id[1] : session.name || "—",
                    has_rc:          opp.has_rc || false,
                    has_cps:         opp.has_cps || false,
                    ma_participation_id:   part ? part.id : false,
                    ma_participation_role: part ? part.role : "porteur",
                    est_porteur:           !part || part.role === "porteur",
                    est_contributeur:      part && part.role === "contributeur",
                    mon_pole_nom:          part && part.pole_id ? part.pole_id[1] : (opp.pole_id ? opp.pole_id[1] : "—"),
                    ma_fiche_id:           part ? part.fiche_id : false,
                    mes_instructions:      part ? part.instructions : "",
                });
            }
            // Pièces DAO
            try {
                const daoAtts = await this._loadDaoAttachments(oppId);
                if (this.state.opp) Object.assign(this.state.opp, buildDaoByType(daoAtts));
            } catch(e) { console.warn("EvEcranDetail DAO load:", e); }

            // Toutes les participations pour le bloc Pôles & Équipe
            var STATUT_PART_LABELS = {
                "nouveau":              "Nouveau",
                "affecte_ro":           "Affecté RO",
                "affecte_cd":           "Affecté CD",
                "affecte_evaluateur":   "En analyse",
                "a_valider":            "À valider RO",
                "a_valider_budget":     "Validation budget",
                "validee":              "Validée",
                "rejete":               "Rejetée",
                "annule":               "Annulée",
            };
            this.state.participations = (participations || []).map(p => ({
                ...p,
                pole_nom:    p.pole_id ? p.pole_id[1] : "—",
                filiale_nom: p.company_id ? p.company_id[1] : "—",
                ro_nom:      p.responsable_offre_id ? p.responsable_offre_id[1] : "—",
                coord_nom:   p.coordinateur_id ? p.coordinateur_id[1] : "Non affecté",
                eval_nom:    p.evaluateur_id ? p.evaluateur_id[1] : "Non affecté",
                ro_nom:      p.responsable_offre_id ? p.responsable_offre_id[1] : "Non affecté",
                statut_label: STATUT_PART_LABELS[p.statut] || p.statut || "—",
                is_porteur:  p.role === "porteur",
            }));
        } catch (e) {
            console.warn("EvEcranDetail._load:", e);
        } finally {
            this.state.loading = false;
        }
    }

    viewDocument(attachmentId,fileName){
        if(!attachmentId){this.notification.add("Document non disponible",{type:"warning"});return;}
        window.open(`/web/content/${attachmentId}?download=false`,"_blank");
    }
    downloadDocument(attachmentId,fileName){
        if(!attachmentId){this.notification.add("Document non disponible",{type:"warning"});return;}
        window.open(`/web/content/${attachmentId}?download=true`,"_blank");
    }
    async _loadDaoAttachments(oppId){
        try{
            const daos=await this.orm.searchRead("sgao.dossier.dao",
                [["opportunite_id","=",oppId]],["id","attachment_ids","has_rc","has_cps","nb_docs"],{limit:1});
            if(!daos.length)return[];
            const dao=daos[0];
            if(!dao.attachment_ids||!dao.attachment_ids.length)return[];
            return await this.orm.searchRead("ir.attachment",
                [["id","in",dao.attachment_ids]],["id","name","mimetype","file_size"],{order:"name"});
        }catch(e){return[];}
    }

    selectDoc(key) { this.state.docActif = key; }

    ouvrirFiche()   { this.props.onNavigate("fiche", { ficheOppId: Number(this.props.oppId) }); }
    retourListe()   { this.props.onNavigate("liste"); }
    ouvrirChatbot() { this.props.onNavigate("chatbot"); }

    async imprimerFiche() {
        // [FIX-3] Chercher la fiche liée à l'opp (ficheId n'est pas dans ce composant)
        var ficheId = null;
        try {
            const maPartId = this.state.opp && this.state.opp.ma_participation_id;
            const domain = maPartId
                ? [["participation_id", "=", maPartId]]
                : [["opportunite_id", "=", this.props.oppId]];
            const fiches = await this.orm.searchRead(
                "sgao.fiche.analyse.dao", domain, ["id"],
                { limit: 1, order: "date_creation desc" }
            );
            ficheId = fiches.length > 0 ? fiches[0].id : null;
        } catch(e) {}
        if (!ficheId) {
            this.notification.add("Aucune fiche trouvée — veuillez d'abord remplir et sauvegarder la fiche DAO.", { type: "warning" });
            return;
        }
        await this.action.doAction({
            type: "ir.actions.report",
            report_name: "sgao_fiche_dao.report_fiche_analyse_dao",
            report_type: "qweb-pdf",
            res_id: ficheId,
            res_model: "sgao.fiche.analyse.dao",
        });
    }
}
EvEcranDetail.props = {
    oppId:         { type: Number, optional: true },
    oppid:         { type: Number, optional: true },
    onNavigate:    Function,
    evaluateurUid: { type: Number, optional: true },
    evaluateuruid: { type: Number, optional: true },
};


/* ══════════════════════════════════════════════════════
   ÉCRAN 3 — Fiche Analyse DAO
══════════════════════════════════════════════════════ */
export class EvEcranFiche extends Component {
    static template = "sgao_frontend.EvEcranFiche";

    get _uid() {
        const uid = this.props.evaluateurUid || this.props.evaluateuruid || session.uid || (this.env && this.env.uid);
        return uid ? Number(uid) : null;
    }

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.action = useService("action");
        this.state = useState({
            loading: true,
            saving: false,
            ficheId: null,
            ficheStatut:   "brouillon",   // statut_circuit de la fiche en base
            ficheSignePar: "",            // nom de l'évaluateur signataire
            // [FIX] Stocker maParticipationId directement dans le state (pas dans opp)
            maParticipationId: false,
            showModalSave:   false,
            showModalSubmit: false,
            showModalBudget: false,
            opp: null,
            todayFmt: new Date().toLocaleDateString('fr-FR'),
            fiche: {
                objet:          "",
                code_affaire:   "",
                client:         "",
                date_remise:    "",
                budget_client:  "",
                chef_de_file:   "",
                // FIX : "observations" → "commentaire" pour correspondre au champ Python
                commentaire:    "",
                decision:       "go",
                justification:  "",
                evaluateur_nom: session.name || "",
            },
            motifsEv:      [],   // motifs prédéfinis chargés depuis sgao.justification.helper
            justifLines:   [],   // lignes de justification [{motif_id, motif_label, commentaire}]
            risques: [
                { type: "Techniques",  type_cls: "sgao-pill-blue",   description: "", niveau: "2", prevention: "" },
                { type: "Délai",       type_cls: "sgao-pill-orange",  description: "", niveau: "3", prevention: "" },
                { type: "Ressources",  type_cls: "sgao-pill-gray",   description: "", niveau: "1", prevention: "" },
                { type: "Client",      type_cls: "sgao-pill-red",    description: "", niveau: "1", prevention: "" },
                { type: "Autres",      type_cls: "sgao-pill-purple", description: "", niveau: "1", prevention: "" },
            ],
        });
        onWillStart(() => this._load());
    }

    async _load() {
        this.state.loading = true;
        try {
            var oppId = this.props.oppId || this.props.oppid;
            if (!oppId) { this.state.loading = false; return; }

            // Charger l'opportunité ET ma participation en parallèle
            var [res, mesParts] = await Promise.all([
                // FIX FICHE: même correction que le détail — domaine élargi + contexte
                this.orm.searchRead(
                    "sgao.opportunite",
                    ["&", ["id", "=", oppId],
                          "|", ["evaluateur_id", "=", this._uid],
                               ["participation_ids.evaluateur_id", "=", this._uid]],
                    ["id", "reference", "objet", "client", "budget_estime","devise", "date_remise",
                     "coordinateur_id", "evaluateur_id", "code_affaire"],
                    { context: { active_test: false } }
                ),
                // Trouver MA participation sur cette opportunité
                this.orm.searchRead(
                    "sgao.participation.pole",
                    [["opportunite_id","=",oppId],["evaluateur_id","=",this._uid]],
                    ["id","role","fiche_id","evaluateur_id"],
                    {limit:1}
                ),
            ]);
            if (res.length > 0) {
                var opp = res[0];
                this.state.opp = opp;
                Object.assign(this.state.fiche, {
                    objet:          opp.objet || "",
                    code_affaire:   opp.code_affaire || ("CID-" + (opp.reference || "").replace("AO-", "")),
                    client:         opp.client || "",
                    date_remise:    opp.date_remise ? opp.date_remise.split(" ")[0] : "",
                    budget_client:  opp.budget_estime || "",
                    chef_de_file:   opp.coordinateur_id ? opp.coordinateur_id[1] : "",
                    // [FIX] evaluateur_nom vient de la participation (pas de l'opportunité)
                    // pour distinguer évaluateur du pôle porteur vs contributeur
                    evaluateur_nom: "",
                });
            }

            // Charger MA fiche via ma participation (précis) ou par opportunité (fallback)
            var maParticipation = mesParts.length > 0 ? mesParts[0] : null;
            // [FIX] Prendre le nom de l'évaluateur depuis la participation
            if (maParticipation && maParticipation.evaluateur_id) {
                this.state.fiche.evaluateur_nom = Array.isArray(maParticipation.evaluateur_id)
                    ? maParticipation.evaluateur_id[1]
                    : session.name || "";
            }
            var maParticipationId = maParticipation ? maParticipation.id : false;
            // [FIX] Stocker dans le state pour que sauvegarder() y ait accès
            this.state.maParticipationId = maParticipationId;
            // [FIX-B] Fallback : chercher par opportunite_id seul (pas participation_id=false)
            var fichesDomain = maParticipationId
                ? [["participation_id", "=", maParticipationId]]
                : [["opportunite_id", "=", oppId]];

            // Charger les motifs de rejet pour l'évaluateur
            const motifsRaw = await this.orm.call(
                "sgao.justification.helper", "get_motifs", ["evaluateur"]
            );
            this.state.motifsEv = [{ key: "", label: "-- Sélectionner un motif --" }, ...motifsRaw];

            var fiches = await this.orm.searchRead(
                "sgao.fiche.analyse.dao",
                fichesDomain,
                ["id", "decision", "justification", "observations_rc_cps",
                 "participation_id", "statut_circuit", "evaluateur_signe_id",
                 "date_signature_evaluateur"],
                { limit: 1, order: "date_creation desc" }
            );
            if (fiches.length > 0) {
                this.state.ficheId       = fiches[0].id;
                this.state.ficheStatut   = fiches[0].statut_circuit || "brouillon";
                this.state.ficheSignePar = fiches[0].evaluateur_signe_id
                    ? fiches[0].evaluateur_signe_id[1] : "";
                const rawJustif = fiches[0].justification || "";
                this.state.justifLines = rawJustif
                    ? rawJustif.split("\n").filter(l => l.trim()).map(l => ({ motif_id: 0, motif_label: "", commentaire: l }))
                    : [];
                Object.assign(this.state.fiche, {
                    decision:      fiches[0].decision || this.state.fiche.decision || "go",
                    justification: fiches[0].justification || "",
                    commentaire:   fiches[0].observations_rc_cps || "",
                });
                // [FIX-B] Charger les risques existants depuis la BD
                // niveau BD "1_faible"→"1" pour correspondre aux <option value="1"> du XML
                var NIVEAU_TO_INT = { "1_faible":"1","2_moyen":"2","3_eleve":"3","4_critique":"4" };
                var TYPE_CLS = {
                    "technique":"sgao-pill-blue","client":"sgao-pill-red",
                    "delai":"sgao-pill-orange","ressources":"sgao-pill-gray",
                    "financier":"sgao-pill-purple","autres":"sgao-pill-gray",
                };
                var TYPE_LABEL = {
                    "technique":"Technique","client":"Client","delai":"Délai",
                    "ressources":"Ressources","financier":"Financier","autres":"Autres",
                };
                var risquesDB = await this.orm.searchRead(
                    "sgao.risque",
                    [["fiche_id","=", fiches[0].id]],
                    ["id","type_risque","description","niveau","strategie_prevention"],
                    { order: "niveau desc, type_risque" }
                );
                if (risquesDB.length > 0) {
                    this.state.risques = risquesDB.map(r => ({
                        id:          r.id,
                        type:        TYPE_LABEL[r.type_risque] || r.type_risque,
                        type_cls:    TYPE_CLS[r.type_risque]   || "sgao-pill-gray",
                        description: r.description || "",
                        niveau:      NIVEAU_TO_INT[r.niveau]   || "2",
                        prevention:  r.strategie_prevention    || "",
                    }));
                }
            }
            // Décision par défaut : toujours 'go' (contrainte_budget géré côté serveur)
            if (!this.state.fiche.decision || this.state.fiche.decision === 'contrainte_budget') {
                this.state.fiche.decision = "go";
            }
        } catch (e) {
            console.warn("EvEcranFiche._load:", e);
        }
        this.state.loading = false;
    }

    updateFiche(field, ev)       { this.state.fiche[field] = ev.target.value; }
    updateRisque(idx, field, ev) { this.state.risques[idx][field] = ev.target.value; }
    setDecision(val) {
        this.state.fiche.decision = val;
        if (val === 'nogo') {
            if (!this.state.justifLines.length) {
                this.state.justifLines = [{ motif_key: '', motif_label: '', commentaire: '', label_or_comment: '' }];
            }
            // motifsEv already loaded in _load(); no extra call needed
        }
    }
    ajouterRisque() {
        this.state.risques.push({ type: 'Autres', type_cls: 'sgao-pill sgao-pill-gray', description: '', niveau: '1', prevention: '' });
    }
    removeRisque(idx)   { this.state.risques.splice(idx, 1); }
    retourDetail()      { this.props.onNavigate('detail'); }
    fermerModalSave()   { this.state.showModalSave = false; }
    fermerModalSubmit() { this.state.showModalSubmit = false; this.props.onNavigate('liste'); }
    fermerModalBudget() { this.state.showModalBudget = false; this.props.onNavigate('liste'); }

    async imprimerFiche() {
        if (!this.state.ficheId) {
            this.notification.add("Veuillez d'abord sauvegarder la fiche.", { type: "warning" });
            return;
        }
        await this.action.doAction({
            type: "ir.actions.report",
            report_name: "sgao_fiche_dao.report_fiche_analyse_dao",
            report_type: "qweb-pdf",
            res_id: this.state.ficheId,
            res_model: "sgao.fiche.analyse.dao",
        });
    }

    async sauvegarder(silencieux = false) {
        this.state.saving = true;
        try {
            var vals = {
                decision:            this.state.fiche.decision,
                justification:       this.state.fiche.justification,
                observations_rc_cps: this.state.fiche.commentaire,
            };
            if (this.state.ficheId) {
                await this.orm.write("sgao.fiche.analyse.dao", [this.state.ficheId], vals);
            } else if (this.props.oppId) {
                vals.opportunite_id = this.props.oppId;
                var maParticipationId = this.state.maParticipationId || false;
                if (maParticipationId) vals.participation_id = maParticipationId;
                var ids = await this.orm.create("sgao.fiche.analyse.dao", [vals]);
                this.state.ficheId = ids[0];
                if (maParticipationId) {
                    await this.orm.write("sgao.participation.pole", [maParticipationId], { fiche_id: ids[0] });
                }
            } else {
                this.notification.add("Aucune opportunité liée à cette fiche.", { type: "danger" });
                this.state.saving = false;
                return false;
            }

            // [FIX-C] Sauvegarder les risques : supprimer les anciens puis recréer
            // Conversions : niveau XML "1"/"2"/"3"/"4" → BD "1_faible"/"2_moyen"/"3_eleve"/"4_critique"
            //               type  label français / clé → clé BD via normalize (gère accents)
            var NIVEAU_MAP = {
                "1":"1_faible","2":"2_moyen","3":"3_eleve","4":"4_critique",
                "1_faible":"1_faible","2_moyen":"2_moyen","3_eleve":"3_eleve","4_critique":"4_critique",
            };
            function _typeToKey(raw) {
                if (!raw) return "autres";
                var s = String(raw).toLowerCase()
                    .normalize("NFD").replace(/[̀-ͯ]/g,"").trim();
                if (s.startsWith("tech"))   return "technique";
                if (s.startsWith("client")) return "client";
                if (s.startsWith("del"))    return "delai";
                if (s.startsWith("res"))    return "ressources";
                if (s.startsWith("fin"))    return "financier";
                return "autres";
            }
            var ficheId = this.state.ficheId;
            var existants = await this.orm.searchRead(
                "sgao.risque", [["fiche_id","=",ficheId]], ["id"]
            );
            if (existants.length > 0) {
                await this.orm.unlink("sgao.risque", existants.map(r => r.id));
            }
            var risquesFiltres = this.state.risques
                .filter(r => r.description && r.description.trim() !== "");
            if (risquesFiltres.length > 0) {
                var risquesVals = risquesFiltres.map(r => ({
                    fiche_id:             ficheId,
                    type_risque:          _typeToKey(r.type),
                    description:          r.description.trim(),
                    niveau:               NIVEAU_MAP[String(r.niveau)] || "2_moyen",
                    strategie_prevention: r.prevention || "",
                }));
                var newIds = await this.orm.create("sgao.risque", risquesVals);
                this.state.risques = risquesFiltres.map((r, i) => ({ ...r, id: newIds[i] }));
            } else {
                this.state.risques = [];
            }

            if (!silencieux) this.state.showModalSave = true;
            this.state.saving = false;
            return true;
        } catch (e) {
            console.warn("EvEcranFiche.sauvegarder:", e);
            var msg = (e.data && e.data.message) ? e.data.message : "Erreur lors de la sauvegarde.";
            this.notification.add(msg, { type: "danger" });
            this.state.saving = false;
            return false;
        }
    }

    addJustifLine()        { this.addJustifLineEv(); }
      onJustifSelectChangeEv(idx, ev) {
    const key = ev.target.value || "";
    const lines = [...this.state.justifLines];
    if (key === "__libre__") {
      lines[idx] = { ...lines[idx], motif_key: "", motif_label: "", commentaire: lines[idx].commentaire || "", label_or_comment: "" };
    } else {
      const motifs = this.state.motifsEv;
      const found = motifs.find(m => m.key === key);
      lines[idx] = { ...lines[idx], motif_key: key, motif_label: found ? found.label : "", commentaire: "", label_or_comment: found ? found.label : "" };
    }
    this.state.justifLines = lines;
    this._syncJustifToFiche();
  }

  onJustifInputEv(idx, ev) {
    const val = ev.target.value || "";
    const motifs = this.state.motifsEv;
    const found = motifs.find(m => m.label === val || m.key === val);
    const lines = [...this.state.justifLines];
    lines[idx] = {
      ...lines[idx],
      label_or_comment: val,
      motif_key:   found ? found.key   : "",
      motif_label: found ? found.label : "",
      commentaire: found ? ""          : val,
    };
    this.state.justifLines = lines;
    this._syncJustifToFiche();
  }
  addJustifLineEv() {
        this.state.justifLines = [...this.state.justifLines, { motif_key: "", motif_label: "", commentaire: "", label_or_comment: "" }];
    }

    removeJustifLine(idx)        { this.removeJustifLineEv(idx); }
    removeJustifLineEv(idx) {
        this.state.justifLines = this.state.justifLines.filter((_, i) => i !== idx);
        this._syncJustifToFiche();
    }

    onJustifMotifChange(idx, ev)        { this.onJustifMotifChangeEv(idx, ev); }
    onJustifMotifChangeEv(idx, ev) {
        const key = ev.target.value || "";
        const found = this.state.motifsEv.find(m => m.key === key);
        const lines = [...this.state.justifLines];
        lines[idx] = { ...lines[idx], motif_key: key, motif_label: found ? found.label : "" };
        this.state.justifLines = lines;
        this._syncJustifToFiche();
    }

    onJustifCommentChange(idx, ev)        { this.onJustifCommentChangeEv(idx, ev); }
    onJustifCommentChangeEv(idx, ev) {
        const lines = [...this.state.justifLines];
        lines[idx] = { ...lines[idx], commentaire: ev.target.value };
        this.state.justifLines = lines;
        this._syncJustifToFiche();
    }

    _syncJustifToFiche() {
        const parts = this.state.justifLines.map(l => {
            const m = l.motif_label || "";
            const co = l.commentaire || "";
            return m && co ? `${m} — ${co}` : (m || co);
        }).filter(Boolean);
        this.state.fiche.justification = parts.join("\n");
    }

    async soumettre() {
        const decision = this.state.fiche.decision;
        if (!decision || !["go","nogo"].includes(String(decision))) {
            this.notification.add("Veuillez sélectionner une décision GO ou NO GO avant de soumettre.", { type: "warning" });
            return;
        }
        if (decision === "nogo" && this.state.justifLines.filter(l => l.motif_label || l.commentaire).length === 0) {
            this.notification.add("Veuillez ajouter au moins une justification pour le NO GO.", { type: "warning" });
            return;
        }

        // Étape 1 : sauvegarder la fiche + risques
        var ok = await this.sauvegarder(true);
        if (!ok) {
            this.notification.add("Sauvegarde échouée — soumission annulée.", { type: "danger" });
            return;
        }
        if (!this.state.ficheId) {
            this.notification.add("Impossible de créer la fiche.", { type: "danger" });
            return;
        }

        try {
            // [FIX] Appel ORM direct — remplace le double write + fetch HTTP qui ne commitait pas.
            // action_soumettre_decision() gère decision + statut_circuit + participation en une transaction.
            await this.orm.call(
                "sgao.fiche.analyse.dao",
                "action_soumettre_decision",
                [[this.state.ficheId]],
                {
                    decision:      decision,
                    justification: this.state.fiche.justification || null,
                }
            );

            // GO et NOT GO → fiche.statut_circuit = "en_attente_ro" dans les deux cas
            // (le RO décide ensuite — "rejete_ro" n'est mis que par action_decision_finale_porteur)
            this.state.ficheStatut = "en_attente_ro";
            // L'opp change de statut (a_valider) → disparaît du filtre statut='affecte_evaluateur'
            // Plus besoin d'écrire active=false (géré par filtrage statut)
            // FIX: read avec active_test:false pour éviter blocage record rule
            var opp = await this.orm.searchRead("sgao.opportunite",
                ["&", ["id","=",this.props.oppId], "|",
                    ["evaluateur_id","=",this._uid],
                    ["participation_ids.evaluateur_id","=",this._uid]],
                ["statut"], { limit:1, context:{ active_test: false } });
            if (opp && opp[0] && opp[0].statut === "a_valider_budget") {
                this.state.showModalBudget = true;
            } else {
                this.state.showModalSubmit = true;
            }

        } catch (e) {
            console.error("soumettre error:", e);
            this.notification.add(e?.data?.message || e?.message || "Erreur lors de la soumission.", { type: "danger", sticky: true });
        }
    }
}
EvEcranFiche.props = {
    oppId:         { type: Number, optional: true },
    oppid:         { type: Number, optional: true },
    onNavigate:    Function,
    evaluateurUid: { type: Number, optional: true },
    evaluateuruid: { type: Number, optional: true },
};

/* ══════════════════════════════════════════════════════
   ÉCRAN 4 — Signature électronique
══════════════════════════════════════════════════════ */
export class EvEcranSignature extends Component {
    static template = "sgao_frontend.EvEcranSignature";

    get _uid() {
        const uid = this.props.evaluateurUid || this.props.evaluateuruid || session.uid || (this.env && this.env.uid) || null;
        return uid ? Number(uid) : null;
    }

    setup() {
        this.orm         = useService("orm");
        this.canvasRef   = useRef("sigCanvas");
        this.state = useState({
            loading:        true,
            fiches:         [],
            historique:     [],
            ficheSignee:    null,
            showModalSig:   false,
            showModalSuccess: false,
            sigDatetime:    "",
            successTimestamp: "",
            isDrawing:      false,
            lastX:          0,
            lastY:          0,
        });
        onWillStart(() => this._load());
    }

    async _load() {
        this.state.loading = true;
        try {
            var aSignerDomain = [
                ["opportunite_id.participation_ids.evaluateur_id", "=", this._uid],
                ["statut_circuit", "=", "en_attente_evaluateur"],
            ];
            var signeesDomain = [
                ["opportunite_id.participation_ids.evaluateur_id", "=", this._uid],
                ["statut_circuit", "!=", "en_attente_evaluateur"],
                ["statut_circuit", "!=", "brouillon"],
            ];
            var results = await Promise.all([
                this.orm.searchRead(
                    "sgao.fiche.analyse.dao", aSignerDomain,
                    // FIX : "decision" au lieu de "decision_ro" pour cet écran
                    ["id", "opportunite_id", "decision", "date_creation"],
                    { limit: 10 }
                ),
                this.orm.searchRead(
                    "sgao.fiche.analyse.dao", signeesDomain,
                    ["id", "opportunite_id", "decision", "decision_ro", "date_creation", "statut_circuit"],
                    { limit: 10, order: "date_creation desc" }
                ),
            ]);
            var aSignerRes  = results[0];
            var signeesRes  = results[1];

            this.state.fiches = aSignerRes.map(function(f) {
                return Object.assign({}, f, {
                    opp_ref:   f.opportunite_id ? f.opportunite_id[1].split(" ")[0] : "—",
                    opp_titre: f.opportunite_id ? f.opportunite_id[1] : "—",
                    decision:  f.decision || "go",
                });
            });
            this.state.historique = signeesRes.map(function(f) {
                return Object.assign({}, f, {
                    opp_ref:      f.opportunite_id ? f.opportunite_id[1].split(" ")[0] : "—",
                    opp_titre:    f.opportunite_id ? f.opportunite_id[1] : "—",
                    decision:     f.decision || "go",
                    date_fmt:     fmtDate(f.date_creation),
                    statut_label: f.statut_circuit === "valide" ? "Circuit validé" : "En cours",
                });
            });
        } catch (e) {
            console.warn("EvEcranSignature._load:", e);
        }
        this.state.loading = false;
    }

    ouvrirSignature(fiche) {
        this.state.ficheSignee = fiche;
        var now = new Date();
        this.state.sigDatetime = now.toLocaleString("fr-FR");
        this.state.showModalSig = true;
        var self = this;
        setTimeout(function() { self._initCanvas(); }, 50);
    }

    _initCanvas() {
        var canvas = this.canvasRef && this.canvasRef.el
            ? this.canvasRef.el
            : document.getElementById("ev-sigCanvas");
        if (!canvas) return;
        var ctx = canvas.getContext("2d");
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        ctx.strokeStyle = "#0F3D56";
        ctx.lineWidth   = 2.5;
        ctx.lineCap     = "round";
        ctx.lineJoin    = "round";
        this._ctx    = ctx;
        this._canvas = canvas;
        var self = this;

        canvas.onmousedown = function(e) {
            self.state.isDrawing = true;
            var r = canvas.getBoundingClientRect();
            self.state.lastX = e.clientX - r.left;
            self.state.lastY = e.clientY - r.top;
        };
        canvas.onmousemove = function(e) {
            if (!self.state.isDrawing) return;
            var r = canvas.getBoundingClientRect();
            var x = e.clientX - r.left;
            var y = e.clientY - r.top;
            ctx.beginPath();
            ctx.moveTo(self.state.lastX, self.state.lastY);
            ctx.lineTo(x, y);
            ctx.stroke();
            self.state.lastX = x;
            self.state.lastY = y;
        };
        canvas.onmouseup    = function() { self.state.isDrawing = false; };
        canvas.onmouseleave = function() { self.state.isDrawing = false; };
    }

    clearCanvas() {
        if (this._ctx && this._canvas) {
            this._ctx.clearRect(0, 0, this._canvas.width, this._canvas.height);
        }
    }

    fermerModalSig()     { this.state.showModalSig = false; this.state.ficheSignee = null; }
    fermerModalSuccess() {
        this.state.showModalSuccess = false;
        this.props.onNavigate("liste");
    }

    async validerSignature() {
        var fiche = this.state.ficheSignee;
        this.state.showModalSig = false;
        try {
            if (fiche) {
                await this.orm.call("sgao.fiche.analyse.dao", "action_signer_evaluateur", [[fiche.id]]);
            }
        } catch (e) {
            console.warn("validerSignature:", e);
        }
        var now = new Date();
        this.state.successTimestamp = now.toLocaleString("fr-FR");
        this.state.showModalSuccess = true;
        await this._load();
    }

    retourListe() { this.props.onNavigate("liste"); }
}
EvEcranSignature.props = {
    onNavigate:    Function,
    evaluateurUid: { type: Number, optional: true },
    evaluateuruid: { type: Number, optional: true },
};


/* ══════════════════════════════════════════════════════
   ÉCRAN 5 — Chatbot IA
══════════════════════════════════════════════════════ */
// Helper pour formater le texte Markdown simple du Chatbot en HTML safe
function formatAnswer(raw) {
  if (!raw) return "";
  
  // Remplacements basiques de sécurité HTML
  let formatted = raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
    
  // Formatage du gras
  formatted = formatted.replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>");
  
  // Formatage du code en ligne
  formatted = formatted.replace(/`(.*?)`/g, "<code>$1</code>");
  
  // Formatage des listes à puces
  const lines = formatted.split("\n");
  let inList = false;
  const processedLines = [];
  
  for (let line of lines) {
    const trimmed = line.trim();
    if (trimmed.startsWith("• ") || trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
      const content = trimmed.substring(2);
      if (!inList) {
        processedLines.push("<ul>");
        inList = true;
      }
      processedLines.push(`<li>${content}</li>`);
    } else {
      if (inList) {
        processedLines.push("</ul>");
        inList = false;
      }
      processedLines.push(line);
    }
  }
  if (inList) {
    processedLines.push("</ul>");
  }
  
  return processedLines.join("<br/>");
}

export class EvEcranChatbot extends Component {
    static template = "sgao_frontend.EvEcranChatbot";

    get _uid() {
        const uid = this.props.evaluateurUid || this.props.evaluateuruid || session.uid || (this.env && this.env.uid);
        return uid ? Number(uid) : null;
    }

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            messages: [
                {
                    role: "ai",
                    // ⚠️ FIX : markup() est requis pour que t-out="msg.text" interprète le HTML
                    // Sans markup(), OWL échappe les balises et affiche <br> en texte brut
                    text: markup("Bonjour 👋<br><br>Je suis votre assistant IA SGAO. Je peux vous aider à analyser les exigences du CPS/RC, identifier les risques, évaluer la faisabilité et préparer votre fiche d'analyse.<br><br><em>Quelle est votre première question sur ce dossier ?</em>"),
                    time: new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" }),
                    source: "Système",
                    tools: []
                },
            ],
            inputText: "",
            loading: false,
            showSuggestions: true,
            chatHistory: [],
            oppContext: null,
            activeTool: ""
        });
        onWillStart(() => this._loadContext());
    }

    async _loadContext() {
        try {
            // [FIX] Priorité au oppId passé en prop (depuis EvEcranDetail)
            // Sinon, chercher la première opportunité de l'évaluateur
            var oppId = this.props.oppId || this.props.oppid;
            if (oppId) {
                var opps = await this.orm.searchRead(
                    "sgao.opportunite",
                    [["id", "=", oppId]],
                    ["id", "reference", "objet", "client", "budget_estime", "devise", "date_remise", "domaine"],
                    { limit: 1 }
                );
                if (opps.length > 0) {
                    this.state.oppContext = Object.assign({}, opps[0], {
                        titre:           opps[0].objet || "—",
                        budget_fmt:      fmt(opps[0].budget_estime),
                        date_remise_fmt: fmtDate(opps[0].date_remise),
                    });
                }
            } else {
                // Fallback : prendre l'opp la plus urgente de l'évaluateur
                var opps = await this.orm.searchRead(
                    "sgao.opportunite",
                    ["|", ["evaluateur_id", "=", this._uid], ["participation_ids.evaluateur_id", "=", this._uid]],
                    ["id", "reference", "objet", "client", "budget_estime", "devise", "date_remise", "domaine"],
                    { limit: 1, order: "date_remise asc" }
                );
                if (opps.length > 0) {
                    this.state.oppContext = Object.assign({}, opps[0], {
                        titre:           opps[0].objet || "—",
                        budget_fmt:      fmt(opps[0].budget_estime),
                        date_remise_fmt: fmtDate(opps[0].date_remise),
                    });
                }
            }
        } catch (e) { console.warn("Chatbot _loadContext:", e); }
    }

    setInput(ev) { this.state.inputText = ev.target.value; }

    handleKey(ev) {
        if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            this.envoyer();
        }
    }

    async envoyer() {
        var msg = this.state.inputText.trim();
        if (!msg || this.state.loading) return;
        this.state.inputText = "";
        this.state.showSuggestions = false;
        this._ajouterMessage("user", msg);
        this.state.chatHistory.push({ role: "user", content: msg });
        this.state.loading = true;
        this.state.activeTool = "";

        // Détecter les questions de recherche pour afficher un indicateur dynamique d'outil
        var qLower = msg.toLowerCase();
        var oppId = this.state.oppContext ? this.state.oppContext.id : null;
        if (qLower.includes("cherche") || qLower.includes("trouve") || qLower.includes("opportunité") || qLower.includes("budget")) {
            this.state.activeTool = "search_opportunities";
        } else if (qLower.includes("fiche") || qLower.includes("analyse") || qLower.includes("évaluation")) {
            this.state.activeTool = "get_fiche_analyse_details";
        } else if (qLower.includes("risque")) {
            this.state.activeTool = "get_opportunity_risks";
        } else if (oppId) {
            this.state.activeTool = "RAG documents DAO";
        }

        try {
            // [FIX] Timeout 3 minutes pour OCR sur PDFs scannés (première analyse)
            var controller = new AbortController();
            var timeoutId = setTimeout(() => controller.abort(), 180000); // 3 minutes

            // Message d'attente si analyse longue
            var waitTimer = setTimeout(() => {
                this._ajouterMessage("ai", markup(
                    "⏳ <em>Analyse des documents en cours (première analyse OCR — environ 2 minutes)...</em>"
                ));
            }, 8000);

            var resp = await fetch("/sgao/chat/query", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                signal: controller.signal,
                body: JSON.stringify({
                    jsonrpc: "2.0", method: "call", id: 1,
                    params: {
                        question: msg,
                        opp_id:   oppId,
                        history:  this.state.chatHistory,
                    },
                }),
            });
            clearTimeout(timeoutId);
            clearTimeout(waitTimer);

            // Supprimer le message d'attente si présent
            var msgs = this.state.messages;
            var lastMsg = msgs[msgs.length - 1];
            if (lastMsg && lastMsg.role === "ai" && String(lastMsg.text).includes("OCR")) {
                this.state.messages = msgs.slice(0, -1);
            }

            var data = await resp.json();
            var result = data.result || {};
            if (result.status === "ok" && result.answer) {
                var reply = result.answer;
                this.state.chatHistory.push({ role: "assistant", content: reply });
                
                var displaySource = result.source;
                if (displaySource === "gemini") displaySource = "Gemini RAG";
                else if (displaySource === "openai") displaySource = "OpenAI RAG";

                this._ajouterMessage("ai", reply, displaySource, result.tools_used);
            } else {
                this._ajouterMessage("ai", result.message || "Désolé, une erreur est survenue. Veuillez réessayer.", "Erreur");
            }
        } catch (e) {
            if (e.name === "AbortError") {
                this._ajouterMessage("ai", markup(
                    "⏱️ La première analyse OCR prend plus de 3 minutes. " +
                    "Odoo continue en arrière-plan — <strong>réessayez dans 1 minute</strong>, " +
                    "les prochaines questions seront instantanées."
                ), "Système");
            } else {
                this._ajouterMessage("ai", "Erreur de connexion au serveur. Vérifiez votre connexion et réessayez.", "Réseau");
            }
        } finally {
            this.state.loading = false;
            this.state.activeTool = "";
        }
    }

    _ajouterMessage(role, text, source, tools) {
        // ⚠️ FIX : les messages IA contiennent du HTML (gras, sauts de ligne, listes)
        // Les messages user restent en texte brut (sécurité XSS)
        var safeText = role === "ai" ? markup(formatAnswer(text)) : text;
        this.state.messages.push({
            role: role,
            text: safeText,
            time: new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" }),
            source: source,
            tools: tools || []
        });
    }

    envoyerSuggestion(sugg) {
        this.state.inputText = sugg;
        this.envoyer();
    }

    viderChat() {
        this.state.messages = [{
            role: "ai",
            text: markup("Conversation effacée. Comment puis-je vous aider dans l'analyse du dossier DAO ?"),
            time: new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" }),
            source: "Système",
            tools: []
        }];
        this.state.chatHistory = [];
        this.state.showSuggestions = true;
    }

    retourListe() { this.props.onNavigate("liste"); }
}
EvEcranChatbot.props = {
    oppId:          { type: Number, optional: true },
    oppid:          { type: Number, optional: true },
    onNavigate:     Function,
    evaluateurUid:  { type: Number, optional: true },
    evaluateuruid:  { type: Number, optional: true },
};


/* ══════════════════════════════════════════════════════
   COMPOSANT RACINE — SgaoEvaluateur (router)
══════════════════════════════════════════════════════ */
/* ══════════════════════════════════════════════════════
   ÉCRAN 0 — Sélection de l'évaluateur (Admin seulement)
   Affiché quand l'utilisateur connecté est admin ou
   n'est pas lui-même un évaluateur.
══════════════════════════════════════════════════════ */
class EvEcranChoixEvaluateur extends Component {
    static template = "sgao_frontend.EvEcranChoixEvaluateur";

    setup() {
        this.orm = useService("orm");
        this.state = useState({ evaluateurs: [], loading: true, search: "" });
        onWillStart(() => this._load());
    }

    async _load() {
        this.state.loading = true;
        try {
            // Charger tous les utilisateurs qui ont des participations comme évaluateur
            const parts = await this.orm.searchRead(
                "sgao.participation.pole",
                [["evaluateur_id", "!=", false]],
                ["evaluateur_id", "pole_id", "company_id", "role", "statut",
                 "opportunite_id"],
                { order: "evaluateur_id asc" }
            );
            // Grouper par évaluateur
            const map = {};
            for (const p of parts) {
                const uid  = p.evaluateur_id[0];
                const name = p.evaluateur_id[1];
                if (!map[uid]) map[uid] = { uid, name, poles: [], nb_opps: 0 };
                const poleName = p.pole_id ? p.pole_id[1] : "—";
                if (!map[uid].poles.includes(poleName)) map[uid].poles.push(poleName);
                map[uid].nb_opps++;
            }
            // Aussi les évaluateurs legacy (evaluateur_id sur opportunite)
            const legacyOpps = await this.orm.searchRead(
                "sgao.opportunite",
                [["evaluateur_id", "!=", false]],
                ["evaluateur_id"],
                { limit: 200 }
            );
            for (const o of legacyOpps) {
                const uid  = o.evaluateur_id[0];
                const name = o.evaluateur_id[1];
                if (!map[uid]) map[uid] = { uid, name, poles: [], nb_opps: 0 };
                map[uid].nb_opps++;
            }
            this.state.evaluateurs = Object.values(map).sort((a,b) => a.name.localeCompare(b.name));
        } catch(e) { console.error("EvEcranChoix:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (EvEcranChoix:)", { type: "warning", sticky: false }); } }
        finally { this.state.loading = false; }
    }

    get evalsFiltres() {
        if (!this.state.search) return this.state.evaluateurs;
        const q = this.state.search.toLowerCase();
        return this.state.evaluateurs.filter(e =>
            e.name.toLowerCase().includes(q) ||
            e.poles.some(p => p.toLowerCase().includes(q))
        );
    }

    choisir(uid, name) {
        if (this.props.onChoisir) this.props.onChoisir(uid, name);
    }
}

export class SgaoEvaluateur extends Component {
    static template = "sgao_frontend.SgaoEvaluateur";

    static components = {
        EvEcranChoixEvaluateur,
        EvEcranDashboard,
        EvEcranListe,
        EvEcranDetail,
        EvEcranFiche,
        EvEcranSignature,
        EvEcranChatbot,
    };

    setup() {
        sgaoLog("SgaoEvaluateur setup() started");
        this.orm = useService("orm");

        // Lire le contexte de l'action dédiée (sgao_evaluateur_uid)
        // En Odoo 19, le contexte de l'action contient toujours `uid` (l'uid courant)
        const ctx = this.props.action?.context || {};
        const ctxUid  = ctx.sgao_evaluateur_uid  ? Number(ctx.sgao_evaluateur_uid)  : null;
        const ctxNom  = ctx.sgao_evaluateur_nom  || null;

        // Résolution fiable de l'uid en Odoo 19 :
        // Priorité : 1) this.env.uid  2) ctx.uid (injecté auto par Odoo)  3) session.uid
        const envUid     = (this.env && this.env.uid)  ? Number(this.env.uid)  : null;
        const ctxSessUid = ctx.uid                      ? Number(ctx.uid)       : null;
        
        // Diagnostic logs for session
        sgaoLog("session keys: " + Object.keys(session || {}).join(", "));
        sgaoLog(`session.uid=${session.uid}, session.userId=${session.userId}, session.user_id=${session.user_id}`);
        if (typeof odoo !== 'undefined') {
            sgaoLog("odoo keys: " + Object.keys(odoo || {}).join(", "));
            if (odoo.session_info) {
                sgaoLog("odoo.session_info keys: " + Object.keys(odoo.session_info).join(", "));
                sgaoLog(`odoo.session_info.uid=${odoo.session_info.uid}, odoo.session_info.user_id=${odoo.session_info.user_id}`);
            }
        }

        const sesUid     = (typeof session !== 'undefined' && session && session.uid) ? Number(session.uid) : null;
        const sesName    = (typeof session !== 'undefined' && session && session.name) ? session.name : null;

        // [FIX] Source fiable en Odoo 17+/19 : le service "user" (@web/core/user).
        // session.uid / session.userId peuvent être undefined selon le point d'entrée
        // (ex: navigation directe vers l'action via URL), alors que user.userId est
        // toujours renseigné une fois la session web chargée.
        const svcUid  = (user && user.userId) ? Number(user.userId) : null;
        const svcName = (user && user.name)   ? user.name           : null;

        const resolvedSessUid  = envUid || ctxSessUid || sesUid || svcUid || null;
        const resolvedSessName = sesName || svcName || null;

        sgaoLog(`SgaoEvaluateur setup: envUid=${envUid}, ctxSessUid=${ctxSessUid}, sesUid=${sesUid}, svcUid=${svcUid}, resolvedSessUid=${resolvedSessUid}, ctxUid=${ctxUid}`);

        const isImpersonating = !!(ctxUid && ctxUid !== resolvedSessUid);

        sgaoLog(`SgaoEvaluateur context ctxUid=${ctxUid}, resolvedSessUid=${resolvedSessUid}, isImpersonating=${isImpersonating}`);

        this.state = useState({
            screen:          "dashboard",
            detailOppId:     null,
            ficheOppId:      null,
            nbTotal:         0,
            nbSignatures:    0,
            userName:        ctxNom || resolvedSessName || "Évaluateur",
            selectedUid:     ctxUid || resolvedSessUid,
            selectedName:    ctxNom || resolvedSessName,
            isImpersonating:  isImpersonating,
            isReady:          false,
            isAdmin:          false,
            dashboardKpi:     { total: 0, enAnalyse: 0, soumises: 0 },
            dashboardRecentes:[],
        });
        onWillStart(async () => {
            sgaoLog("SgaoEvaluateur onWillStart started");
            try {
                // Utiliser les valeurs déjà résolues dans setup() — plus fiable
                const sessUid  = this.state.selectedUid || resolvedSessUid || null;
                const sessName = this.state.selectedName || resolvedSessName || null;

                sgaoLog(`SgaoEvaluateur onWillStart local sessUid=${sessUid}, sessName=${sessName}`);

                // ── Vérification admin : seul un admin peut choisir un autre évaluateur ──
                let isAdmin = false;
                if (sessUid) {
                    try {
                        const groups = await this.orm.call(
                            "res.users", "has_group", [[sessUid], "base.group_system"], {}
                        );
                        isAdmin = !!groups;
                    } catch(e) { 
                        sgaoLog(`SgaoEvaluateur admin check error: ${e.message}`);
                        isAdmin = false; 
                    }
                }
                this.state.isAdmin = isAdmin;
                sgaoLog(`SgaoEvaluateur isAdmin=${isAdmin}`);

                if (!isAdmin) {
                    // Un évaluateur ordinaire est toujours restreint à son propre uid.
                    this.state.selectedUid = sessUid;
                    this.state.selectedName = sessName;
                    this.state.isImpersonating = false;
                    if (this.state.screen === "choix") {
                        this.state.screen = "dashboard";
                    }
                } else {
                    // Pour un admin, l'uid choisi est ctxUid (s'il y en a un) ou sessUid par défaut
                    if (!this.state.selectedUid) {
                        this.state.selectedUid = ctxUid || sessUid;
                    }
                    this.state.isImpersonating = !!(ctxUid && ctxUid !== sessUid);
                    
                    // Un admin sans uid forcé dans le contexte → écran de choix
                    if (!ctxUid && this.state.screen !== "choix") {
                        this.state.screen = "choix";
                    }
                }

                if (this.state.screen === "choix") {
                    sgaoLog("SgaoEvaluateur screen is choix, exit early");
                    this.state.isReady = true;
                    return;
                }

                let uid = Number(this.state.selectedUid) || Number(sessUid) || Number(session.uid) || 0;
                sgaoLog(`SgaoEvaluateur loading data for uid=${uid}`);

                // [FIX-2] Élargir le domaine dashboard — même logique que EvEcranListe
                const STATUTS_EVALUATEUR = [
                    "affecte_evaluateur", "a_valider", "a_valider_budget",
                    "rejete_budget", "affecte_cd", "affecte_ro", "validee"
                ];

                if (uid) {
                    try {
                        const users = await this.orm.read("res.users", [uid], ["name"]);
                        if (users && users[0] && users[0].name) {
                            this.state.userName     = users[0].name;
                            this.state.selectedName = users[0].name;
                        }
                    } catch (e) {
                        sgaoLog(`SgaoEvaluateur res.users read error: ${e.message}`);
                        if (sessName) {
                            this.state.userName     = sessName;
                            this.state.selectedName = sessName;
                        }
                    }
                }

                let opps = [];
                if (uid) {
                    try {
                        opps = await this.orm.searchRead("sgao.opportunite",
                            ["&", "|", ["evaluateur_id","=",uid],
                                       ["participation_ids.evaluateur_id","=",uid],
                                  ["statut","in",STATUTS_EVALUATEUR]],
                            ["id","reference","code_affaire","objet","client","statut","jours_restants"],
                            { limit: 50, order: "date_remise asc", context: { active_test: false } });
                        sgaoLog(`SgaoEvaluateur searchRead count: ${opps.length}`);
                    } catch (e) {
                        sgaoLog(`SgaoEvaluateur searchRead error: ${e.message}`);
                    }
                }

                let enAnalyse = 0, enAttenteRO = 0;
                const recentes = [];
                for (const o of opps) {
                    const j = o.jours_restants || 0;
                    if (o.statut === "affecte_evaluateur") enAnalyse++;
                    if (["a_valider","a_valider_budget"].includes(o.statut)) enAttenteRO++;
                    if (recentes.length < 5) recentes.push({
                        ...o,
                        jours: j,
                        urgence_cls: urgCls(j),
                        statut_label: o.statut === "a_valider" ? "En attente RO" : statutLabel(o.statut),
                        statut_cls: statutCls(o.statut),
                    });
                }
                this.state.dashboardKpi      = { total: opps.length, enAnalyse, soumises: enAttenteRO };
                this.state.dashboardRecentes = recentes;
                this.state.nbTotal           = opps.length;
                sgaoLog(`SgaoEvaluateur onWillStart finished successfully total=${opps.length}`);
            } catch(e) { 
                sgaoLog(`SgaoEvaluateur onWillStart exception: ${e.message}`);
            }
            this.state.isReady = true;
        });
    }

    choisirEvaluateur(uid, name) {
        this.state.selectedUid      = uid;
        this.state.selectedName     = name;
        this.state.userName         = name;
        this.state.isImpersonating  = (uid !== session.uid);
        this.state.screen           = "liste";
        this._loadBadges();
    }

    async _loadBadges() {
        const uid = this.state.selectedUid || session.uid;
        try {
            // [FIX-2] Même liste de statuts élargie que EvEcranListe
            const STATUTS_EVALUATEUR = [
                "affecte_evaluateur", "a_valider", "a_valider_budget",
                "rejete_budget", "affecte_cd", "affecte_ro", "validee"
            ];
            const n = await this.orm.searchCount("sgao.opportunite", [
                "&", "|", ["evaluateur_id","=",uid],
                          ["participation_ids.evaluateur_id","=",uid],
                ["statut","in", STATUTS_EVALUATEUR],
            ], { context: { active_test: false } });
            this.state.nbTotal      = n;
            this.state.nbSignatures = 0;
        } catch (e) { /* silencieux */ }
    }

    navigate(screen, opts) {
        opts = opts || {};
        if (screen === "choix" && !this.state.isAdmin) {
            screen = "dashboard";
        }
        this.state.screen = screen;
        if (opts.detailOppId != null) this.state.detailOppId = Number(opts.detailOppId);
        if (opts.ficheOppId  != null) this.state.ficheOppId  = Number(opts.ficheOppId);
        this._loadBadges();
    }

    openDetail(oppId) {
        this.state.detailOppId = Number(oppId);
        this.state.ficheOppId  = Number(oppId);
        this.navigate("detail");
    }

    openFiche()     { this.navigate("fiche"); }
    openSignature() { this.navigate("signature"); }
    openChatbot()   { this.navigate("chatbot"); }
}

registry.category("actions").add("sgao_evaluateur_view", SgaoEvaluateur, { force: true });