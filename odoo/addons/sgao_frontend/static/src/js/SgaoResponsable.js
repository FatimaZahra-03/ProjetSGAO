/** @odoo-module **/
import { fmt, urgCls, budgetPillCls, statutLabel, statutCls, fmtDevise, fmtDeviseCourt, fmtDate} from "./sgao_utils";

/**
 * SGAO — SgaoResponsable (Responsable Opportunité / Directeur de Pôle)
 * Chaque pôle affecte à une seule division.
 */

import { Component, useState, onWillStart } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { registry } from "@web/core/registry";
import { session } from "@web/session";
import { EvEcranChatbot } from "./SgaoEvaluateur";

function domainPole(uid, poleId, extraClauses = []) {
  const activeFilter = [["active","=",true]];
  if (poleId) {
    return [
      ...activeFilter,
      ["participation_ids.pole_id", "=", poleId],
      ...extraClauses,
    ];
  }
  return [
    ...activeFilter,
    "|", "|",
    ["responsable_offre_id",         "=", uid],
    ["pole_id.responsable_id",       "=", uid],
    ["participation_ids.responsable_offre_id", "=", uid],
    ...extraClauses,
  ];
}

/* ══════════════════════════════════════════════════════
   ÉCRAN 1 — Tableau de bord
══════════════════════════════════════════════════════ */
export class RoEcranDashboard extends Component {
  static template = "sgao_frontend.RoEcranDashboard";

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.state = useState({
      kpi: { total: 0, aAffecter: 0, enCours: 0, aValider: 0, validees: 0 },
      oppUrgentes: [],
      pipeline: [],
      userName: session.name || "Responsable Offre",
      poleName: this.props.poleName || "Mon Pôle",
      loading: true,
    });
    onWillStart(() => this._load());
  }

  async _load() {
    this.state.loading = true;
    try {
      const STATUTS_ACTIFS = ["affecte_ro","affecte_cd","affecte_evaluateur",
                               "a_valider_budget","a_valider"];
      const domain = domainPole(session.uid, this.props.poleId);
      const opps = await this.orm.searchRead(
        "sgao.opportunite",
        [...domain, ["statut","in", STATUTS_ACTIFS]],
        ["id","reference","code_affaire","objet","client","date_remise","jours_restants",
         "statut","budget_estime","devise","pole_id","division_ids"],
        { limit: 100, order: "date_create desc" }
      );

      let total = 0, aAffecter = 0, enCours = 0, aValider = 0;
      for (const o of opps) {
        total++;
        if (o.statut === "affecte_ro")                                                aAffecter++;
        if (["affecte_cd","affecte_evaluateur","a_valider_budget"].includes(o.statut)) enCours++;
        if (o.statut === "a_valider")                                                 aValider++;
        if (!this.props.poleName && o.pole_id) this.state.poleName = o.pole_id[1];
      }
      Object.assign(this.state.kpi, { total, aAffecter, enCours, aValider });

      this.state.oppUrgentes = opps
        .filter(o => ["affecte_ro","a_valider"].includes(o.statut))
        .sort((a, b) => (a.jours_restants || 99) - (b.jours_restants || 99))
        .slice(0, 5)
        .map(o => ({
          ...o,
          jours:        o.jours_restants || 0,
          urgence_cls:  urgCls(o.jours_restants || 0),
          budget_fmt:   fmt(o.budget_estime),
          statut_label: statutLabel(o.statut),
          statut_cls:   statutCls(o.statut),
        }));

      const t = total || 1;
      this.state.pipeline = [
        { label: "À affecter",   count: aAffecter, bg: "#1A5472", pct: Math.round(aAffecter/t*100) },
        { label: "En cours",     count: enCours,   bg: "#C4620C", pct: Math.round(enCours/t*100)   },
        { label: "À valider RO", count: aValider,  bg: "#7C3AED", pct: Math.round(aValider/t*100)  },
      ];
    } catch(e) { console.error("RO Dashboard:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (RO Dashboard:)", { type: "warning", sticky: false }); } }
    finally { this.state.loading = false; }
  }

  goAffecter(opp) { if (this.props.onOpenAffectation) this.props.onOpenAffectation(opp.id); }
  goValider(opp)  { if (this.props.onNavigate) this.props.onNavigate('synthese'); }
  goListe()       { if (this.props.onNavigate)        this.props.onNavigate("liste"); }
}

/* ══════════════════════════════════════════════════════
   ÉCRAN 2 — Liste
══════════════════════════════════════════════════════ */
function guessDaoType(name) {
  const t = (name || '').toLowerCase();
  if (['rc','reglement','règlement','consultation'].some(p => t.includes(p))) return 'rc';
  if (['cps','prescriptions','special','cahier'].some(p => t.includes(p))) return 'cps';
  if (['acte','engagement'].some(p => t.includes(p))) return 'acte';
  if (['bpu','bordereau','prix'].some(p => t.includes(p))) return 'bpu';
  if (['cca','clauses administratives'].some(p => t.includes(p))) return 'cca';
  return 'autre';
}
function buildDaoByType(attachments) {
  const byType = { rc: null, cps: null, acte: null, bpu: null, cca: null };
  for (const att of (attachments || [])) {
    const type = guessDaoType(att.name);
    if (type in byType && !byType[type]) byType[type] = att;
  }
  const otherAttachments = (attachments || []).filter(att => att.id !== byType.rc?.id && att.id !== byType.cps?.id);
  return {
    dao_rc: byType.rc ? byType.rc.id : false, dao_rc_name: byType.rc ? byType.rc.name : false,
    dao_cps: byType.cps ? byType.cps.id : false, dao_cps_name: byType.cps ? byType.cps.name : false,
    dao_acte: byType.acte ? byType.acte.id : false, dao_acte_name: byType.acte ? byType.acte.name : false,
    dao_bpu: byType.bpu ? byType.bpu.id : false, dao_bpu_name: byType.bpu ? byType.bpu.name : false,
    dao_cca: byType.cca ? byType.cca.id : false, dao_cca_name: byType.cca ? byType.cca.name : false,
    has_rc: !!byType.rc, has_cps: !!byType.cps,
    dao_others: otherAttachments,
  };
}

