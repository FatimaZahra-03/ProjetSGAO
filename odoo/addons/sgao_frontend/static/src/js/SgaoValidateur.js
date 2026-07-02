/** @odoo-module **/
// [FIX] Import utilitaires partagés — évite la redéclaration
import { fmt, urgCls, fmtDevise, fmtDeviseCourt, fmtDate} from "./sgao_utils";
/**
 * SGAO — SgaoValidateur (Validateur Budgétaire — DG / DTS)
 * Composant OWL principal — router 3 écrans :
 *   - VbEcranDashboard  : KPIs + file d'attente urgente
 *   - VbEcranListe      : Liste des opportunités en attente de validation budget
 *   - VbEcranValidation : Formulaire de validation budgétaire (GO / NOT GO)
 *   - SgaoValidateur    : Composant racine (enregistré comme action client)
 */

import { Component, useState, onWillStart } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { registry } from "@web/core/registry";
import { session } from "@web/session";

/* ── Helpers ── */
/* ══════════════════════════════════════════════════════
   ÉCRAN 1 — Tableau de bord Validateur Budgétaire
══════════════════════════════════════════════════════ */

function guessDaoType(name) {
  const t = (name||'').toLowerCase();
  if (['rc','reglement','règlement','consultation'].some(p=>t.includes(p))) return 'rc';
  if (['cps','prescriptions','special','cahier'].some(p=>t.includes(p))) return 'cps';
  if (['acte','engagement'].some(p=>t.includes(p))) return 'acte';
  if (['bpu','bordereau','prix'].some(p=>t.includes(p))) return 'bpu';
  return 'autre';
}
function buildDaoByType(attachments) {
  const byType={rc:null,cps:null,acte:null,bpu:null};
  for(const att of(attachments||[])){const type=guessDaoType(att.name);if(type in byType&&!byType[type])byType[type]=att;}
  return {
    dao_rc:byType.rc?byType.rc.id:false,dao_rc_name:byType.rc?byType.rc.name:false,
    dao_cps:byType.cps?byType.cps.id:false,dao_cps_name:byType.cps?byType.cps.name:false,
    dao_acte:byType.acte?byType.acte.id:false,dao_acte_name:byType.acte?byType.acte.name:false,
    dao_bpu:byType.bpu?byType.bpu.id:false,dao_bpu_name:byType.bpu?byType.bpu.name:false,
    has_rc:!!byType.rc,has_cps:!!byType.cps,
  };
}

export class VbEcranDashboard extends Component {
  static template = "sgao_frontend.VbEcranDashboard";

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.action       = useService("action");
    this.state = useState({
      userName: session.name || "Validateur Budgétaire",
      kpi: { enAttente: 0, valideGo: 0, rejete: 0, totalTraite: 0 },
      oppUrgentes: [],
      loading: true,
    });
    onWillStart(() => this._load());
  }

  async _load() {
    this.state.loading = true;
    try {
      const [enAttente, valideGo, rejete, urgentes] = await Promise.all([
        this.orm.searchCount("sgao.opportunite", [
          ["statut", "=", "a_valider_budget"],
        ]),
        this.orm.searchCount("sgao.opportunite", [
          ["statut", "in", ["a_valider", "validee", "soumise"]],
        ]),
        this.orm.searchCount("sgao.opportunite", [
          ["statut", "=", "rejete_budget"],
        ]),
        this.orm.searchRead(
          "sgao.opportunite",
          [
            ["statut", "=", "a_valider_budget"],
          ],
          ["id","reference","code_affaire","objet","client","budget_estime","devise","caution_provisoire",
           "date_remise","jours_restants","pole_id","evaluateur_id"],
          { limit: 5, order: "date_remise asc" }
        ),
      ]);

      this.state.kpi = {
        enAttente,
        valideGo,
        rejete,
        totalTraite: valideGo + rejete,
      };

      this.state.oppUrgentes = urgentes.map(o => ({
        ...o,
        jours: o.jours_restants || 0,
        urgence_cls: urgCls(o.jours_restants || 0),
        budget_fmt: fmt(o.budget_estime),
        pole_nom: o.pole_id ? o.pole_id[1] : "—",
        eval_nom: o.evaluateur_id ? o.evaluateur_id[1] : "—",
      }));
    } catch(e) { console.error("VB Dashboard:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (VB Dashboard:)", { type: "warning", sticky: false }); } }
    finally { this.state.loading = false; }
  }

  ouvrirValidation(opp) {
    if (this.props.onOpenValidation) this.props.onOpenValidation(opp.id);
  }
  goListe() {
    if (this.props.onNavigate) this.props.onNavigate("liste");
  }
}

