/** @odoo-module **/
import { Component, useState, onWillStart } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { registry } from "@web/core/registry";
import { session } from "@web/session";
// [FIX] Import des utilitaires partagés — supprime la duplication locale
import { fmt, urgCls, urgPillCls, budgetPillCls, statutLabel, statutCls,
         SOURCE_LABELS, DOMAINE_LABELS, fmtDate, enrichOpp } from "./sgao_utils";

/* ══════════════════════════════════════════════════════
   DAF — Veilleur
══════════════════════════════════════════════════════ */
export class SgaoDAF extends Component {
  static template = "sgao_frontend.DashboardDAF";
  setup() {
    this.orm = useService("orm");
    this.action = useService("action");
    this.notification = useService("notification");
    this.state = useState({
      userName: session.name || "-",
      kpi: { total:0, veille:0 },
      veilles: [], derniers: [],
      plateformes: [
        { name:"Maroc Business",  sync:"Synchro : auj. 09h14", actif:true  },
        { name:"ONEE Portail",    sync:"Synchro : hier 18h30", actif:true  },
        { name:"Marchés Publics", sync:"MAJ disponible",       actif:false },
        { name:"Banque Mondiale", sync:"Synchro : auj. 07h00", actif:true  },
      ],
    });
    onWillStart(() => this._load());
  }
  async _load() {
    try {
      const [total, veille] = await Promise.all([
        this.orm.searchCount("sgao.opportunite", []),
        this.orm.searchCount("sgao.veille", [["statut","=","nouveau"]]),
      ]);
      Object.assign(this.state.kpi, { total, veille });
      const veilles = await this.orm.searchRead("sgao.veille",
        [["statut","!=","ignore"]],
        ["id","name","source","score_pertinence","budget_estime_float","date_remise","is_bailleur","statut"],
        { limit:8, order:"score_pertinence desc" });
      this.state.veilles = veilles.map(v => ({
        ...v,
        source_label: SOURCE_LABELS[v.source] || v.source,
        score: v.score_pertinence || 0,
        budget_fmt: fmt(v.budget_estime_float),
        jours: v.date_remise ? Math.ceil((new Date(v.date_remise)-new Date())/86400000) : "—",
      }));
      const derniers = await this.orm.searchRead("sgao.opportunite", [],
        ["id","reference","statut"], { limit:3, order:"date_create desc" });
      this.state.derniers = derniers.map(o => ({
        ...o,
        statut_label: { initialise:"Transmis DG", selectionne_etude:"Validé DG", affecte_ro:"Attente DG" }[o.statut] || o.statut,
        statut_class: o.statut==="validee" ? "sgao-pill-green" : o.statut==="initialise" ? "sgao-pill-blue" : "sgao-pill-orange",
      }));
    } catch(e) { console.warn(e); }
  }
  async importVeille(id) {
    try {
      const res = await fetch(`/sgao/veille/${id}/import`, { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({jsonrpc:"2.0",method:"call",id:1,params:{}}) });
      const data = await res.json();
      if (data?.result?.status==="ok") { this.notification.add("Importé ✓", {type:"success"}); await this._load(); }
    } catch(e) { this.notification.add("Erreur import", {type:"danger"}); }
  }
  async syncVeille() {
    try {
      await fetch("/sgao/veille/sync", { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({jsonrpc:"2.0",method:"call",id:1,params:{}}) });
      this.notification.add("Synchronisation lancée ✓", {type:"success"});
      await this._load();
    } catch(e) { this.notification.add("Erreur synchronisation", {type:"danger"}); }
  }
  onFilterChange() {}
  openForm()    { this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"form",views:[[false,"form"]]}); }
  openAllOpp()  { this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"list,form",views:[[false,"list"],[false,"form"]]}); }
  openChatbot() { this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"list,form",views:[[false,"list"],[false,"form"]]}); }
}
registry.category("actions").add("sgao_daf_view", SgaoDAF, { force: true });


