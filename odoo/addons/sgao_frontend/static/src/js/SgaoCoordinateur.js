/** @odoo-module **/
import { fmt, urgCls, urgPillCls, statutLabel, statutCls, statutPillCls, initiales, fmtDate, fmtDevise, fmtDeviseCourt} from "./sgao_utils";

/**
 * SGAO — SgaoCoordinateur (Chef de Division / Coordinateur Étude)
 *
 * [v3] Support division principale :
 *   - domainDivision() filtre via division_principale_id pour les opps actives
 *     (statut affecte_cd) : seul le chef de division principale peut affecter
 *     un évaluateur. Les divisions secondaires ont un accès lecture distinct.
 *   - Nouveau composant SgaoDivisionSecondaire (tag sgao_division_secondaire_view)
 *     pour les chefs de divisions secondaires informées.
 *   - CdEcranDetail affiche la division principale dans le bloc Pôles & Équipe.
 *   - CdEcranAffectation vérifie que la division courante est bien la principale
 *     avant d'afficher le bouton d'affectation.
 */

import { Component, useState, onWillStart, useRef } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { registry } from "@web/core/registry";
import { session } from "@web/session";

/**
 * Construit le domain pour filtrer les opportunités d'une division.
 *
 * [v3] Pour les opps en affecte_cd (à affecter un évaluateur), on filtre
 * via division_principale_id — seul le chef de division principale voit
 * ces opps dans son flux d'action.
 * Pour les autres statuts (lecture), on cherche dans division_ids (toutes
 * les divisions, principale et secondaires).
 */
function domainDivision(uid, divisionId, extraClauses) {
    extraClauses = extraClauses || [];
    const activeFilter = [["active","=",true]];

    if (divisionId) {
        return activeFilter.concat([
            "|",
            ["participation_ids.division_ids", "in", [divisionId]],
            ["division_ids", "in", [divisionId]],
        ]).concat(extraClauses);
    }

    // Fallback sans divisionId — par chef de division ou coordinateur
    return [
        "|", "|",
        ["participation_ids.division_ids.chef_division_id", "=", uid],
        ["participation_ids.coordinateur_id", "=", uid],
        ["coordinateur_id", "=", uid],
    ].concat(extraClauses);
}

/* ══ Helpers DAO ══════════════════════════════════════════════ */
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

/* ══ ÉCRAN 1 — Liste ══════════════════════════════════════════ */
export class CdEcranListe extends Component {
    static template = "sgao_frontend.CdEcranListe";
    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
            userName: session.name || "Chef de Division",
            opps:[], loading:true, filtreStatut:"",
            divisionName: this.props.divisionName || "Ma Division",
            poleName:     this.props.poleName     || "",
            kpi:{ total:0, enEvaluation:0, aAffecter:0 },
            dateAujourd: new Date().toLocaleDateString("fr-FR",{weekday:"long",day:"2-digit",month:"2-digit",year:"numeric"}),
            chips:[
                {key:"",label:"Toutes"},{key:"affecte_evaluateur",label:"En analyse"},
                {key:"affecte_cd",label:"Affectée Division"},
            ],
        });
        onWillStart(() => this._load());
    }
    async _load() {
        this.state.loading = true;
        try {
            var defaultExtra = [["statut","in",["affecte_cd","affecte_evaluateur","a_valider"]]];
            var extra = this.state.filtreStatut ? [["statut","=",this.state.filtreStatut]] : defaultExtra;
            var opps = await this.orm.searchRead(
                "sgao.opportunite",
                domainDivision(session.uid, this.props.divisionId, extra),
                ["id","reference","code_affaire","objet","client","statut","budget_estime","devise",
                 "date_remise","jours_restants","pole_id","evaluateur_id","division_ids"],
                {limit:60, order:"date_create desc"}
            );



            var enEval=0, aAffecter=0;
            this.state.opps = opps.map(o => {
                var j=o.jours_restants||0;
                if (o.statut==="affecte_evaluateur") enEval++;
                if (o.statut==="affecte_cd")         aAffecter++;
                return Object.assign({},o,{
                    jours:j, urgence_cls:urgCls(j), budget_fmt:fmt(o.budget_estime),
                    statut_label:statutLabel(o.statut), statut_cls:statutPillCls(o.statut),
                    peut_affecter: o.statut==="affecte_cd",
                    peut_signer:o.statut==="validee",
                });
            });
            Object.assign(this.state.kpi,{total:opps.length, enEvaluation:enEval, aAffecter});
            if (!this.props.poleName && opps.length>0 && opps[0].pole_id)
                this.state.poleName = opps[0].pole_id[1];
        } catch(e) { console.error("CD Liste:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (CD Liste:)", { type: "warning", sticky: false }); } }
        finally { this.state.loading=false; }
    }
    setFiltre(key) { this.state.filtreStatut=key; this._load(); }
}