/* ══════════════════════════════════════════════════════
   ÉCRAN 2 — File d'attente (budget ≥ 5M, statut a_valider_budget)
══════════════════════════════════════════════════════ */
export class VbEcranListe extends Component {
  static template = "sgao_frontend.VbEcranListe";

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.action       = useService("action");
    this.state = useState({
      opps: [],
      loading: true,
      search: "",
    });
    onWillStart(() => this._load());
  }

  async _load() {
    this.state.loading = true;
    try {
      const opps = await this.orm.searchRead(
        "sgao.opportunite",
        [
          ["statut", "=", "a_valider_budget"],
        ],
        ["id","reference","code_affaire","objet","client","budget_estime","devise","caution_provisoire",
         "financement","date_remise","jours_restants","pole_id","evaluateur_id","statut","has_rc","has_cps"],
        { limit: 80, order: "date_remise asc" }
      );

      this.state.opps = opps.map(o => ({
        ...o,
        jours: o.jours_restants || 0,
        urgence_cls: urgCls(o.jours_restants || 0),
        budget_fmt: fmt(o.budget_estime),
        caution_fmt: fmt(o.caution_provisoire),
        pole_nom: o.pole_id ? o.pole_id[1] : "—",
        eval_nom: o.evaluateur_id ? o.evaluateur_id[1] : "—",
      }));
    } catch(e) { console.error("VB Liste:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (VB Liste:)", { type: "warning", sticky: false }); } }
    finally { this.state.loading = false; }
  }

  get oppsFiltrees() {
    if (!this.state.search) return this.state.opps;
    const q = this.state.search.toLowerCase();
    return this.state.opps.filter(o =>
      (o.reference||"").toLowerCase().includes(q) ||
      (o.objet||"").toLowerCase().includes(q) ||
      (o.client||"").toLowerCase().includes(q)
    );
  }

  ouvrirValidation(opp, ev) {
    ev.stopPropagation();
    if (this.props.onOpenValidation) this.props.onOpenValidation(opp.id);
  }
}