/* ══════════════════════════════════════════════════════
   DTS — Validateur Budget
══════════════════════════════════════════════════════ */
export class SgaoDTS extends Component {
  static template = "sgao_frontend.DashboardDTS";
  setup() {
    this.orm = useService("orm");
    this.action = useService("action");
    this.notification = useService("notification");
    this.state = useState({
      userName: session.name || "-",
      kpi: { a_evaluer:0, go_emis:0, nogo_emis:0, valeur_m:0 },
      oppBudget: [], oppEnEvaluation: null,
    });
    onWillStart(() => this._load());
  }
  async _load() {
    try {
      const opps = await this.orm.searchRead("sgao.opportunite",
        [["besoin_validation_budget","=",true]],
        ["id","reference","code_affaire","objet","client","domaine","budget_estime","statut","jours_restants"],
        { limit:20 });
      let a_evaluer=0, valeur=0;
      this.state.oppBudget = opps.map(o => {
        if (o.statut==="a_valider_budget") { a_evaluer++; valeur+=o.budget_estime; }
        const j = o.jours_restants||0;
        return { ...o, budget_fmt:fmt(o.budget_estime), budget_class:o.budget_estime>=5000000?"sgao-pill-red":"sgao-pill-orange", urgence_class:urgCls(j), jours:j, avis_emis:o.statut!=="a_valider_budget" };
      });
      Object.assign(this.state.kpi, { a_evaluer, go_emis:0, nogo_emis:0, valeur_m:Math.round(valeur/1000000) });
    } catch(e) { console.warn(e); }
  }
  evaluer(opp)      { this.state.oppEnEvaluation = opp; }
  async emettrGO()  { await this._emettre("go"); }
  async emettrNOGO(){ await this._emettre("nogo"); }
  async _emettre(avis) {
    const opp = this.state.oppEnEvaluation;
    if (!opp) return;
    try {
      await this.orm.call("sgao.opportunite", avis==="go"?"action_valider_budget":"action_rejeter_budget", [[opp.id]]);
      this.notification.add(`Avis ${avis.toUpperCase()} émis ✓`, {type:avis==="go"?"success":"warning"});
      this.state.oppEnEvaluation = null;
      await this._load();
    } catch(e) { this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"form",res_id:opp.id,views:[[false,"form"]]}); }
  }
  openChatbot() { this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"list,form",views:[[false,"list"],[false,"form"]]}); }
}
registry.category("actions").add("sgao_dts_view", SgaoDTS, { force: true });


/* ══════════════════════════════════════════════════════
   DP — Responsable de Pôle
══════════════════════════════════════════════════════ */
export class SgaoDP extends Component {
  static template = "sgao_frontend.DashboardDP";
  setup() {
    this.orm = useService("orm");
    this.action = useService("action");
    this.notification = useService("notification");
    this.state = useState({
      userName: session.name || "-",
      kpi: { total:0, a_affecter:0, fiches:0, divisions:4 },
      oppAAffecter: [], oppDecisions: [], fiches: [], ficheExemple: null,
    });
    onWillStart(() => this._load());
  }
  async _load() {
    try {
      const [oppsAff, oppsDec, fiches] = await Promise.all([
        this.orm.searchRead("sgao.opportunite",[["statut","=","affecte_ro"]],["id","reference","code_affaire","objet","client","budget_estime","jours_restants"],{limit:10}),
        this.orm.searchRead("sgao.opportunite",[["statut","in",["a_valider","validee","rejete"]]],["id","reference","code_affaire","objet","statut"],{limit:5}),
        this.orm.searchRead("sgao.fiche.analyse.dao",[["statut_circuit","=","en_attente_ro"]],["id","opportunite_id","date_creation"],{limit:5}),
      ]);
      this.state.oppAAffecter = oppsAff.map(o => ({...o, budget_fmt:fmt(o.budget_estime), urgence_class:urgCls(o.jours_restants||0), jours:o.jours_restants||0}));
      this.state.oppDecisions = oppsDec.map(o => ({...o, decision_label:o.statut==="a_valider"?"GO":o.statut==="rejete"?"NOT GO":"—", dec_class:o.statut==="a_valider"?"sgao-pill-green":"sgao-pill-red"}));
      this.state.fiches = fiches.map(f => ({...f, opp_ref:f.opportunite_id?f.opportunite_id[1].split(" ")[0]:"—", opp_objet:f.opportunite_id?f.opportunite_id[1]:"—", evaluateur:"Évaluateur", date_creation:f.date_creation?f.date_creation.split(" ")[0]:"—"}));
      if (fiches.length>0) this.state.ficheExemple = this.state.fiches[0];
      Object.assign(this.state.kpi, {total:oppsAff.length+oppsDec.length, a_affecter:oppsAff.length, fiches:fiches.length});
    } catch(e) { console.warn(e); }
  }
  affecterDivision(id){ this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"form",res_id:id,views:[[false,"form"]]}); }
  openFiche(id)  { this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.fiche.analyse.dao",view_mode:"form",res_id:id,views:[[false,"form"]]}); }
  async signerFiche(id) {
    try { // [FIX] action_signer_cd sur sgao.opportunite (pas action_signer_ro sur la fiche)
      await this.orm.call("sgao.opportunite","action_signer_cd",[[id]]); this.notification.add("Fiche signée ✓",{type:"success"}); await this._load(); }
    catch(e) { this.openFiche(id); }
  }
  openMesOpp()  { this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"list,form",domain:[["statut","in",["affecte_ro","a_valider","validee"]]],views:[[false,"list"],[false,"form"]]}); }
  openAAffecter(){ this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"list,form",domain:[["statut","=","affecte_ro"]],views:[[false,"list"],[false,"form"]]}); }
  openFiches()  { this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.fiche.analyse.dao",view_mode:"list,form",views:[[false,"list"],[false,"form"]]}); }
  openChatbot() { this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"list,form",views:[[false,"list"],[false,"form"]]}); }
}
registry.category("actions").add("sgao_dp_view", SgaoDP, { force: true });