/* ══ ÉCRAN 2 — Détail ═════════════════════════════════════════ */
export class CdEcranDetail extends Component {
    static template = "sgao_frontend.CdEcranDetail";
    setup() {
        this.orm=useService("orm"); this.notification=useService("notification");
        this.state=useState({
            opp:null,loading:true,infoRows:[],wfSteps:[],circuit:[],
            maParticipation:null,participations:[],
            estDivisionPrincipale: null,
        });
        onWillStart(()=>this._load());
    }
    async _load() {
        this.state.loading=true;
        var oppId = this.props.initOppId ? Number(this.props.initOppId) : null;
        if (!oppId){this.state.loading=false;return;}
        try {
            var [res, participations] = await Promise.all([
                this.orm.read("sgao.opportunite",[oppId],
                    ["id","reference","code_affaire","objet","client","source","statut","budget_estime","devise",
                     "date_remise","jours_restants","pole_id","evaluateur_id","description","dao_ids",
                     "num_ordre","is_international","pays","ville",
                     "adresse_retrait","financement","caution_provisoire","has_rc","has_cps",
                     "date_publication","domaine","create_date"]),
                // [v3] Charger MA participation via division_principale_id OU division_ids
                this.orm.searchRead("sgao.participation.pole",
                    [["opportunite_id","=",oppId]],
                    ["id","role","evaluateur_id","coordinateur_id","statut","division_ids"],
                    {limit:10}),
            ]);
            var opp=res[0]; var j=opp.jours_restants||0;

            // [v3] Trouver MA participation et déterminer si je suis division principale ou secondaire
            var maParticipation = null;
            var estDivisionPrincipale = null;

            if (this.props.divisionId) {
                for (const p of participations) {
                    const divIds = p.division_ids || [];
                    if (divIds.includes(this.props.divisionId)) {
                        maParticipation = p;
                        estDivisionPrincipale = true;
                        break;
                    }
                }
            } else {
                maParticipation = participations[0] || null;
                estDivisionPrincipale = true;
            }

            this.state.estDivisionPrincipale = estDivisionPrincipale;
            this.state.maParticipation = maParticipation;

            var monEvaluateur = maParticipation && maParticipation.evaluateur_id
                ? maParticipation.evaluateur_id
                : opp.evaluateur_id;

            this.state.opp=Object.assign({},opp,{
                jours:j, urgence_cls:urgCls(j), budget_fmt:fmt(opp.budget_estime),
                statut_label:statutLabel(opp.statut),
                pole_nom:opp.pole_id?opp.pole_id[1]:"—",
                evaluateur_nom:monEvaluateur?monEvaluateur[1]:"—",
                evaluateur_initiales:monEvaluateur?initiales(monEvaluateur[1]):"?",
                avancement:(opp.statut==="validee"||opp.statut==="soumise")?100:opp.statut==="affecte_evaluateur"?60:0,
                caution_fmt:opp.caution_provisoire ? fmtDevise(opp.caution_provisoire, opp.devise) : "Non exigée",
                date_rem_fmt:opp.date_remise ? fmtDate(opp.date_remise) : "—",
                date_pub_fmt:opp.date_publication ? fmtDate(opp.date_publication) : "—",
                date_creation_fmt:opp.create_date ? opp.create_date.split(" ")[0] : "—",
                dao_ids:[],
            });

            this.state.infoRows=[
                {lbl:"Référence",val:opp.reference},
                {lbl:"N° ordre source",val:opp.num_ordre||"—"},
                {lbl:"Intitulé",val:opp.objet},
                {lbl:"Client",val:opp.client},
                {lbl:"Source",val:opp.source||"—"},
                {lbl:"Pays / Ville",val:(opp.pays||"—")+(opp.ville?" — "+opp.ville:"")},
                {lbl:"International",val:opp.is_international?"Oui":"Non"},
                {lbl:"Budget estimé",val:fmt(opp.budget_estime)+" MAD"},
                {lbl:"Caution provisoire",val:opp.caution_provisoire?fmt(opp.caution_provisoire)+" MAD":"Non exigée"},
                {lbl:"Financement",val:opp.financement||"—"},
                {lbl:"Date de remise",val:fmtDate(opp.date_remise)},
                {lbl:"Adresse retrait",val:opp.adresse_retrait||"—"},
                {lbl:"Statut",val:statutLabel(opp.statut)},
            ];

            var order=["initialise","selectionne_etude","affecte_cd","affecte_evaluateur","validee"];
            var idx=order.indexOf(opp.statut);
            this.state.wfSteps=["Initialisé","Sélectionné Étude","En Évaluation","Validée"].map((label,i)=>({
                label, icon:i<idx?"✓":"●",
                bg:i<idx?"#E8F7EF":i===idx?"#E0EEF8":"#EEF3F7",
                color:i<idx?"#16a34a":i===idx?"#1A5472":"#7A99AB",
            }));

            this.state.circuit=[
                {label:"Affectation Division",icon:"✅",detail:"DP → Division",color:"#16a34a",active:true},
                {label:"Assignation Évaluateur",icon:monEvaluateur?"✅":"⏳",
                 detail:monEvaluateur?"CD → "+monEvaluateur[1]:"En attente",
                 color:monEvaluateur?"#16a34a":"#C4620C",active:true},
                {label:"Évaluation Ingénieur",icon:"⏳",
                 detail:opp.statut==="affecte_evaluateur"?"En cours":"En attente",
                 color:opp.statut==="affecte_evaluateur"?"#C4620C":"#7A99AB",
                 active:opp.statut==="affecte_evaluateur"},
                {label:"Validation CD",icon:"⏳",detail:"En attente",color:"#7A99AB",active:false},
                {label:"Signature Électronique",icon:"⏳",detail:"En attente",color:"#7A99AB",active:false},
            ];

            try {
                const daoAtts = await this._loadDaoAttachments(oppId);
                Object.assign(this.state.opp, buildDaoByType(daoAtts));
            } catch(e) {}
            if (opp.dao_ids&&opp.dao_ids.length>0) {
                var daos=await this.orm.read("sgao.dossier.dao",opp.dao_ids,["id","name"]);
                this.state.opp.dao_ids=daos;
            }

            // Charger toutes les participations via méthode sudo (contourne les record rules)
            try {
                const allParts = await this.orm.call(
                    "sgao.opportunite",
                    "get_participations_for_coordinateur",
                    [[oppId]]
                );
                console.log("[SGAO-CD] allParts reçus:", allParts.length, allParts.map(p => ({id:p.id, role:p.role, pole:p.pole_id})));
                this.state.participations = allParts.map(p => {
                    return {
                        ...p,
                        pole_nom:           p.pole_id ? p.pole_id[1] : "—",
                        filiale_nom:        p.company_id ? p.company_id[1] : "—",
                        ro_nom:             p.responsable_offre_id ? p.responsable_offre_id[1] : "—",
                        coord_nom:          p.coordinateur_id ? p.coordinateur_id[1] : "—",
                        eval_nom:           p.evaluateur_id ? p.evaluateur_id[1] : "—",
                        is_porteur:         p.role === "porteur",
                        nb_divisions:       (p.division_ids || []).length,
                    };
                });
            } catch(pe) {
                console.warn("CdEcranDetail participations load failed:", pe);
            }
        } catch(e){console.warn("CD Detail:",e);}
        finally{this.state.loading=false;}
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

    // [v3] Peut affecter un évaluateur uniquement si division principale
    get peutAffecterEvaluateur() {
        return this.state.estDivisionPrincipale !== false
            && this.state.opp
            && this.state.opp.statut === "affecte_cd";
    }
}

/* ══ ÉCRAN 3 — Affectation évaluateur ════════════════════════ */
export class CdEcranAffectation extends Component {
    static template = "sgao_frontend.CdEcranAffectation";
    setup() {
        this.orm=useService("orm"); this.notification=useService("notification");
        this.state=useState({
            oppsOptions:[],selectedOppId:this.props.initOppId ? Number(this.props.initOppId) : false,
            opp:null,evaluateurs:[],selectedEvalId:false,
            instructions:"",showModal:false,confirmed:false,loading:true,
            divisionName:this.props.divisionName||"Ma Division",
            // [v3] Indique si l'opp sélectionnée a cette division comme principale
            estDivisionPrincipale: true,
            divPrincipaleNom: "",
        });
        onWillStart(()=>this._load());
    }
    async _load() {
        this.state.loading=true;
        try {
            // [v3] Filtre via division_principale_id pour affecte_cd
            var domain=domainDivision(session.uid,this.props.divisionId,[["statut","=","affecte_cd"]]);
            const evalGroupData = await this.orm.searchRead("ir.model.data", [["module", "=", "sgao_base"], ["name", "=", "group_evaluateur_opp"]], ["res_id"]);
            const evalGroupId = evalGroupData.length ? evalGroupData[0].res_id : false;
            const evalDomain = [["active", "=", true], ["login", "!=", "admin"]];
            if (evalGroupId) {
                evalDomain.push(["group_ids", "in", [evalGroupId]]);
            }
            var [opps,users]=await Promise.all([
                this.orm.searchRead("sgao.opportunite",domain,
                    ["id","reference","code_affaire","objet","client","budget_estime","devise","date_remise","pole_id"],
                    {limit:50,order:"date_create desc"}),
                this.orm.searchRead("res.users",
                    evalDomain,
                    ["id","name","email"],{limit:200,order:"name"}),
            ]);
            this.state.oppsOptions=opps;
            this.state.evaluateurs=users.map(u=>Object.assign({},u,{initiales:initiales(u.name)}));
            if (this.state.selectedOppId) await this._loadOppDetails();
        } catch(e){console.warn("CD Affectation:",e);}
        finally{this.state.loading=false;}
    }
    async _loadOppDetails() {
        if (!this.state.selectedOppId){this.state.opp=null;return;}
        try {
            var [opp]=await this.orm.read("sgao.opportunite",[this.state.selectedOppId],
                ["id","reference","code_affaire","objet","client","budget_estime","devise","date_remise"]);
            this.state.opp=Object.assign({},opp,{budget_fmt:fmt(opp.budget_estime),date_remise:fmtDate(opp.date_remise)});

            // [v3] Vérifier si ma division est bien la principale sur cette participation
            if (this.props.divisionId) {
                const parts = await this.orm.searchRead("sgao.participation.pole",
                    [["opportunite_id","=",this.state.selectedOppId]],
                    ["id","division_ids"],
                    {limit:10});
                let estPrinc = false;
                let divPrincNom = "—";
                for (const p of parts) {
                    const divIds = p.division_ids || [];
                    if (divIds.includes(this.props.divisionId)) {
                        estPrinc = true;
                        break;
                    }
                }
                this.state.estDivisionPrincipale = estPrinc;
                this.state.divPrincipaleNom = divPrincNom;
            }
        } catch(e){console.warn("CD AffectDetail:",e);}
    }
    async onOppChange(ev) {
        this.state.selectedOppId=ev.target.value?Number(ev.target.value):false;
        this.state.selectedEvalId=false;
        await this._loadOppDetails();
    }
    selectEval(id){this.state.selectedEvalId=(this.state.selectedEvalId===id)?false:id;}
    get evalNom(){
        if (!this.state.selectedEvalId) return "—";
        var f=this.state.evaluateurs.find(x=>x.id===Number(this.state.selectedEvalId));
        return f?f.name:"—";
    }
    ouvrirModal() {
        if (!this.state.selectedOppId){this.notification.add("Sélectionnez une opportunité",{type:"warning"});return;}
        if (!this.state.selectedEvalId){this.notification.add("Sélectionnez un évaluateur",{type:"warning"});return;}
        // [v3] Bloquer si division secondaire
        if (this.state.estDivisionPrincipale === false) {
            this.notification.add(
                `Votre division est secondaire sur cette opportunité. L'affectation est pilotée par : ${this.state.divPrincipaleNom}`,
                {type:"warning"}
            );
            return;
        }
        this.state.showModal=true;
    }
    closeModal(){this.state.showModal=false;}
    async finaliserAffectation() {
        this.state.showModal=false;
        try {
            await this.orm.call(
                "sgao.opportunite",
                "action_affecter_evaluateur",
                [[this.state.selectedOppId]],
                {
                    evaluateur_id: Number(this.state.selectedEvalId),
                    instructions:  this.state.instructions || null,
                    division_id:   this.props.divisionId || null,
                }
            );
            this.notification.add("Affecté à "+this.evalNom+" ✓",{type:"success"});
            this.state.confirmed=true;
            setTimeout(()=>{ if(this.props.onNavigate) this.props.onNavigate("liste"); },1500);
        } catch(e){
            this.notification.add("Erreur : "+((e.data&&e.data.message)||e.message),{type:"danger"});
        }
    }
}

/* ══════════════════════════════════════════════════════════════
   [v3] COMPOSANT — SgaoDivisionSecondaire
   Tag OWL : sgao_division_secondaire_view
   Interface complète pour les chefs de divisions secondaires :
     - Écran liste : toutes les opportunités où la division est secondaire
     - Écran détail : vue complète d'une opportunité (lecture seule)
══════════════════════════════════════════════════════════════ */
export class SgaoDivisionSecondaire extends Component {
    static template = "sgao_frontend.SgaoDivisionSecondaire";
    static props    = ["*"];