export class RoEcranListe extends Component {
  static template = "sgao_frontend.RoEcranListe";

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.state = useState({
      opps: [], loading: true, filtreStatut: "", search: "",
    });
    onWillStart(() => this._load());
  }

  async _load() {
    this.state.loading = true;
    try {
      const defaultExtra = [["statut","in",["affecte_ro","affecte_cd","affecte_evaluateur","a_valider","a_valider_budget"]]];
      const extra = this.state.filtreStatut ? [["statut","=",this.state.filtreStatut]] : defaultExtra;
      const [opps, participations] = await Promise.all([
        this.orm.searchRead(
          "sgao.opportunite",
          domainPole(session.uid, this.props.poleId, extra),
          ["id","reference","code_affaire","objet","client","source","date_remise","jours_restants",
           "statut","budget_estime","devise","pole_id","division_ids",
           "coordinateur_id","evaluateur_id"],
          { limit: 100, order: "date_create desc" }
        ),
        this.props.poleId ? this.orm.searchRead(
          "sgao.participation.pole",
          [["pole_id","=",this.props.poleId]],
          ["id","opportunite_id","role","statut","coordinateur_id"],
          { limit: 200 }
        ) : Promise.resolve([]),
      ]);

      const partMap = {};
      for (const p of participations) {
        const oppId = Array.isArray(p.opportunite_id) ? p.opportunite_id[0] : p.opportunite_id;
        partMap[oppId] = p;
      }

      const oppIds = opps.map(o => o.id);
      const allPartsByOpp = oppIds.length ? await this.orm.searchRead(
        "sgao.participation.pole",
        [["opportunite_id","in", oppIds]],
        ["id","opportunite_id","coordinateur_id","role","pole_id"],
        { limit: 500 }
      ) : [];

      const coordMap = {};
      const polesMap = {};
      for (const p of allPartsByOpp) {
        const oppId = Array.isArray(p.opportunite_id) ? p.opportunite_id[0] : p.opportunite_id;
        if (!coordMap[oppId]) coordMap[oppId] = [];
        if (p.coordinateur_id) {
          const nom = Array.isArray(p.coordinateur_id) ? p.coordinateur_id[1] : null;
          if (nom && !coordMap[oppId].includes(nom)) coordMap[oppId].push(nom);
        }
        if (!polesMap[oppId]) polesMap[oppId] = { porteur: null, contributeurs: [] };
        const poleNom = Array.isArray(p.pole_id) ? p.pole_id[1] : null;
        if (poleNom) {
          if (p.role === "porteur") {
            polesMap[oppId].porteur = poleNom;
          } else if (p.role === "contributeur" && !polesMap[oppId].contributeurs.includes(poleNom)) {
            polesMap[oppId].contributeurs.push(poleNom);
          }
        }
      }

      this.state.opps = opps.map(o => {
        const part = partMap[o.id];
        const coords = coordMap[o.id] || [];
        const coordNom = coords.length ? coords.join(", ") : (o.coordinateur_id ? o.coordinateur_id[1] : "—");
        const poles = polesMap[o.id] || { porteur: null, contributeurs: [] };
        return {
          ...o,
          jours:                  o.jours_restants || 0,
          urgence_cls:            urgCls(o.jours_restants || 0),
          budget_fmt:             fmt(o.budget_estime),
          budget_cls:             budgetPillCls(o.budget_estime),
          statut_label:           statutLabel(o.statut),
          statut_cls:             statutCls(o.statut),
          mon_role:               part ? part.role : "porteur",
          est_porteur:            !part || part.role === "porteur",
          est_contributeur:       part && part.role === "contributeur",
          part_statut:            part ? part.statut : null,
          peut_affecter:          o.statut === "affecte_ro" && (!part || part.role === "porteur"),
          peut_valider:           false,
          peut_modifier_decision: [
            "a_valider","rejete","validee"
          ].includes(o.statut) && (!part || part.role === "porteur"),
          division_nom:     o.division_ids?.length ? o.division_ids[1] || "—" : "—",
          coord_nom:        coordNom,
          eval_nom:         o.evaluateur_id   ? o.evaluateur_id[1]   : "—",
          porteur_nom:      poles.porteur || (o.pole_id ? o.pole_id[1] : "—"),
          contributeurs:    poles.contributeurs,
          has_contributeur: poles.contributeurs.length > 0,
        };
      });
    } catch(e) { console.error("RO Liste:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (RO Liste:)", { type: "warning", sticky: false }); } }
    finally { this.state.loading = false; }
  }

  onFiltreChange(ev) { this.state.filtreStatut = ev.target.value; this._load(); }

  get oppsFiltrees() {
    if (!this.state.search) return this.state.opps;
    const q = this.state.search.toLowerCase();
    return this.state.opps.filter(o =>
      (o.reference   ||"").toLowerCase().includes(q) ||
      (o.code_affaire||"").toLowerCase().includes(q) ||
      (o.objet       ||"").toLowerCase().includes(q) ||
      (o.client      ||"").toLowerCase().includes(q)
    );
  }

  openAffectation(opp, ev) { ev.stopPropagation(); if (this.props.onOpenAffectation) this.props.onOpenAffectation(opp.id); }
  openSynthese(opp, ev)    { ev.stopPropagation(); if (this.props.onNavigate) this.props.onNavigate("synthese"); }

  async validerRO(opp, ev) {
    ev.stopPropagation();
    try {
      await this.orm.call("sgao.opportunite", "action_valider_ro", [[opp.id]]);
      this.notification.add(`${opp.reference} — Validé ✓`, { type: "success" });
      await this._load();
    } catch(e) {
      this.notification.add("Erreur : " + (e.data?.message || e.message), { type: "danger" });
    }
  }
}

/* ══════════════════════════════════════════════════════
   ÉCRAN — Détail d'une opportunité
══════════════════════════════════════════════════════ */
export class RoEcranDetail extends Component {
  static template = "sgao_frontend.RoEcranDetail";

  setup() {
    this.orm = useService("orm");
    this.notification = useService("notification");
    this.state = useState({
      opp: null, loading: true, participations: [],
      monRole: null, estPorteur: false, estContrib: false, maParticipation: null,
    });
    onWillStart(() => this._load());
  }

  async _load() {
    this.state.loading = true;
    try {
      const [opp] = await this.orm.read(
        "sgao.opportunite",
        [this.props.oppId],
        ["id","reference","code_affaire","objet","client","source","type_ao","domaine","financement",
         "pole_id","partenaires","date_publication","date_remise","jours_restants",
         "budget_estime","devise","caution_provisoire","statut","commentaire","code_affaire",
         "responsable_offre_id","coordinateur_id","evaluateur_id",
         "num_ordre","is_international","pays","ville","visite_obligatoire",
         "date_visite","adresse_retrait","adresse_depot","cps_sur_portail","has_rc","has_cps","dao_ids","create_date"]
      );
      const j = opp.jours_restants || 0;
      this.state.opp = {
        ...opp,
        budget_fmt:    fmt(opp.budget_estime),
        caution_fmt:   opp.caution_provisoire ? fmtDevise(opp.caution_provisoire, opp.devise) : "Non exigée",
        date_rem_fmt:  fmtDate(opp.date_remise),
        date_pub_fmt:  fmtDate(opp.date_publication),
        date_creation_fmt: opp.create_date ? opp.create_date.split(" ")[0] : "—",
        jours:         j,
        urgence_cls:   urgCls(j),
        statut_label:  statutLabel(opp.statut),
        statut_cls:    statutCls(opp.statut),
        pole_nom:      opp.pole_id ? opp.pole_id[1] : "—",
        resp_nom:      opp.responsable_offre_id ? opp.responsable_offre_id[1] : "—",
        coord_nom:     opp.coordinateur_id ? opp.coordinateur_id[1] : "—",
        eval_nom:      opp.evaluateur_id ? opp.evaluateur_id[1] : "Non assigné",
      };

      try {
        const daoAtts = await this._loadDaoAttachments(this.props.oppId);
        Object.assign(this.state.opp, buildDaoByType(daoAtts));
      } catch(e) { console.error("Erreur silencieuse:", e); }

      try {
        const participations = await this.orm.searchRead(
          "sgao.participation.pole",
          [["opportunite_id","=",this.props.oppId]],
          ["id","pole_id","company_id","role","responsable_offre_id",
           "coordinateur_id","evaluateur_id","statut","decision_fiche","instructions"],
          { order: "role desc, id asc" }
        );
        this.state.participations = participations.map(p => ({
          ...p,
          pole_nom:    p.pole_id ? p.pole_id[1] : "—",
          filiale_nom: p.company_id ? p.company_id[1] : "—",
          ro_nom:      p.responsable_offre_id ? p.responsable_offre_id[1] : "—",
          coord_nom:   p.coordinateur_id ? p.coordinateur_id[1] : "—",
          eval_nom:    p.evaluateur_id ? p.evaluateur_id[1] : "—",
          is_porteur:  p.role === "porteur",
        }));

        const monRole = participations.find(
          p => p.pole_id && p.pole_id[0] === this.props.poleId
        );
        this.state.monRole       = monRole ? monRole.role : null;
        this.state.estPorteur    = monRole ? monRole.role === "porteur" : false;
        this.state.estContrib    = monRole ? monRole.role === "contributeur" : false;
        this.state.maParticipation = monRole || null;
      } catch(pe) {
        console.warn("RoEcranDetail participations load failed:", pe.data?.message || pe.message);
      }
    } catch(e) {
      console.error("RoEcranDetail._load error:", e, e.data);
      this.notification.add(
        "Erreur : " + (e.data?.message || e.message || "chargement impossible"),
        { type: "danger" }
      );
    }
    this.state.loading = false;
  }