/* ══════════════════════════════════════════════════════
   CD — Chef de Division
══════════════════════════════════════════════════════ */
export class SgaoCD extends Component {
  static template = "sgao_frontend.DashboardCD";
  setup() {
    this.orm = useService("orm");
    this.action = useService("action");
    this.notification = useService("notification");
    this.state = useState({
      userName: session.name || "-",
      kpi: { total:0, en_analyse:0, fiches:0, ingenieurs:0 },
      opps: [], fiches: [], ingenieurs: [], ficheExemple: null,
    });
    onWillStart(() => this._load());
  }
  async _load() {
    try {
      const evalGroupData = await this.orm.searchRead("ir.model.data", [["module", "=", "sgao_base"], ["name", "=", "group_evaluateur_opp"]], ["res_id"]);
      const evalGroupId = evalGroupData.length ? evalGroupData[0].res_id : false;
      const evalDomain = [["active", "=", true], ["login", "!=", "admin"]];
      if (evalGroupId) {
        evalDomain.push(["group_ids", "in", [evalGroupId]]);
      }
      const [opps, fiches, ings] = await Promise.all([
        this.orm.searchRead("sgao.opportunite",[["statut","in",["affecte_cd","affecte_evaluateur","a_valider"]]],["id","reference","code_affaire","objet","client","budget_estime","jours_restants","statut","evaluateur_id"],{limit:10}),
        this.orm.searchRead("sgao.fiche.analyse.dao",[["statut_circuit","=","en_attente_ro"]],["id","opportunite_id","date_creation"],{limit:5}),
        this.orm.searchRead("res.users", evalDomain, ["id","name"], {limit:8}),
      ]);
      this.state.opps = opps.map(o => ({
        ...o, budget_fmt:fmt(o.budget_estime), urgence_class:urgCls(o.jours_restants||0), jours:o.jours_restants||0,
        evaluateur_id:o.evaluateur_id?o.evaluateur_id[0]:false,
        evaluateur_nom:o.evaluateur_id?o.evaluateur_id[1]:"",
        statut_label:o.statut==="affecte_evaluateur"?"En cours":o.statut==="a_valider"?"À valider":"—",
        statut_class:o.statut==="a_valider"?"sgao-pill-green":"sgao-pill-blue",
      }));
      this.state.fiches = fiches.map(f => ({...f, opp_ref:f.opportunite_id?f.opportunite_id[1].split(" ")[0]:"—", opp_objet:f.opportunite_id?f.opportunite_id[1]:"—", evaluateur:"Évaluateur", date_creation:f.date_creation?f.date_creation.split(" ")[0]:"—"}));
      this.state.ingenieurs = ings.map((g,i) => ({...g, nb_opp:[3,2,1,2,1,0,0,0][i]||0, charge_pct:[60,40,20,40,20,0,0,0][i]||0}));
      if (fiches.length>0) this.state.ficheExemple = this.state.fiches[0];
      Object.assign(this.state.kpi, {total:opps.length, en_analyse:opps.filter(o=>o.statut==="affecte_evaluateur").length, fiches:fiches.length, ingenieurs:ings.length});
    } catch(e) { console.warn(e); }
  }
  affecterIngenieur(id){ this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"form",res_id:id,views:[[false,"form"]]}); }
  openFiche(id){ this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.fiche.analyse.dao",view_mode:"form",res_id:id,views:[[false,"form"]]}); }
  async signerFiche(id){
    try { await this.orm.call("sgao.fiche.analyse.dao","action_signer_ro",[[id]]); this.notification.add("Fiche signée ✓",{type:"success"}); await this._load(); }
    catch(e){ this.openFiche(id); }
  }
  openMesOpp(){ this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"list,form",views:[[false,"list"],[false,"form"]]}); }
  openFiches(){ this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.fiche.analyse.dao",view_mode:"list,form",views:[[false,"list"],[false,"form"]]}); }
  openChatbot(){ this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"list,form",views:[[false,"list"],[false,"form"]]}); }
}
registry.category("actions").add("sgao_cd_view", SgaoCD, { force: true });