/* ══════════════════════════════════════════════════════
   ÉCRAN 3 — Formulaire de validation budgétaire
══════════════════════════════════════════════════════ */
export class VbEcranValidation extends Component {
  static template = "sgao_frontend.VbEcranValidation";

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.action       = useService("action");
    this.state = useState({
      oppsOptions:    [],
      selectedOppId:  this.props.initOppId || false,
      opp:            null,
      avis:           "",        // "go" | "nogo"
      motifsVb:       [],
      justifLines:    [],
      budgetAlloue:   "",
      conditionBudget: "",
      motifRefus:     "",
      saving:         false,
      showModal:      false,
      loading:        true,
    });
    onWillStart(() => this._load());
  }

  async _load() {
    this.state.loading = true;
    try {
      const opps = await this.orm.searchRead(
        "sgao.opportunite",
        [
          ["statut", "=", "a_valider_budget"],
        ],
        ["id","reference","code_affaire","objet","client","budget_estime","devise","caution_provisoire",
         "financement","domaine","date_remise","pole_id","evaluateur_id"],
        { limit: 80, order: "date_remise asc" }
      );
      this.state.oppsOptions = opps;

      // Si oppId passé en prop
      if (this.state.selectedOppId) {
        await this._loadOppDetails();
      }
    } catch(e) { console.error("VB Validation load:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (VB Validation load:)", { type: "warning", sticky: false }); } }
    finally { this.state.loading = false; }
  }

  async _loadOppDetails() {
    if (!this.state.selectedOppId) { this.state.opp = null; return; }
    try {
      // active_test:false — l'opp peut être archivée (active=False) dans les données existantes
      const oppList = await this.orm.searchRead(
        "sgao.opportunite",
        [["id","=",this.state.selectedOppId]],
        ["id","reference","code_affaire","objet","client","budget_estime","devise","caution_provisoire",
         "financement","domaine","date_remise","jours_restants","pole_id","evaluateur_id","statut","has_rc","has_cps",
         "source","type_ao","is_international","pays","ville","adresse_retrait","date_publication","create_date"],
        { context: { active_test: false } }
      );
      const [opp] = oppList;
      this._setOpp(opp);
    } catch(e) { console.error("VB Validation detail:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (VB Validation detail:)", { type: "warning", sticky: false }); } }
  }

  _setOpp(opp) {
    const j = opp.jours_restants || 0;
    this.state.opp = {
      ...opp,
      jours:         j,
      urgence_cls:   urgCls(j),
      budget_fmt:    fmt(opp.budget_estime),
      caution_fmt:   opp.caution_provisoire ? fmtDevise(opp.caution_provisoire, opp.devise) : "Non exigée",
      date_rem_fmt:  opp.date_remise ? fmtDate(opp.date_remise) : "—",
      date_pub_fmt:  opp.date_publication ? fmtDate(opp.date_publication) : "—",
      date_creation_fmt: opp.create_date ? opp.create_date.split(" ")[0] : "—",
      pole_nom:      opp.pole_id ? opp.pole_id[1] : "—",
      eval_nom:      opp.evaluateur_id ? opp.evaluateur_id[1] : "—",
      financement_label: {
        etat: "Budget de l'État",
        fonds_propres: "Fonds propres",
        bailleur: "Bailleur international",
        ppp: "Partenariat Public-Privé",
        fonds_regionaux: "Fonds régionaux",
      }[opp.financement] || (opp.financement || "—"),
      source_label: {
        maroc_business:"Maroc Business", portail_ao:"Portail AO",
        banque_mondiale:"Banque Mondiale", bad:"BAD", berd:"BERD",
        pnud:"PNUD", ue:"UE", autre:"Autre",
      }[opp.source] || opp.source || "—",
      domaine_label: {
        hydraulique:"Hydraulique & Eau potable", assainissement:"Assainissement",
        infrastructure:"Infrastructure routière", batiment:"Bâtiment & Génie civil",
        environnement:"Environnement & Impact", geotechnique:"Géotechnique",
        si:"Systèmes d'information", energie:"Énergie", conseil:"Conseil", autre:"Autre",
      }[opp.domaine] || opp.domaine || "—",
      type_label: {
        ao_ouvert:"AO Ouvert", ao_restreint:"AO Restreint",
        consultation_directe:"Consultation Directe", consultation_restreinte:"Consultation Restreinte",
        ami:"AMI", demande_proposition:"DP", demande_qualification:"DQ",
        gre_a_gre:"Gré à gré", autre_type:"Autre",
      }[opp.type_ao] || opp.type_ao || "—",
    };
    // Pré-remplir le budget alloué avec le budget estimé
    this.state.budgetAlloue = opp.budget_estime ? String(opp.budget_estime) : "";
    this._loadDaoForOpp(opp.id);
  }


  async _loadDaoForOpp(oppId) {
    try {
      const daoAtts = await this._loadDaoAttachments(oppId);
      if (this.state.opp) Object.assign(this.state.opp, buildDaoByType(daoAtts));
    } catch(e) {}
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

  async onOppChange(ev) {
    this.state.selectedOppId = ev.target.value ? Number(ev.target.value) : false;
    this.state.avis = "";
    this.state.budgetAlloue = "";
    this.state.conditionBudget = "";
    this.state.motifRefus = "";
    await this._loadOppDetails();
    this._loadMotifsVb();  // Précharger les motifs
  }

  selectAvis(val) {
    this.state.avis = this.state.avis === val ? "" : val;
  }

  ouvrirModal() {
    if (!this.state.selectedOppId) {
      this.notification.add("Sélectionnez une opportunité", { type: "warning" }); return;
    }
    if (!this.state.avis) {
      this.notification.add("Choisissez un avis GO ou NOT GO", { type: "warning" }); return;
    }
    if (this.state.avis === "nogo" && this.state.justifLines.filter(l => l.motif_label || l.commentaire).length === 0) {
      this.notification.add("Ajoutez au moins une justification pour le NOT GO.", { type: "warning" }); return;
    }
    this._syncJustifVb();
    this.state.showModal = true;
  }

  closeModal() { this.state.showModal = false; }

  selectNogoVb() {
    this.state.avis = 'nogo';
    if (!this.state.justifLines.length) {
      this.state.justifLines = [{ motif_key: '', motif_label: '', commentaire: '', label_or_comment: '' }];
    }
    this._loadMotifsVb();
  }

  async _loadMotifsVb() {
    if (this.state.motifsVb.length) return;
    const m = await this.orm.call(
      "sgao.justification.helper", "get_motifs", ["validateur_budgetaire"]
    );
    this.state.motifsVb = [{ key: "", label: "-- Sélectionner un motif --" }, ...m];
  }

    onJustifSelectChangeVb(idx, ev) {
    const key = ev.target.value || "";
    const lines = [...this.state.justifLines];
    if (key === "__libre__") {
      lines[idx] = { ...lines[idx], motif_key: "", motif_label: "", commentaire: lines[idx].commentaire || "", label_or_comment: "" };
    } else {
      const motifs = this.state.motifsVb;
      const found = motifs.find(m => m.key === key);
      lines[idx] = { ...lines[idx], motif_key: key, motif_label: found ? found.label : "", commentaire: "", label_or_comment: found ? found.label : "" };
    }
    this.state.justifLines = lines;
  }

  onJustifInputVb(idx, ev) {
    const val = ev.target.value || "";
    const motifs = this.state.motifsVb;
    // Chercher si la valeur correspond à un motif prédéfini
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
  }
  addJustifLineVb() {
    this.state.justifLines = [...this.state.justifLines, { motif_key: "", motif_label: "", commentaire: "", label_or_comment: "" }];
  }

  removeJustifLineVb(idx) {
    this.state.justifLines = this.state.justifLines.filter((_, i) => i !== idx);
    this._syncJustifVb();
  }

  onJustifMotifChangeVb(idx, ev) {
    const key = ev.target.value || "";
    const found = this.state.motifsVb.find(m => m.key === key);
    const lines = [...this.state.justifLines];
    lines[idx] = { ...lines[idx], motif_key: key, motif_label: found ? found.label : "" };
    this.state.justifLines = lines;
    this._syncJustifVb();
  }

  onJustifCommentChangeVb(idx, ev) {
    const lines = [...this.state.justifLines];
    lines[idx] = { ...lines[idx], commentaire: ev.target.value };
    this.state.justifLines = lines;
    this._syncJustifVb();
  }

  _syncJustifVb() {
    const parts = this.state.justifLines.map(l => {
      const m = l.motif_label || "";
      const co = l.commentaire || "";
      return m && co ? `${m} — ${co}` : (m || co);
    }).filter(Boolean);
    this.state.motifRefus = parts.join("\n");
  }

  async confirmerAvis() {
    this.state.showModal = false;
    this.state.saving = true;
    try {
      if (this.state.avis === "go") {
        // Si budget alloué différent, on le met à jour d'abord
        const budgetAlloue = parseFloat(this.state.budgetAlloue) || 0;
        if (budgetAlloue && budgetAlloue !== this.state.opp.budget_estime) {
          await this.orm.write("sgao.opportunite", [this.state.selectedOppId], {
            budget_estime: budgetAlloue,
          });
        }
        await this.orm.call("sgao.opportunite", "action_valider_budget", [[this.state.selectedOppId]]);
        // Message de traçabilité
        let msg = `✅ Budget approuvé par ${session.name || "Validateur"}`;
        if (budgetAlloue) msg += `\nBudget alloué : ${fmt(budgetAlloue)}`;
        if (this.state.conditionBudget) msg += `\nConditions : ${this.state.conditionBudget}`;
        await this.orm.call("sgao.opportunite", "message_post", [[this.state.selectedOppId]], { body: msg });
        this.notification.add("Budget approuvé — GO ✓", { type: "success" });
      } else {
        const lines = this.state.justifLines.filter(l => l.motif_key || l.commentaire || l.label_or_comment).map(l => ({...l, commentaire: l.commentaire || l.label_or_comment || ""}));
        await this.orm.call(
          "sgao.opportunite",
          "rejeter_budget_avec_justification",
          [[this.state.selectedOppId], lines]
        );
        this.notification.add("Budget rejeté — NOT GO ✗", { type: "warning" });
      }
      // Réinitialiser et recharger
      this.state.opp = null;
      this.state.selectedOppId = false;
      this.state.avis = "";
      this.state.budgetAlloue = "";
      this.state.conditionBudget = "";
      this.state.motifRefus = "";
      await this._load();
      if (this.props.onNavigate) this.props.onNavigate("dashboard");
    } catch(e) {
      this.notification.add("Erreur : " + (e.data?.message || e.message || "Action impossible"), { type: "danger" });
    } finally { this.state.saving = false; }
  }
}