  viewDocument(attachmentId, fileName) {
    if (!attachmentId) { this.notification.add("Document non disponible", {type:"warning"}); return; }
    window.open(`/web/content/${attachmentId}?download=false`, "_blank");
  }
  downloadDocument(attachmentId, fileName) {
    if (!attachmentId) { this.notification.add("Document non disponible", {type:"warning"}); return; }
    window.open(`/web/content/${attachmentId}?download=true`, "_blank");
  }
  async _loadDaoAttachments(oppId) {
    try {
      const daos = await this.orm.searchRead("sgao.dossier.dao",
        [["opportunite_id","=",oppId]],["id","attachment_ids","has_rc","has_cps","nb_docs"],{limit:1});
      if (!daos.length) return [];
      const dao = daos[0];
      if (!dao.attachment_ids || !dao.attachment_ids.length) return [];
      return await this.orm.searchRead("ir.attachment",
        [["id","in",dao.attachment_ids]],["id","name","mimetype","file_size"],{order:"name"});
    } catch(e) { return []; }
  }

  retour() { if (this.props.onNavigate) this.props.onNavigate("liste"); }
  ouvrirAffectation() { if (this.props.onOpenAffectation) this.props.onOpenAffectation(this.props.oppId); }
  ouvrirDecision()    { if (this.props.onNavigate) this.props.onNavigate('synthese', { syntheseOppId: this.props.oppId }); }
}

/* ══════════════════════════════════════════════════════
   ÉCRAN 3 — Affectation (une seule division par pôle)
══════════════════════════════════════════════════════ */
export class RoEcranAffectation extends Component {
  static template = "sgao_frontend.RoEcranAffectation";

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.state = useState({
      oppsOptions:    [], selectedOppId: this.props.initOppId ? Number(this.props.initOppId) : false,
      opp:            null,
      divisions:      [],
      selectedDivId:  false,
      allUsers:       [],
      coordinateurs:  [],
      evaluateurs:    [],
      mode:           "division",
      coordinateurId: false,
      evaluateurId:   false,
      instructions:   "",
      showModal:      false,
      confirmed:      false,
      loading:        true,
    });
    onWillStart(() => this._load());
  }

  async _load() {
    this.state.loading = true;
    try {
      const domain = domainPole(session.uid, this.props.poleId,
        [["statut", "=", "affecte_ro"]]);
      const [coordGroup, evalGroup] = await Promise.all([
        this.orm.searchRead("ir.model.data", [["module", "=", "sgao_base"], ["name", "=", "group_coordinateur_etude"]], ["res_id"]),
        this.orm.searchRead("ir.model.data", [["module", "=", "sgao_base"], ["name", "=", "group_evaluateur_opp"]], ["res_id"])
      ]);
      const coordGroupId = coordGroup.length ? coordGroup[0].res_id : false;
      const evalGroupId = evalGroup.length ? evalGroup[0].res_id : false;

      const coordDomain = [["active", "=", true], ["login", "!=", "admin"]];
      if (coordGroupId) coordDomain.push(["group_ids", "in", [coordGroupId]]);

      const evalDomain = [["active", "=", true], ["login", "!=", "admin"]];
      if (evalGroupId) evalDomain.push(["group_ids", "in", [evalGroupId]]);

      const [opps, coordinateurs, evaluateurs] = await Promise.all([
        this.orm.searchRead("sgao.opportunite", domain,
          ["id","reference","code_affaire","objet","pole_id","date_remise","jours_restants",
           "budget_estime","devise","statut"],
          { limit: 100, order: "date_create desc" }),
        this.orm.searchRead("res.users", coordDomain, ["id","name","email"], { limit: 100, order: "name" }),
        this.orm.searchRead("res.users", evalDomain, ["id","name","email"], { limit: 100, order: "name" }),
      ]);
      this.state.oppsOptions = opps.map(o => ({
        ...o,
        statut_label: statutLabel(o.statut),
        jours:        o.jours_restants || 0,
        urgence_cls:  urgCls(o.jours_restants || 0),
      }));
      this.state.coordinateurs = coordinateurs;
      this.state.evaluateurs = evaluateurs;
      this.state.allUsers = [...coordinateurs, ...evaluateurs];
      if (this.state.selectedOppId) await this._loadOppDetails();
    } catch(e) { console.error("RO Affectation:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (RO Affectation:)", { type: "warning", sticky: false }); } }
    finally { this.state.loading = false; }
  }

  async _loadOppDetails() {
    if (!this.state.selectedOppId) { this.state.opp = null; this.state.divisions = []; return; }
    try {
      const [opp] = await this.orm.read("sgao.opportunite", [this.state.selectedOppId],
        ["id","reference","code_affaire","objet","pole_id","date_remise","budget_estime","devise"]);

      this.state.opp = { ...opp, budget_fmt: fmt(opp.budget_estime),
        pole_nom: opp.pole_id ? opp.pole_id[1] : "—", date_rem: opp.date_remise || "—" };

      const monPoleId = this.props.poleId || (opp.pole_id ? opp.pole_id[0] : null);
      if (monPoleId) {
        const divs = await this.orm.searchRead("sgao.division",
          [["pole_id","=",monPoleId]],
          ["id","name","code","chef_division_id","nb_collaborateurs"], { order: "name" });
        this.state.divisions = divs.map(d => ({
          ...d, chef_nom: d.chef_division_id ? d.chef_division_id[1] : "—"
        }));
      } else { this.state.divisions = []; }
    } catch(e) { console.error("RO Details opp:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (RO Details opp:)", { type: "warning", sticky: false }); } }
  }

  async onOppChange(ev) {
    this.state.selectedOppId  = ev.target.value ? Number(ev.target.value) : false;
    this.state.selectedDivId  = false;
    this.state.coordinateurId = false;
    this.state.evaluateurId   = false;
    await this._loadOppDetails();
  }

  async selectOpportunity(oppId) {
    this.state.selectedOppId  = oppId ? Number(oppId) : false;
    this.state.selectedDivId  = false;
    this.state.coordinateurId = false;
    this.state.evaluateurId   = false;
    await this._loadOppDetails();
  }

  selectDiv(div) {
    this.state.selectedDivId = div.id;
    // Auto-remplir coordinateur avec le chef de la division
    if (div.chef_division_id) {
      this.state.coordinateurId = div.chef_division_id[0];
    } else {
      this.state.coordinateurId = false;
    }
  }

  isDivSelected(divId) { return this.state.selectedDivId === divId; }

  setModeDivision() {
    this.state.mode           = "division";
    this.state.selectedDivId  = false;
    this.state.coordinateurId = false;
  }
  setModeDirect() {
    this.state.mode           = "direct";
    this.state.selectedDivId  = false;
    this.state.coordinateurId = false;
  }

  ouvrirModal() {
    if (!this.state.selectedOppId) {
      this.notification.add("Sélectionnez une opportunité", { type: "warning" }); return;
    }
    if (this.state.mode === "division" && !this.state.selectedDivId) {
      this.notification.add("Sélectionnez une division", { type: "warning" }); return;
    }
    if (this.state.mode === "direct" && !this.state.evaluateurId) {
      this.notification.add("Désignez un évaluateur", { type: "warning" }); return;
    }
    this.state.showModal = true;
  }
  closeModal() { this.state.showModal = false; }

  get evaluateurNom()  { const u = this.state.allUsers.find(x => x.id === Number(this.state.evaluateurId));  return u ? u.name : "—"; }
  get coordinateurNom(){ const u = this.state.allUsers.find(x => x.id === Number(this.state.coordinateurId)); return u ? u.name : "—"; }
  get divisionNom()    {
    const d = this.state.divisions.find(d => d.id === this.state.selectedDivId);
    return d ? d.name : "—";
  }

  async finaliserAffectation() {
    this.state.showModal = false;
    try {
      if (this.state.mode === "division") {
        await this.orm.call(
          "sgao.opportunite",
          "action_affecter_division",
          [[this.state.selectedOppId]],
          {
            division_ids:    [this.state.selectedDivId],
            coordinateur_id: this.state.coordinateurId ? Number(this.state.coordinateurId) : null,
            instructions:    this.state.instructions || null,
            pole_id:         this.props.poleId || null,
          }
        );
        this.notification.add(`Affecté : ${this.divisionNom} ✓`, { type: "success" });
      } else {
        await this.orm.call(
          "sgao.opportunite",
          "action_affecter_direct_evaluateur",
          [[this.state.selectedOppId]],
          {
            evaluateur_id: Number(this.state.evaluateurId),
            instructions:  this.state.instructions || null,
            pole_id:       this.props.poleId || null,
          }
        );
        this.notification.add(`Affecté à ${this.evaluateurNom} ✓`, { type: "success" });
      }
      this.state.confirmed = true;
      setTimeout(() => { if (this.props.onNavigate) this.props.onNavigate("liste"); }, 1200);
    } catch(e) {
      this.notification.add("Erreur : " + (e.data?.message || e.message), { type: "danger" });
    }
  }
}