    setup() {
        this.orm          = useService("orm");
        this.notification = useService("notification");

        const ctx = this.props.action?.context || {};
        this.divisionId  = ctx.sgao_division_secondaire_id || null;
        this.divisionNom = ctx.sgao_division_secondaire_nom || "Ma Division";

        this.state = useState({
            screen:       "liste",   // "liste" | "detail"
            detailOppId:  null,
            loading:      true,
            opps:         [],
            // détail
            opp:          null,
            participation: null,
            loadingDetail: false,
            // KPIs
            kpi: { total: 0, enCours: 0, urgentes: 0 },
            dateAujourd: new Date().toLocaleDateString("fr-FR", {
                weekday: "long", day: "2-digit", month: "2-digit", year: "numeric"
            }),
        });
        onWillStart(() => this._loadListe());
    }

    /* ── Écran liste ──────────────────────────────────────────── */
    async _loadListe() {
        this.state.loading = true;
        try {
            // Toutes les opps où ma division est dans division_ids
            // (principale OU secondaire — on filtre ensuite)
            const domain = this.divisionId
                ? [["active","=",true],
                   ["participation_ids.division_ids","in",[this.divisionId]]]
                : [["active","=",true],
                   ["participation_ids.division_ids.chef_division_id","=",session.uid]];

            const opps = await this.orm.searchRead(
                "sgao.opportunite", domain,
                ["id","reference","code_affaire","objet","client","statut",
                 "budget_estime","devise","date_remise","jours_restants","pole_id"],
                { limit: 100, order: "date_create desc" }
            );

            // Pour chaque opp, charger la participation pour savoir
            // si la division est principale ou secondaire
            const oppIds = opps.map(o => o.id);
            const parts = oppIds.length ? await this.orm.searchRead(
                "sgao.participation.pole",
                [["opportunite_id","in",oppIds]],
                ["id","opportunite_id","division_ids",
                 "coordinateur_id","evaluateur_id","statut"],
                { limit: 500 }
            ) : [];

            // Map oppId → participation avec info principale/secondaire
            const partMap = {};
            for (const p of parts) {
                const oppId = Array.isArray(p.opportunite_id) ? p.opportunite_id[0] : p.opportunite_id;
                const divIds = p.division_ids || [];
                if (!this.divisionId || divIds.includes(this.divisionId)) {
                    const estSecondaire = divPrincId !== null && divPrincId !== this.divisionId;
                    // Garder uniquement si secondaire (ou si pas de principale définie)
                    if (!partMap[oppId] || estSecondaire) {
                        partMap[oppId] = {
                            ...p,
                            est_secondaire:     estSecondaire,
                            coord_nom: p.coordinateur_id
                                ? (Array.isArray(p.coordinateur_id) ? p.coordinateur_id[1] : "—") : "—",
                            eval_nom:  p.evaluateur_id
                                ? (Array.isArray(p.evaluateur_id) ? p.evaluateur_id[1] : "—") : "—",
                            statut_label: statutLabel(p.statut),
                        };
                    }
                }
            }

            // Ne garder que les opps où la division est secondaire
            let total = 0, enCours = 0, urgentes = 0;
            this.state.opps = opps
                .filter(o => partMap[o.id] && partMap[o.id].est_secondaire)
                .map(o => {
                    const j = o.jours_restants || 0;
                    total++;
                    if (["affecte_cd","affecte_evaluateur","a_valider"].includes(o.statut)) enCours++;
                    if (j > 0 && j <= 7) urgentes++;
                    return {
                        ...o,
                        jours:        j,
                        urgence_cls:  urgCls(j),
                        budget_fmt:   fmt(o.budget_estime),
                        statut_label: statutLabel(o.statut),
                        statut_cls:   statutPillCls(o.statut),
                        pole_nom:     o.pole_id ? o.pole_id[1] : "—",
                        participation: partMap[o.id],
                    };
                });

            Object.assign(this.state.kpi, { total, enCours, urgentes });
        } catch(e) {
            console.error("SgaoDivisionSecondaire._loadListe:", e);
            this.notification.add("Erreur lors du chargement", { type: "warning" });
        } finally {
            this.state.loading = false;
        }
    }

