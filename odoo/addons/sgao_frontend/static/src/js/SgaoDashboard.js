/** @odoo-module **/
import { Component, useState, onWillStart } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { registry } from "@web/core/registry";
import { session } from "@web/session";

export class SgaoDashboard extends Component {
  static template = "sgao_frontend.DashboardDG";

  setup() {
    this.orm          = useService("orm");
    this.action       = useService("action");
    this.notification = useService("notification");

    this.state = useState({
      userName: session.name || "Directeur Général",
      todayLabel: "",
      lastLogin: "—",
      kpi: { total:0, en_cours:0, a_valider:0, validees:0, veille:0, budget:0, fiches_a_signer:0 },
      oppAValider: [], oppBudget: [], fiches: [], pipeline: [],
    });

    onWillStart(async () => {
      const now = new Date();
      const j = ["Dimanche","Lundi","Mardi","Mercredi","Jeudi","Vendredi","Samedi"];
      const m = ["Jan.","Fév.","Mar.","Avr.","Mai","Juin","Juil.","Août","Sep.","Oct.","Nov.","Déc."];
      this.state.todayLabel = `${j[now.getDay()]} ${now.getDate()} ${m[now.getMonth()]} ${now.getFullYear()}`;
      this.state.lastLogin  = `${String(now.getHours()).padStart(2,"0")}h${String(now.getMinutes()).padStart(2,"0")}`;
      await Promise.all([
        this._loadKpi(),
        this._loadOppAValider(),
        this._loadOppBudget(),
        this._loadFiches(),
      ]);
      this._buildPipeline();
    });
  }

  async _loadKpi() {
    try {
      const opps = await this.orm.searchRead(
        "sgao.opportunite", [], ["statut", "besoin_validation_budget"], { limit: 500 }
      );
      let total=0, en_cours=0, a_valider=0, validees=0, budget=0;
      for (const o of opps) {
        total++;
        if (["affecte_ro","affecte_cd","affecte_evaluateur","a_valider","a_valider_budget"].includes(o.statut)) en_cours++;
        if (o.statut === "initialise") a_valider++;
        if (o.statut === "validee") validees++;
        if (o.statut === "a_valider_budget") budget++;
      }
      const veille = await this.orm.searchCount("sgao.veille", [["statut","=","nouveau"]]);
      const fiches = await this.orm.searchCount("sgao.fiche.analyse.dao", [["statut_circuit","=","en_attente_dg"]]);
      Object.assign(this.state.kpi, { total, en_cours, a_valider, validees, veille, budget, fiches_a_signer: fiches });
    } catch(e) { console.warn("KPI:", e); }
  }

  async _loadOppAValider() {
    try {
      const opps = await this.orm.searchRead(
        "sgao.opportunite",
        [["statut","=","initialise"]],
        ["id","reference","objet","client","budget_estime","pole_id"],
        { limit: 10, order: "date_create desc" }
      );
      this.state.oppAValider = opps.map(o => ({
        ...o,
        pole_id:      o.pole_id ? o.pole_id[0] : false,
        pole_nom:     o.pole_id ? o.pole_id[1] : "",
        budget_fmt:   this._fmt(o.budget_estime),
        budget_class: o.budget_estime >= 5000000 ? "sgao-pill-red" : o.budget_estime >= 1000000 ? "sgao-pill-orange" : "sgao-pill-blue",
        budget_pct:   Math.min(90, Math.round(o.budget_estime / 100000)),
      }));
    } catch(e) { console.warn(e); }
  }

  async _loadOppBudget() {
    try {
      const opps = await this.orm.searchRead(
        "sgao.opportunite",
        [["statut","=","a_valider_budget"]],
        ["id","reference","objet","budget_estime"],
        { limit: 5 }
      );
      this.state.oppBudget = opps.map(o => ({
        ...o,
        budget_fmt: this._fmt(o.budget_estime),
        budget_pct: Math.min(95, Math.round(o.budget_estime / 200000)),
      }));
    } catch(e) {}
  }

  async _loadFiches() {
    try {
      const fiches = await this.orm.searchRead(
        "sgao.fiche.analyse.dao",
        [["statut_circuit","=","en_attente_dg"]],
        ["id","opportunite_id","date_creation"],
        { limit: 5 }
      );
      this.state.fiches = fiches.map(f => ({
        ...f,
        opp_ref:      f.opportunite_id ? f.opportunite_id[1].split(" ")[0] : "—",
        opp_objet:    f.opportunite_id ? f.opportunite_id[1] : "—",
        date_creation: f.date_creation ? f.date_creation.split(" ")[0] : "—",
      }));
    } catch(e) {}
  }