/* ══════════════════════════════════════════════════════
   ING — Ingénieur Évaluateur
══════════════════════════════════════════════════════ */
export class SgaoING extends Component {
  static template = "sgao_frontend.DashboardING";
  setup() {
    this.orm = useService("orm");
    this.action = useService("action");
    this.notification = useService("notification");
    this.state = useState({
      userName: session.name || "Ingenieur",
      kpi: { total:0, analyses:24, go:18, nogo:6, pct_go:75, pct_nogo:25, fiches_dl:22 },
      opps: [], oppSelectionnee: null, decision: null,
    });
    onWillStart(() => this._load());
  }
  async _load() {
    try {
      const opps = await this.orm.searchRead("sgao.opportunite",
        [["evaluateur_id","=",session.uid],["statut","in",["affecte_evaluateur","a_valider"]]],
        ["id","reference","code_affaire","objet","client","budget_estime","jours_restants","statut"],
        { limit:10 });
      this.state.opps = opps.map(o => ({...o, budget_fmt:fmt(o.budget_estime), urgence_class:urgCls(o.jours_restants||0), jours:o.jours_restants||0}));
      if (opps.length>0 && !this.state.oppSelectionnee) this.state.oppSelectionnee = this.state.opps[0];
      this.state.kpi.total = opps.length;
    } catch(e) { console.warn(e); }
  }
  selectOpp(opp)  { this.state.oppSelectionnee = opp; this.state.decision = null; }
  async enregistrerFiche() {
    if (!this.state.oppSelectionnee) return;
    try { await this.orm.call("sgao.opportunite","action_creer_fiche",[[this.state.oppSelectionnee.id]]); this.notification.add("Fiche DAO enregistrée ✓",{type:"success"}); }
    catch(e) { this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"form",res_id:this.state.oppSelectionnee.id,views:[[false,"form"]]}); }
  }
  telechargerFiche(){ this.notification.add("Fiche PDF générée ✓",{type:"info"}); }
  openChatbot()    { this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.opportunite",view_mode:"list,form",views:[[false,"list"],[false,"form"]]}); }
}
registry.category("actions").add("sgao_ing_view", SgaoING, { force: true });


/* ══════════════════════════════════════════════════════
   CA — Cadre Administratif
══════════════════════════════════════════════════════ */
export class SgaoCA extends Component {
  static template = "sgao_frontend.DashboardCA";
  setup() {
    this.orm = useService("orm");
    this.action = useService("action");
    this.state = useState({
      userName: session.name || "-",
      kpi: { fiches:0, archivees:0, codes:0 },
      fichesArchivage: [],
    });
    onWillStart(() => this._load());
  }
  async _load() {
    try {
      const fiches = await this.orm.searchRead("sgao.fiche.analyse.dao", [],
        ["id","opportunite_id","statut_circuit","date_creation"],
        { limit:10, order:"date_creation desc" });
      this.state.fichesArchivage = fiches.map(f => ({
        ...f,
        opp_ref: f.opportunite_id ? f.opportunite_id[1].split(" ")[0] : "—",
        code_affaire: f.statut_circuit==="valide" ? "AO/2026/"+String(f.id).padStart(4,"0") : null,
        signataires: f.statut_circuit==="valide" ? "Ing. + CD + DP + DG" : "En cours",
        date_reception: f.date_creation ? f.date_creation.split(" ")[0] : null,
        statut_label: {valide:"Archivée", en_attente_dg:"Attente DG", en_attente_ro:"Attente DP", rejete:"Rejetée"}[f.statut_circuit] || "Circuit en cours",
        statut_class: {valide:"sgao-pill-green", en_attente_dg:"sgao-pill-orange", rejete:"sgao-pill-red"}[f.statut_circuit] || "sgao-pill-gray",
      }));
      const archivees = fiches.filter(f=>f.statut_circuit==="valide").length;
      Object.assign(this.state.kpi, {fiches:fiches.length, archivees, codes:archivees});
    } catch(e) { console.warn(e); }
  }
  openFiches(){ this.action.doAction({type:"ir.actions.act_window",res_model:"sgao.fiche.analyse.dao",view_mode:"list,form",views:[[false,"list"],[false,"form"]]}); }
}
registry.category("actions").add("sgao_ca_view", SgaoCA, { force: true });