/* ══════════════════════════════════════════════════════
   ÉCRAN 5 — Fiches à signer
══════════════════════════════════════════════════════ */
export class RoEcranSignatures extends Component {
  static template = "sgao_frontend.RoEcranSignatures";

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.state = useState({
      loading:          true,
      fiches:           [],
      historique:       [],
      mode:             "liste",
      ficheActive:      null,
      participations:   [],
      loadingParts:     false,
      drawing:          false,
      hasSignature:     false,
      saving:           false,
      signed:           false,
      signataire:       "",
      qualite:          "Responsable Offre",
      lieu:             "Casablanca",
      dateSign:         new Date().toISOString().split("T")[0],
      showModalSuccess: false,
      successTimestamp: "",
    });
    this._ctx    = null;
    this._canvas = null;
    onWillStart(() => this._load());
  }

  async _load() {
    this.state.loading = true;
    try {
      const domBase = this.props.poleId
        ? [ ["statut_circuit","=","validee_budget"],
            "|",
            ["opportunite_id.pole_id","=",this.props.poleId],
            ["participation_id.pole_id","=",this.props.poleId] ]
        : [ ["statut_circuit","=","validee_budget"], "|",
            ["opportunite_id.responsable_offre_id","=",session.uid],
            ["opportunite_id.pole_id.responsable_id","=",session.uid] ];

      const domHisto = this.props.poleId
        ? [ ["statut_circuit","not in",["brouillon","en_attente_evaluateur","en_attente_ro","validee_budget","a_valider_budget"]],
            "|",
            ["opportunite_id.pole_id","=",this.props.poleId],
            ["participation_id.pole_id","=",this.props.poleId] ]
        : [ ["statut_circuit","not in",["brouillon","en_attente_evaluateur","en_attente_ro","validee_budget","a_valider_budget"]],
            "|",
            ["opportunite_id.responsable_offre_id","=",session.uid],
            ["opportunite_id.pole_id.responsable_id","=",session.uid] ];

      const fields = ["id","reference","opportunite_id","decision","justification",
                      "observations_rc_cps","statut_circuit","date_creation",
                      "evaluateur_signe_id","date_signature_evaluateur","opp_budget","opp_devise",
                      "opp_objet","opp_client","opp_code_affaire","opp_reference","opp_date_remise"];

      const [aSignerRes, histoRes] = await Promise.all([
        this.orm.searchRead("sgao.fiche.analyse.dao", domBase,  fields, { limit: 20 }),
        this.orm.searchRead("sgao.fiche.analyse.dao", domHisto, fields, { limit: 20, order: "date_creation desc" }),
      ]);

      const fmtFiche = (f) => {
        const jours = f.opp_date_remise
          ? Math.ceil((new Date(f.opp_date_remise) - new Date()) / 86400000) : null;
        return {
          ...f,
          opp_ref:        f.opp_reference || (f.opportunite_id ? String(f.opportunite_id[1] || "").split(" ")[0] : "") || "—",
          opp_titre:      f.opp_objet || "—",
          opp_client_fmt: f.opp_client || "—",
          opp_code:       f.opp_code_affaire || "—",
          jours_fmt:      jours !== null ? jours + "j" : "—",
          urgence_cls:    jours !== null ? urgCls(jours) : "",
          decision_lbl:   f.decision === "go" ? "GO" : f.decision === "nogo" ? "NO GO" : f.decision || "—",
          decision_cls:   f.decision === "go" ? "sgao-pill-green" : f.decision === "nogo" ? "sgao-pill-red" : "sgao-pill-gray",
          eval_nom:       f.evaluateur_signe_id ? f.evaluateur_signe_id[1] : "—",
          budget_fmt:     f.opp_budget ? fmtDevise(f.opp_budget, f.opp_devise) : "—",
          date_fmt:       f.date_signature_evaluateur
            ? new Date(f.date_signature_evaluateur).toLocaleDateString("fr-FR")
            : (f.date_creation ? new Date(f.date_creation).toLocaleDateString("fr-FR") : "—"),
          statut_lbl: { en_attente_dg: "En attente DG", valide: "Validée", rejete: "Rejetée" }[f.statut_circuit] || f.statut_circuit,
        };
      };

      this.state.fiches     = aSignerRes.map(fmtFiche);
      this.state.historique = histoRes.map(fmtFiche);
    } catch(e) { console.error("RoEcranSignatures._load:", e); if (this.notification) { this.notification.add("Erreur lors du chargement", { type: "warning", sticky: false }); } }
    this.state.loading = false;
  }

  async ouvrirSignature(fiche) {
    this.state.ficheActive   = fiche;
    this.state.mode          = "signer";
    this.state.hasSignature  = false;
    this.state.signed        = false;
    this.state.saving        = false;
    this.state.signataire    = session.name || "";
    this.state.qualite       = "Responsable Offre";
    this.state.lieu          = "Casablanca";
    this.state.dateSign      = new Date().toISOString().split("T")[0];
    this.state.participations = [];
    setTimeout(() => this._initCanvas(), 100);
    const oppId = Array.isArray(fiche.opportunite_id) ? fiche.opportunite_id[0] : fiche.opportunite_id;
    if (oppId) {
      this.state.loadingParts = true;
      try {
        const parts = await this.orm.searchRead(
          "sgao.participation.pole",
          [["opportunite_id", "=", oppId]],
          ["id", "pole_id", "coordinateur_id", "evaluateur_id", "decision_fiche", "role"]
        );
        this.state.participations = parts.map(p => ({
          id:        p.id,
          pole_nom:  Array.isArray(p.pole_id)         ? p.pole_id[1]         : (p.pole_id || "—"),
          coord_nom: Array.isArray(p.coordinateur_id) ? p.coordinateur_id[1] : (p.coordinateur_id || "—"),
          eval_nom:  Array.isArray(p.evaluateur_id)   ? p.evaluateur_id[1]   : (p.evaluateur_id   || "—"),
          decision:  p.decision_fiche || null,
          role:      p.role || "porteur",
        }));
      } catch(e) { console.warn("RO sig: participations load failed:", e.message); }
      this.state.loadingParts = false;
    }
  }

  retourListe() {
    this.state.mode       = "liste";
    this.state.ficheActive = null;
    this.state.signed     = false;
  }

  _initCanvas() {
    const canvas = document.getElementById("ro-sigCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.strokeStyle = "#7C3AED";
    ctx.lineWidth   = 2.5;
    ctx.lineCap     = "round";
    ctx.lineJoin    = "round";
    this._ctx    = ctx;
    this._canvas = canvas;
    this.state.hasSignature = false;
  }

  onCanvasMouseDown(ev) {
    this.state.drawing = true;
    const r = this._canvas.getBoundingClientRect();
    this._ctx.beginPath();
    this._ctx.moveTo(ev.clientX - r.left, ev.clientY - r.top);
  }
  onCanvasMouseMove(ev) {
    if (!this.state.drawing) return;
    const r = this._canvas.getBoundingClientRect();
    this._ctx.lineTo(ev.clientX - r.left, ev.clientY - r.top);
    this._ctx.stroke();
    this.state.hasSignature = true;
  }
  onCanvasMouseUp()    { this.state.drawing = false; }
  onCanvasMouseLeave() { this.state.drawing = false; }

  onCanvasTouchStart(ev) {
    ev.preventDefault();
    const t = ev.touches[0];
    const r = this._canvas.getBoundingClientRect();
    this.state.drawing = true;
    this._ctx.beginPath();
    this._ctx.moveTo(t.clientX - r.left, t.clientY - r.top);
  }
  onCanvasTouchMove(ev) {
    ev.preventDefault();
    if (!this.state.drawing) return;
    const t = ev.touches[0];
    const r = this._canvas.getBoundingClientRect();
    this._ctx.lineTo(t.clientX - r.left, t.clientY - r.top);
    this._ctx.stroke();
    this.state.hasSignature = true;
  }
  onCanvasTouchEnd() { this.state.drawing = false; }

  effacerSignature() {
    if (this._canvas && this._ctx) {
      this._ctx.clearRect(0, 0, this._canvas.width, this._canvas.height);
    }
    this.state.hasSignature = false;
  }

  async validerSignature() {
    if (!this.state.hasSignature) {
      this.notification.add("Veuillez apposer votre signature", { type: "warning" });
      return;
    }
    if (!this.state.signataire) {
      this.notification.add("Veuillez saisir le nom du signataire", { type: "warning" });
      return;
    }
    this.state.saving = true;
    const fiche = this.state.ficheActive;
    try {
      if (fiche) {
        await this.orm.call("sgao.fiche.analyse.dao", "action_signer_ro", [[fiche.id]]);
      }
      this.state.signed = true;
      this.state.successTimestamp = new Date().toLocaleString("fr-FR");
      this.notification.add("Fiche signée électroniquement ✓", { type: "success" });
      setTimeout(() => {
        this.retourListe();
        this._load();
      }, 2200);
    } catch(e) {
      const msg = (e.data && e.data.message) ? e.data.message : "Erreur lors de la signature.";
      this.notification.add(msg, { type: "danger" });
    }
    this.state.saving = false;
  }
}