    /* ── Écran détail ─────────────────────────────────────────── */
    async ouvrirDetail(oppId) {
        this.state.screen       = "detail";
        this.state.detailOppId  = oppId;
        this.state.opp          = null;
        this.state.participation = null;
        this.state.loadingDetail = true;
        try {
            const [opp] = await this.orm.read("sgao.opportunite", [oppId],
                ["id","reference","code_affaire","objet","client","statut","budget_estime","devise",
                 "date_remise","jours_restants","pole_id","domaine","description",
                 "num_ordre","pays","ville","financement","caution_provisoire",
                 "has_rc","has_cps","date_publication","create_date"]);
            if (opp) {
                const j = opp.jours_restants || 0;
                this.state.opp = {
                    ...opp,
                    budget_fmt:        fmt(opp.budget_estime),
                    caution_fmt:       opp.caution_provisoire ? fmtDevise(opp.caution_provisoire, opp.devise) : "Non exigée",
                    date_rem_fmt:      fmtDate(opp.date_remise),
                    date_pub_fmt:      fmtDate(opp.date_publication),
                    date_creation_fmt: opp.create_date ? opp.create_date.split(" ")[0] : "—",
                    jours:             j,
                    urgence_cls:       urgCls(j),
                    statut_label:      statutLabel(opp.statut),
                    pole_nom:          opp.pole_id ? opp.pole_id[1] : "—",
                };
            }

            // Participation liée à cette division
            const parts = await this.orm.searchRead("sgao.participation.pole",
                [["opportunite_id","=",oppId]],
                ["id","pole_id","coordinateur_id","evaluateur_id","statut",
                 "division_ids","fiche_statut","decision_fiche"],
                { limit: 10 });

            for (const p of parts) {
                const divIds = p.division_ids || [];
                if (!this.divisionId || divIds.includes(this.divisionId)) {
                    this.state.participation = {
                        ...p,
                        pole_nom:           p.pole_id ? p.pole_id[1] : "—",
                        coord_nom:          p.coordinateur_id ? p.coordinateur_id[1] : "—",
                        eval_nom:           p.evaluateur_id ? p.evaluateur_id[1] : "—",
                        statut_label:  statutLabel(p.statut),
                        nb_divisions:  divIds.length,
                        decision_label: p.decision_fiche === "go" ? "GO ✓"
                            : p.decision_fiche === "nogo" ? "NOT GO ✗" : "En attente",
                        decision_cls: p.decision_fiche === "go" ? "sgao-pill-green"
                            : p.decision_fiche === "nogo" ? "sgao-pill-red" : "sgao-pill-gray",
                    };
                    break;
                }
            }
        } catch(e) {
            console.error("SgaoDivisionSecondaire.ouvrirDetail:", e);
            this.notification.add("Erreur lors du chargement du détail", { type: "warning" });
        } finally {
            this.state.loadingDetail = false;
        }
    }