  _buildPipeline() {
    const k = this.state.kpi;
    const t = k.total || 1;
    this.state.pipeline = [
      { label:"Initialisé",  count:k.a_valider,  pct:Math.round(k.a_valider/t*100),  color:"#1A5472" },
      { label:"En évaluation",   count:k.en_cours,   pct:Math.round(k.en_cours/t*100),   color:"#C4620C" },
      { label:"Validées GO",     count:k.validees,   pct:Math.round(k.validees/t*100),   color:"#16a34a" },
      { label:"Rejetées",        count:Math.max(0, k.total-k.a_valider-k.en_cours-k.validees), pct:0, color:"#C62828" },
    ];
    this.state.pipeline[3].pct = Math.round(this.state.pipeline[3].count/t*100);
  }

  _fmt(v) {
    if (!v) return "—";
    if (v >= 1000000) return (v/1000000).toFixed(1)+"M";
    if (v >= 1000)    return (v/1000).toFixed(0)+"K";
    return String(v);
  }

  async actionGO(id) {
    try {
      await this.orm.call("sgao.opportunite", "action_valider_etude", [[id]]);
      this.notification.add("Opportunité validée pour étude ✓", { type: "success" });
      await this._loadKpi();
      await this._loadOppAValider();
      this._buildPipeline();
    } catch(e) { this.openOpp(id); }
  }

  async actionNOGO(id) {
    try {
      await this.orm.call("sgao.opportunite", "action_rejeter_preselection", [[id]]);
      this.notification.add("Opportunité rejetée", { type: "warning" });
      await this._loadKpi();
      await this._loadOppAValider();
      this._buildPipeline();
    } catch(e) { this.openOpp(id); }
  }

  async signerFiche(id) {
    try {
      await this.orm.call("sgao.fiche.analyse.dao", "action_signer_dg", [[id]]);
      this.notification.add("Fiche signée ✓", { type: "success" });
      await this._loadFiches();
      await this._loadKpi();
    } catch(e) { this.openFiche(id); }
  }

  async validerBudget(id) { this.openOpp(id); }

  openOpp(id)     { this.action.doAction({ type:"ir.actions.act_window", res_model:"sgao.opportunite", view_mode:"form", res_id:id, views:[[false,"form"]] }); }
  openFiche(id)   { this.action.doAction({ type:"ir.actions.act_window", res_model:"sgao.fiche.analyse.dao", view_mode:"form", res_id:id, views:[[false,"form"]] }); }
  openAllOpp()    { this.action.doAction({ type:"ir.actions.act_window", res_model:"sgao.opportunite", view_mode:"list,form", views:[[false,"list"],[false,"form"]] }); }
  openEnCours()   { this.action.doAction({ type:"ir.actions.act_window", res_model:"sgao.opportunite", view_mode:"list,form", domain:[["statut","in",["affecte_ro","affecte_cd","affecte_evaluateur","a_valider","a_valider_budget"]]], views:[[false,"list"],[false,"form"]] }); }
  openValidation(){ this.action.doAction({ type:"ir.actions.act_window", res_model:"sgao.opportunite", view_mode:"list,form", domain:[["statut","=","initialise"]], views:[[false,"list"],[false,"form"]] }); }
  openBudget()    { this.action.doAction({ type:"ir.actions.act_window", res_model:"sgao.opportunite", view_mode:"list,form", domain:[["statut","=","a_valider_budget"]], views:[[false,"list"],[false,"form"]] }); }
  openVeille()    { this.action.doAction({ type:"ir.actions.act_window", res_model:"sgao.veille", view_mode:"list,form", views:[[false,"list"],[false,"form"]] }); }
  openFiches()    { this.action.doAction({ type:"ir.actions.act_window", res_model:"sgao.fiche.analyse.dao", view_mode:"list,form", views:[[false,"list"],[false,"form"]] }); }
  openForm()      { this.action.doAction({ type:"ir.actions.act_window", res_model:"sgao.opportunite", view_mode:"form", views:[[false,"form"]] }); }
}

registry.category("actions").add("sgao_dashboard", SgaoDashboard);