/* ══════════════════════════════════════════════════════
   ÉCRAN 6 — Contributeurs
══════════════════════════════════════════════════════ */
export class RoEcranContributeurs extends Component {
  static template = "sgao_frontend.RoEcranContributeurs";

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.poleId   = this.props.poleId   || null;
    this.poleName = this.props.poleName || "Mon Pôle";
    this.state = useState({
      opp:               null,
      oppsOptions:       [],
      selectedOppId:     this.props.oppId || false,
      loading:           true,
      filialesAvecPoles: [],
      contributeurs:     [],
      selectedFilialeId: false,
      selectedPoleId:    false,
      selectedPoleNom:   "",
      selectedRoId:      false,
      selectedRoNom:     "",
      instructions:      "",
      polesFiltre:       [],
      responsablesOpts:  [],
      saving:            false,
    });
    onWillStart(() => this._load());
  }

  async selectOpp(oppId) {
    if (!oppId || oppId === this.state.selectedOppId) return;
    this.state.selectedOppId    = oppId;
    this.state.selectedPoleId   = false;
    this.state.selectedPoleNom  = "";
    this.state.contributeurs    = [];
    this.state.opp              = null;
    await this._load();
  }

  async _load() {
    this.state.loading = true;
    const oppId = this.state.selectedOppId;

    const loadOrganigramme = async () => {
      const respGroupData = await this.orm.searchRead("ir.model.data", [["module", "=", "sgao_base"], ["name", "=", "group_responsable_opp"]], ["res_id"]);
      const respGroupId = respGroupData.length ? respGroupData[0].res_id : false;
      const respDomain = [["active", "=", true], ["login", "!=", "admin"]];
      if (respGroupId) {
        respDomain.push(["group_ids", "in", [respGroupId]]);
      }
      const [poles, filiales, responsables, opps] = await Promise.all([
        this.orm.searchRead("sgao.pole", [["active","=",true]],
          ["id","name","code","responsable_id","company_id"], { order: "sequence,name" }),
        this.orm.searchRead("res.company", [["is_filiale_cid","=",true]],
          ["id","name"], { order: "name" }),
        this.orm.searchRead("res.users", respDomain,
          ["id","name"], { limit: 100, order: "name" }),
        this.orm.searchRead("sgao.opportunite",
          this.poleId
            ? [["active","=",true],
               ["pole_id","=",this.poleId],
               ["statut","in",["affecte_ro","affecte_cd","affecte_evaluateur","a_valider","a_valider_budget"]]]
            : [["active","=",true],
               ["statut","in",["affecte_ro","affecte_cd","affecte_evaluateur","a_valider","a_valider_budget"]],
               "|",
               ["responsable_offre_id","=",session.uid],
               ["pole_id.responsable_id","=",session.uid]],
          ["id","reference","code_affaire","objet","statut","jours_restants","budget_estime","devise"],
          { limit: 100, order: "date_create desc" }
        ),
      ]);
      this.state.responsablesOpts = responsables;
      this.state.oppsOptions = opps.map(o => ({
        ...o,
        statut_label: statutLabel(o.statut),
        budget_fmt:   fmt(o.budget_estime),
        jours:        o.jours_restants || 0,
        urgence_cls:  urgCls(o.jours_restants || 0),
      }));
      return { poles, filiales };
    };

    try {
      const { poles, filiales } = await loadOrganigramme();

      if (!oppId) {
        const polesFormates = poles.map(p => ({
          ...p,
          filiale_id:  p.company_id ? p.company_id[0] : false,
          filiale_nom: p.company_id ? p.company_id[1] : "—",
          resp_id:     p.responsable_id ? p.responsable_id[0] : false,
        }));
        this.state.filialesAvecPoles = filiales.map(f => ({
          ...f, poles: polesFormates.filter(p => p.filiale_id === f.id),
        })).filter(f => f.poles.length > 0);
        this.state.polesFiltre = polesFormates;
        return;
      }

      const [[opp], contributeurs] = await Promise.all([
        this.orm.read("sgao.opportunite", [oppId],
          ["id","reference","code_affaire","objet","client","date_remise","statut","pole_id","filiale_ids"]),
        this.orm.searchRead("sgao.participation.pole",
          [["opportunite_id","=",oppId],["role","=","contributeur"]],
          ["id","pole_id","company_id","responsable_offre_id","statut","instructions"]),
      ]);

      this.state.opp = opp;
      this.state.contributeurs = contributeurs.map(c => ({
        ...c,
        pole_nom:    c.pole_id ? c.pole_id[1] : "—",
        filiale_nom: c.company_id ? c.company_id[1] : "—",
        ro_nom:      c.responsable_offre_id ? c.responsable_offre_id[1] : "—",
      }));

      const porteurId = Array.isArray(opp.pole_id) ? opp.pole_id[0] : opp.pole_id;
      const exclus = new Set(contributeurs.map(c => Array.isArray(c.pole_id) ? c.pole_id[0] : c.pole_id));
      if (porteurId) exclus.add(porteurId);

      const polesDisponibles = poles.filter(p => !exclus.has(p.id)).map(p => ({
        ...p,
        filiale_id:  p.company_id ? p.company_id[0] : false,
        filiale_nom: p.company_id ? p.company_id[1] : "—",
        resp_id:     p.responsable_id ? p.responsable_id[0] : false,
      }));

      this.state.filialesAvecPoles = filiales.map(f => ({
        ...f, poles: polesDisponibles.filter(p => p.filiale_id === f.id),
      })).filter(f => f.poles.length > 0);
      this.state.polesFiltre = polesDisponibles;

    } catch(e) { console.error("RO Contributeurs _load:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (RO Contributeurs _load:)", { type: "warning", sticky: false }); } }
    finally { this.state.loading = false; }
  }

  onRoChange(ev) {
    const id = ev.target.value ? Number(ev.target.value) : false;
    this.state.selectedRoId = id;
    const u = this.state.responsablesOpts.find(u => u.id === id);
    this.state.selectedRoNom = u ? u.name : "";
  }

  selectPoleContrib(poleId, poleNom, respId) {
    if (this.state.selectedPoleId === poleId) {
      this.state.selectedPoleId  = false;
      this.state.selectedPoleNom = "";
      this.state.selectedRoId    = false;
      this.state.selectedRoNom   = "";
      return;
    }
    this.state.selectedPoleId  = poleId;
    this.state.selectedPoleNom = poleNom;
    if (respId) {
      this.state.selectedRoId = respId;
      const u = this.state.responsablesOpts.find(u => u.id === respId);
      this.state.selectedRoNom = u ? u.name : "";
    } else {
      this.state.selectedRoId  = false;
      this.state.selectedRoNom = "";
    }
  }

  async ajouterContributeur() {
    if (!this.state.selectedOppId) {
      this.notification.add("Veuillez sélectionner une opportunité", { type: "warning" }); return;
    }
    if (!this.state.selectedPoleId) {
      this.notification.add("Veuillez sélectionner un pôle contributeur", { type: "warning" }); return;
    }
    this.state.saving = true;
    try {
      await this.orm.create("sgao.participation.pole", [{
        opportunite_id:       this.state.selectedOppId,
        pole_id:              this.state.selectedPoleId,
        role:                 "contributeur",
        responsable_offre_id: this.state.selectedRoId || false,
        statut:               this.state.selectedRoId ? "affecte_ro" : "en_attente",
        instructions:         this.state.instructions || false,
      }]);
      this.notification.add(`Pôle contributeur ajouté : ${this.state.selectedPoleNom} ✓`, { type: "success" });
      this.state.selectedFilialeId = false;
      this.state.selectedPoleId    = false;
      this.state.selectedPoleNom   = "";
      this.state.selectedRoId      = false;
      this.state.selectedRoNom     = "";
      this.state.instructions      = "";
      await this._load();
    } catch(e) {
      this.notification.add("Erreur : " + (e.data?.message || e.message), { type: "danger" });
    } finally { this.state.saving = false; }
  }

  async retirerContributeur(participationId, poleNom) {
    if (!confirm(`Retirer le pôle contributeur « ${poleNom} » ?`)) return;
    try {
      await this.orm.unlink("sgao.participation.pole", [participationId]);
      this.notification.add(`Pôle contributeur retiré : ${poleNom}`, { type: "info" });
      await this._load();
    } catch(e) {
      this.notification.add("Erreur : " + (e.data?.message || e.message), { type: "danger" });
    }
  }

  terminer() {
    if (this.props.onTerminer) this.props.onTerminer();
  }
}