/* ══════════════════════════════════════════════════════
   COMPOSANT RACINE — SgaoValidateur
   Action client Odoo 19 : tag "sgao_validateur_view"
══════════════════════════════════════════════════════ */
export class SgaoValidateur extends Component {
  static template   = "sgao_frontend.SgaoValidateur";
  static components = { VbEcranDashboard, VbEcranListe, VbEcranValidation };

  setup() {
    this.orm = useService("orm");
    this.state = useState({
      userName: session.name || "Validateur Budgétaire",
      screen:       "dashboard",   // dashboard | liste | validation
      validOppId:   null,
      nbEnAttente:  0,
    });
    onWillStart(() => this._loadBadges());
  }

  async _loadBadges() {
    try {
      const n = await this.orm.searchCount("sgao.opportunite", [
        ["statut", "=", "a_valider_budget"],
      ]);
      this.state.nbEnAttente = n;
    } catch(e) { console.error("Erreur silencieuse:", e); }
  }

  navigate(screen, opts = {}) {
    this.state.screen    = screen;
    this.state.validOppId = opts.validOppId || null;
    this._loadBadges();
  }

  openValidation(oppId) {
    this.navigate("validation", { validOppId: oppId });
  }
}

registry.category("actions").add("sgao_validateur_view", SgaoValidateur);