    retourListe() {
        this.state.screen = "liste";
        this.state.opp    = null;
        this.state.participation = null;
    }
}

/* ══ COMPOSANT RACINE ════════════════════════════════════════ */
export class SgaoCoordinateur extends Component {
    static template   = "sgao_frontend.SgaoCoordinateur";
    static components = {CdEcranListe,CdEcranDetail,CdEcranAffectation};
    static props      = ["*"];

    setup() {
        this.orm    = useService("orm");
        this.action = useService("action");

        const ctx          = this.props.action?.context || {};
        this.divisionId    = ctx.sgao_division_id   || null;
        this.divisionName  = ctx.sgao_division_name || "Ma Division";
        this.poleName      = ctx.sgao_pole_name     || "";

        this.state = useState({
            userName: session.name || "Coordinateur",
            screen:"liste", detailOppId:null, affectOppId:null,
            nbTotal:0,
        });
        onWillStart(()=>this._loadBadges());
    }

    async _loadBadges() {
        try {
            // [v3] Compter via division_principale_id ET division_ids (toutes les opps visibles)
            var domBase = this.divisionId
                ? [["active","=",true], "|", ["participation_ids.division_ids","in",[this.divisionId]]]
                : [["active","=",true],"|", ["participation_ids.division_ids.chef_division_id","=",session.uid]];
            this.state.nbTotal = await this.orm.searchCount("sgao.opportunite", domBase);
        } catch(e){}
    }

    navigate(screen,opts) {
        opts=opts||{};
        this.state.screen=screen;
        this.state.detailOppId=opts.detailOppId ? Number(opts.detailOppId) : null;
        this.state.affectOppId=opts.affectOppId ? Number(opts.affectOppId) : null;
        this._loadBadges();
    }
    openDetail(oppId)      { this.navigate("detail",     {detailOppId:oppId}); }
    openAffectation(oppId) { this.navigate("affectation",{affectOppId:oppId}); }
}

registry.category("actions").add("sgao_coordinateur_view",       SgaoCoordinateur,       { force: true });
// sgao_division_secondaire_view supprimé — tous les coordinateurs utilisent sgao_coordinateur_view