/* ══════════════════════════════════════════════════════
   ÉCRAN 7 — Synthèse des fiches
══════════════════════════════════════════════════════ */
export class RoEcranSynthese extends Component {
  static template = "sgao_frontend.RoEcranSynthese";

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.action       = useService("action");
    this.state = useState({
      oppsOptions:    [],
      selectedOppId:  false,
      loading:        true,
      loadingDetail:  false,
      participations: [],
      oppRef:         "",
      oppObjet:       "",
      budgetFmt:      "",
      dateRemiseFmt:  "",
      nbGo:           0,
      nbNogo:         0,
      nbEnAttente:    0,
      decisionFinale: "",
      motifsRo:       [],
      justifLines:    [],
      motifFinal:     "",
      saving:         false,
      ouverts:        {},
    });
    onWillStart(async () => {
      await Promise.all([this._load(), this._loadMotifsRo()]);
    });
  }

  async _load() {
    this.state.loading = true;
    try {
      let oppIds;
      if (this.props.poleId) {
        const parts = await this.orm.searchRead(
          "sgao.participation.pole",
          [["pole_id", "=", this.props.poleId], ["role", "=", "porteur"]],
          ["opportunite_id"], { limit: 200, context: { active_test: false } }
        );
        oppIds = [...new Set(
          parts.map(p => Array.isArray(p.opportunite_id) ? p.opportunite_id[0] : p.opportunite_id).filter(Boolean)
        )];
      } else {
        const parts = await this.orm.searchRead(
          "sgao.participation.pole",
          [["role", "=", "porteur"], "|",
           ["responsable_offre_id", "=", session.uid],
           ["pole_id.responsable_id", "=", session.uid]],
          ["opportunite_id"], { limit: 200, context: { active_test: false } }
        );
        oppIds = [...new Set(
          parts.map(p => Array.isArray(p.opportunite_id) ? p.opportunite_id[0] : p.opportunite_id).filter(Boolean)
        )];
      }

      if (oppIds.length === 0) { this.state.oppsOptions = []; return; }

      const opps = await this.orm.searchRead(
        "sgao.opportunite",
        [["id", "in", oppIds], ["statut", "in", ["affecte_evaluateur", "a_valider"]]],
        ["id","reference","code_affaire","objet","statut","budget_estime","devise","date_remise"],
        { limit: 200, order: "date_create desc", context: { active_test: false } }
      );

      // Charger le statut réel des participations
      const partStatuts = await this.orm.searchRead(
        "sgao.participation.pole",
        [["opportunite_id","in", oppIds], ["role","=","porteur"]],
        ["opportunite_id","statut"], { limit: 200, context: { active_test: false } }
      );
      const partStatutMap = {};
      for (const p of partStatuts) {
        const oid = Array.isArray(p.opportunite_id) ? p.opportunite_id[0] : p.opportunite_id;
        partStatutMap[oid] = p.statut;
      }

      const contribParts = await this.orm.searchRead(
        "sgao.participation.pole",
        [["opportunite_id","in", oppIds],["role","=","contributeur"]],
        ["opportunite_id"], { limit: 500 }
      );
      const hasContribSet = new Set(
        contribParts.map(p => Array.isArray(p.opportunite_id) ? p.opportunite_id[0] : p.opportunite_id)
      );

      const PART_LABEL = {
        affecte_evaluateur: "En analyse",
        a_valider:          "⏳ En attente RO",
        a_valider_budget:   "Validation budget",
        validee:            "Validée",
        rejete:             "Rejetée",
      };

      this.state.oppsOptions = opps.map(o => {
        const partStatut = partStatutMap[o.id] || o.statut;
        const label = PART_LABEL[partStatut] || statutLabel(o.statut);
        return {
          ...o,
          statut_label:     label,
          statut_display:   partStatut,
          budget_fmt:       fmt(o.budget_estime),
          has_contributeur: hasContribSet.has(o.id),
        };
      });

      if (this.props.initOppId) {
        const initId = Number(this.props.initOppId);
        if (!this.state.oppsOptions.some(o => o.id === initId)) {
          const [opp] = await this.orm.read("sgao.opportunite", [initId],
            ["id","reference","code_affaire","objet","budget_estime","devise","date_remise","statut"]);
          if (opp) {
            this.state.oppsOptions.push({
              ...opp,
              statut_label: statutLabel(opp.statut),
              budget_fmt:   fmt(opp.budget_estime),
              has_contributeur: false,
            });
          }
        }
        await this.selectOpp(initId);
      }
    } catch(e) { console.error("RoEcranSynthese _load:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (RoEcranSynthese _load:)", { type: "warning", sticky: false }); } }
    finally { this.state.loading = false; }
  }

  async selectOpp(oppId) {
    if (!oppId) return;
    const cleanOppId = Number(oppId);
    if (cleanOppId === this.state.selectedOppId && this.state.participations.length > 0) return;
    this.state.selectedOppId  = cleanOppId;
    this.state.participations = [];
    this.state.decisionFinale = "";
    this.state.justification  = "";
    this.state.ouverts        = {};
    this.state.loadingDetail  = true;
    try {
      try {
        const repRes = await fetch("/sgao/fiche/repair", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ jsonrpc: "2.0", method: "call", id: 1, params: {} }),
        });
        const repData = await repRes.json();
        if (repData?.result?.repaired > 0) console.log("repair_fiches:", repData.result.repaired, "fiche(s) corrigée(s)");
      } catch(_) {}

      const [[opp], parts] = await Promise.all([
        this.orm.read("sgao.opportunite", [oppId],
          ["id","reference","code_affaire","objet","budget_estime","devise","date_remise","client","statut"],
          { context: { active_test: false } }),
        this.orm.searchRead(
          "sgao.participation.pole",
          [["opportunite_id","=",oppId]],
          ["id","pole_id","company_id","role","responsable_offre_id",
           "coordinateur_id","evaluateur_id","statut","decision_fiche",
           "fiche_id","fiche_statut","instructions"],
          { order: "role desc, id asc" }
        ),
      ]);

      this.state.oppRef       = opp.reference;
      this.state.oppObjet     = opp.objet;
      this.state.budgetFmt    = fmt(opp.budget_estime);
      this.state.dateRemiseFmt = opp.date_remise
        ? new Date(opp.date_remise).toLocaleDateString("fr-FR") : "—";

      const ficheIds = parts
        .map(p => Array.isArray(p.fiche_id) ? p.fiche_id[0] : p.fiche_id)
        .filter(Boolean);
      const partIds = parts.map(p => p.id).filter(Boolean);

      const [fichesA, fichesB] = await Promise.all([
        ficheIds.length > 0
          ? this.orm.searchRead("sgao.fiche.analyse.dao", [["id","in",ficheIds]],
              ["id","reference","decision","justification","observations_rc_cps",
               "etude_faisabilite","equipe_proposee","statut_circuit","participation_id",
               "date_creation","evaluateur_signe_id","date_signature_evaluateur"])
          : Promise.resolve([]),
        partIds.length > 0
          ? this.orm.searchRead("sgao.fiche.analyse.dao", [["participation_id","in",partIds]],
              ["id","reference","decision","justification","observations_rc_cps",
               "etude_faisabilite","equipe_proposee","statut_circuit","participation_id",
               "date_creation","evaluateur_signe_id","date_signature_evaluateur"])
          : Promise.resolve([]),
      ]);

      const allFichesById = {};
      for (const f of [...fichesA, ...fichesB]) allFichesById[f.id] = f;
      const fiches = Object.values(allFichesById);

      const ficheByPartId = {};
      for (const f of fiches) {
        const pid = Array.isArray(f.participation_id) ? f.participation_id[0] : f.participation_id;
        if (pid) ficheByPartId[pid] = f;
      }

      const allFicheIds = fiches.map(f => f.id);
      const risques = allFicheIds.length > 0
        ? await this.orm.searchRead("sgao.risque", [["fiche_id","in",allFicheIds]],
            ["id","fiche_id","type_risque","description","niveau","strategie_prevention"],
            { order: "niveau desc, type_risque" })
        : [];

      const ficheMap  = Object.fromEntries(fiches.map(f => [f.id, f]));
      const risqueMap = {};
      for (const r of risques) {
        const fid = Array.isArray(r.fiche_id) ? r.fiche_id[0] : r.fiche_id;
        if (!risqueMap[fid]) risqueMap[fid] = [];
        risqueMap[fid].push(r);
      }

      const niveauLabel = { "1_faible":"Faible","2_moyen":"Moyen","3_eleve":"Élevé","4_critique":"Critique" };
      const niveauCls   = { "1_faible":"sgao-pill-green","2_moyen":"sgao-pill-orange","3_eleve":"sgao-pill-red","4_critique":"sgao-pill-red" };
      const typeLabel   = { technique:"Technique",client:"Client",delai:"Délai",ressources:"Ressources",financier:"Financier",autres:"Autres" };
      const circuitLabel = {
        brouillon:"Brouillon", en_attente_evaluateur:"Évaluation en cours",
        en_attente_ro:"⏳ En attente décision RO", validee_ro:"Décision RO : GO",
        a_valider_budget:"En attente validation budget", validee_budget:"Budget validé",
        rejete_ro:"Rejeté", rejete_budget:"Rejeté (budget)",
        valide:"✅ Validée",
      };

      this.state.participations = parts.map(p => {
        const ficheRawId = Array.isArray(p.fiche_id) ? p.fiche_id[0] : p.fiche_id;
        const fiche      = ficheRawId ? ficheMap[ficheRawId] : (ficheByPartId[p.id] || null);
        const ficheId    = fiche ? fiche.id : null;
        const mesRisques = ficheId ? (risqueMap[ficheId] || []) : [];

        return {
          ...p,
          pole_nom:    p.pole_id        ? p.pole_id[1]              : "—",
          filiale_nom: p.company_id     ? p.company_id[1]           : "—",
          ro_nom:      p.responsable_offre_id ? p.responsable_offre_id[1] : "—",
          coord_nom:   p.coordinateur_id ? p.coordinateur_id[1]     : "—",
          eval_nom:    p.evaluateur_id  ? p.evaluateur_id[1]        : "Non assigné",
          is_porteur:  p.role === "porteur",
          fiche: fiche ? {
            ...fiche,
            reference:     fiche.reference || "—",
            decision:      fiche.decision  || null,
            justification: (() => {
              if (!fiche.justification) return "";
              const lines = fiche.justification.split('\n').map(l => l.trim()).filter(Boolean);
              const isWordPerLine = lines.length > 3 && lines.every(l => l.split(' ').length <= 3);
              if (isWordPerLine) return lines.join(' ');
              return lines.join('\n');
            })(),
            justif_lines: (() => {
              if (!fiche.justification) return [];
              const lines = fiche.justification.split('\n').map(l => l.trim()).filter(Boolean);
              const isWordPerLine = lines.length > 3 && lines.every(l => l.split(' ').length <= 3);
              if (isWordPerLine) return [lines.join(' ')];
              return lines;
            })(),
            observations:  fiche.observations_rc_cps || "",
            faisabilite:   fiche.etude_faisabilite || "",
            equipe:        fiche.equipe_proposee  || "",
            circuit_label: circuitLabel[fiche.statut_circuit] || fiche.statut_circuit,
            eval_signataire: fiche.evaluateur_signe_id ? fiche.evaluateur_signe_id[1] : "—",
            date_signature:  fiche.date_signature_evaluateur
              ? new Date(fiche.date_signature_evaluateur).toLocaleDateString("fr-FR") : "—",
          } : null,
          risques: mesRisques.map(r => ({
            ...r,
            type_label:   typeLabel[r.type_risque] || r.type_risque,
            niveau_label: niveauLabel[r.niveau]    || r.niveau,
            niveau_cls:   niveauCls[r.niveau]      || "sgao-pill-gray",
          })),
          nb_risques_critiques: mesRisques.filter(r => ["3_eleve","4_critique"].includes(r.niveau)).length,
          decision_fiche_live: (() => {
            if (!fiche) return null;
            if (fiche.decision === 'contrainte_budget') return 'go';
            if (fiche.decision) return fiche.decision;
            const goStates = ['validee_ro','a_valider_budget','validee_budget','valide'];
            if (goStates.includes(fiche.statut_circuit)) return 'go';
            if (fiche.statut_circuit === 'rejete_ro') return 'nogo';
            return null;
          })(),
        };
      });

      this.state.nbGo        = this.state.participations.filter(p => p.decision_fiche_live === "go").length;
      this.state.nbNogo      = this.state.participations.filter(p => p.decision_fiche_live === "nogo").length;
      this.state.nbEnAttente = this.state.participations.filter(p => !p.decision_fiche_live).length;

      const porteur = parts.find(p => p.role === "porteur");
      if (porteur) this.state.ouverts[porteur.id] = true;

    } catch(e) { console.error("RoEcranSynthese selectOpp:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (RoEcranSynthese selectOpp:)", { type: "warning", sticky: false }); } }
    finally { this.state.loadingDetail = false; }
  }

  togglePart(partId) { this.state.ouverts = { ...this.state.ouverts, [partId]: !this.state.ouverts[partId] }; }
  isOuvert(partId) { return !!this.state.ouverts[partId]; }

  selectNogoRo() {
    this.state.decisionFinale = 'nogo';
    if (!this.state.justifLines.length) {
      this.state.justifLines = [{ motif_key: '', motif_label: '', commentaire: '', label_or_comment: '' }];
    }
    this._loadMotifsRo();
  }

  async _loadMotifsRo() {
    if (this.state.motifsRo.length) return;
    const m = await this.orm.call("sgao.justification.helper", "get_motifs", ["responsable_offre"]);
    this.state.motifsRo = [{ key: "", label: "-- Sélectionner un motif --" }, ...m];
  }

    onJustifSelectChangeRo(idx, ev) {
    const key = ev.target.value || "";
    const lines = [...this.state.justifLines];
    if (key === "__libre__") {
      lines[idx] = { ...lines[idx], motif_key: "", motif_label: "", commentaire: lines[idx].commentaire || "", label_or_comment: "" };
    } else {
      const motifs = this.state.motifsRo;
      const found = motifs.find(m => m.key === key);
      lines[idx] = { ...lines[idx], motif_key: key, motif_label: found ? found.label : "", commentaire: "", label_or_comment: found ? found.label : "" };
    }
    this.state.justifLines = lines;
  }

  onJustifInputRo(idx, ev) {
    const val = ev.target.value || "";
    const motifs = this.state.motifsRo;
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
  addJustifLineRo() { this.state.justifLines = [...this.state.justifLines, { motif_key: "", motif_label: "", commentaire: "", label_or_comment: "" }]; }
  removeJustifLineRo(idx) { this.state.justifLines = this.state.justifLines.filter((_, i) => i !== idx); this._syncJustifRo(); }
  onJustifMotifChangeRo(idx, ev) {
    const key = ev.target.value || "";
    const found = this.state.motifsRo.find(m => m.key === key);
    const lines = [...this.state.justifLines];
    lines[idx] = { ...lines[idx], motif_key: key, motif_label: found ? found.label : "" };
    this.state.justifLines = lines;
    this._syncJustifRo();
  }
  onJustifCommentChangeRo(idx, ev) {
    const lines = [...this.state.justifLines];
    lines[idx] = { ...lines[idx], commentaire: ev.target.value };
    this.state.justifLines = lines;
    this._syncJustifRo();
  }
  _syncJustifRo() {
    const parts = this.state.justifLines.map(l => {
      const m = l.motif_label || ""; const co = l.commentaire || "";
      return m && co ? `${m} — ${co}` : (m || co);
    }).filter(Boolean);
    this.state.justification = parts.join("\n");
  }

  async confirmerDecisionFinale() {
    if (!this.state.decisionFinale || !this.state.selectedOppId) return;
    if (this.state.decisionFinale === "nogo" && this.state.justifLines.filter(l => l.motif_label || l.commentaire).length === 0) {
      this.notification.add("Veuillez ajouter au moins une justification pour le NOT GO.", { type: "warning" }); return;
    }
    this._syncJustifRo();
    this.state.saving = true;
    try {
      if (this.state.decisionFinale === "go") {
        await this.orm.call("sgao.opportunite", "action_decision_finale_porteur",
          [[this.state.selectedOppId]], { decision: "go", motif: false });
        this.notification.add("Décision finale GO ✓ — Opportunité validée", { type: "success" });
      } else {
        const lines = this.state.justifLines.filter(l => l.motif_key || l.commentaire || l.label_or_comment).map(l => ({...l, commentaire: l.commentaire || l.label_or_comment || ""}));
        await this.orm.call("sgao.opportunite", "nogo_avec_justification",
          [[this.state.selectedOppId], lines]);
        this.notification.add("Décision finale NOT GO ✗ enregistrée", { type: "warning" });
      }
      await this._load();
      this.state.selectedOppId  = false;
      this.state.participations = [];
      this.state.decisionFinale = "";
      this.state.justification  = "";
    } catch(e) {
      this.notification.add("Erreur : " + (e.data?.message || e.message), { type: "danger" });
    } finally { this.state.saving = false; }
  }
}

/* ══════════════════════════════════════════════════════
   COMPOSANT RACINE — SgaoResponsable
══════════════════════════════════════════════════════ */
export class SgaoResponsable extends Component {
  static template   = "sgao_frontend.SgaoResponsable";
  static components = { RoEcranDashboard, RoEcranListe, RoEcranDetail, RoEcranAffectation, RoEcranContributeurs, RoEcranSynthese, EvEcranChatbot };
  static props      = ["*"];

  setup() {
    this.orm    = useService("orm");
    this.action = useService("action");

    const ctx     = this.props.action?.context || {};
    this.poleId   = ctx.sgao_pole_id   || null;
    this.poleName = ctx.sgao_pole_name || "Mon Pôle";
    this.poleCode = ctx.sgao_pole_code || "";

    this.state = useState({
      userName: session.name || "Responsable Offre",
      screen: "dashboard", affectOppId: null, detailOppId: null,
      contributeursOppId: null,
      chatbotOppId: null,
      nbAAffecter: 0, nbAValider: 0,
    });
    onWillStart(() => this._loadBadges());
  }

  async _loadBadges() {
    try {
      const domBase = this.poleId
        ? [["active","=",true],["pole_id","=",this.poleId]]
        : [["active","=",true],"|",["responsable_offre_id","=",session.uid],["pole_id.responsable_id","=",session.uid]];

      const domAff  = [...domBase, ["statut","=","affecte_ro"]];
      const domVal  = [...domBase, ["statut","=","a_valider"]];
      const [nAff, nVal] = await Promise.all([
        this.orm.searchCount("sgao.opportunite", domAff),
        this.orm.searchCount("sgao.opportunite", domVal),
      ]);
      this.state.nbAAffecter = nAff;
      this.state.nbAValider  = nVal;
    } catch(e) { console.error("Erreur silencieuse:", e); }
  }

  navigate(screen, opts = {}) {
    this.state.screen        = screen;
    this.state.affectOppId   = opts.affectOppId   ? Number(opts.affectOppId)   : null;
    this.state.decisionOppId = opts.decisionOppId ? Number(opts.decisionOppId) : null;
    this.state.detailOppId         = opts.detailOppId         ? Number(opts.detailOppId)         : null;
    this.state.contributeursOppId  = opts.contributeursOppId  ? Number(opts.contributeursOppId)  : null;
    this.state.syntheseOppId       = opts.syntheseOppId       ? Number(opts.syntheseOppId)       : null;
    this.state.chatbotOppId        = opts.chatbotOppId        ? Number(opts.chatbotOppId)        : null;
    this._loadBadges();
  }

  openDetail(oppId)        { this.navigate("detail",        { detailOppId: oppId }); }
  openAffectation(oppId)   { this.navigate("affectation",   { affectOppId: oppId }); }
  openFichesASigner()      { this.navigate("signatures"); }
  openContributeurs(oppId) { this.navigate("contributeurs", { contributeursOppId: oppId }); }
  openChatbot(oppId)       { this.navigate("chatbot",       { chatbotOppId: oppId || null }); }
}

registry.category("actions").add("sgao_responsable_view", SgaoResponsable, { force: true });