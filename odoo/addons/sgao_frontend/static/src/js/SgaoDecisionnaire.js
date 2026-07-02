/** @odoo-module **/
// [FIX] Import utilitaires partagés — évite la redéclaration
import { fmt, urgCls, budgetPillCls, statutLabel, statutCls, fmtDevise, fmtDeviseCourt, fmtDate} from "./sgao_utils";
/**
 * SGAO — SgaoDecisionnaire (Décisionnaire Stratégique)
 * Composant OWL principal — router 4 écrans :
 *   - DsEcranDashboard   : Tableau de bord + KPIs + pipeline
 *   - DsEcranListe       : Liste des opportunités + toggle étude
 *   - DsEcranDetail      : Détail opportunité + décision DS + pièces DAO
 *   - DsEcranAffectation : Organigramme CID + affectation pôle
 *   - SgaoDecisionnaire  : Composant racine (enregistré comme action client)
 */

import { Component, useState, onWillStart, onWillUpdateProps } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

// [GED] Helper partagé : devine le type d'une pièce depuis son nom de fichier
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
    dao_rc:        byType.rc   ? byType.rc.id    : false,
    dao_rc_name:   byType.rc   ? byType.rc.name  : false,
    dao_cps:       byType.cps  ? byType.cps.id   : false,
    dao_cps_name:  byType.cps  ? byType.cps.name : false,
    dao_acte:      byType.acte ? byType.acte.id   : false,
    dao_acte_name: byType.acte ? byType.acte.name : false,
    dao_bpu:       byType.bpu  ? byType.bpu.id    : false,
    dao_bpu_name:  byType.bpu  ? byType.bpu.name  : false,
    dao_cca:       byType.cca  ? byType.cca.id    : false,
    dao_cca_name:  byType.cca  ? byType.cca.name  : false,
    has_rc:        !!byType.rc,
    has_cps:       !!byType.cps,
    dao_others:    otherAttachments,
  };
}

import { registry } from "@web/core/registry";
import { session } from "@web/session";

/* ── Helpers ── */
/* ══════════════════════════════════════════════════════
   ÉCRAN 1 — Tableau de bord DS
══════════════════════════════════════════════════════ */
export class DsEcranDashboard extends Component {
  static template = "sgao_frontend.DsEcranDashboard";

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.action       = useService("action");
    this.state = useState({
      userName: session.name || "Décisionnaire Stratégique",
      kpi: { total: 0, enCours: 0, aValider: 0, validees: 0 },
      recentOpps: [],
      pipeline: [],
      loading: true,
    });
    onWillStart(() => this._load());
  }

  async _load() {
    this.state.loading = true;
    try {
      // STATUTS_LISTE = même domain que la liste "Opportunités" sidebar (sans filtre)
      const STATUTS_LISTE    = ["initialise","selectionne_etude","affecte_ro",
                                 "affecte_cd","affecte_evaluateur"];
      const STATUTS_EN_COURS = ["selectionne_etude","affecte_ro","affecte_cd",
                                 "affecte_evaluateur","a_valider","a_valider_budget"];
      const STATUTS_REJETES  = ["non_selectionne","rejete","rejete_budget"];

      const [opps, nValidees, nRejetes] = await Promise.all([
        this.orm.searchRead(
          "sgao.opportunite",
          [["statut","in",["initialise",...STATUTS_EN_COURS]]],
          ["id","reference","code_affaire","objet","client","source","date_remise",
           "jours_restants","statut","budget_estime","devise","has_rc","has_cps"],
          { limit: 100, order: "date_create desc" }
        ),
        this.orm.searchCount("sgao.opportunite",
          [["statut","=","validee"]], { context: { active_test: false } }),
        this.orm.searchCount("sgao.opportunite",
          [["statut","in",STATUTS_REJETES]], { context: { active_test: false } }),
      ]);

      let aValider = 0, enCours = 0, totalListe = 0;
      for (const o of opps) {
        if (o.statut === "initialise") aValider++;
        if (STATUTS_EN_COURS.includes(o.statut)) enCours++;
        if (STATUTS_LISTE.includes(o.statut)) totalListe++;
      }
      // total = même nombre que le badge "Opportunités" dans la sidebar
      Object.assign(this.state.kpi, { total: totalListe, enCours, aValider, validees: nValidees });

      this.state.recentOpps = opps.slice(0, 4).map(o => ({
        ...o,
        jours: o.jours_restants || 0,
        urgence_cls: urgCls(o.jours_restants || 0),
        statut_label: statutLabel(o.statut),
        statut_cls:   statutCls(o.statut),
      }));

      // Pipeline avec vrais counts (base = tout le portefeuille)
      const t = (totalListe + nValidees + nRejetes) || 1;
      this.state.pipeline = [
        { label: "Initialisé",         count: aValider,  bg: "#1A5472", pct: Math.round(aValider/t*100)  },
        { label: "En cours d'étude",   count: enCours,   bg: "#C4620C", pct: Math.round(enCours/t*100)   },
        { label: "Validées & Signées", count: nValidees, bg: "#16a34a", pct: Math.round(nValidees/t*100) },
        { label: "Rejetées",           count: nRejetes,  bg: "#C62828", pct: Math.round(nRejetes/t*100)  },
      ];
    } catch(e) { console.error("DS Dashboard:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (DS Dashboard:)", { type: "warning", sticky: false }); } }
    finally { this.state.loading = false; }
  }
}

/* ══════════════════════════════════════════════════════
   ÉCRAN 2 — Liste des opportunités
══════════════════════════════════════════════════════ */
export class DsEcranListe extends Component {
  static template = "sgao_frontend.DsEcranListe";
  static props = ["onNavigate", "onOpenDetail", "onOpenAffectation", "filtreStatutForce", "*"];

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.action       = useService("action");
    this.state = useState({
      opps: [],
      loading: true,
      filtreStatut: "",
      motifsDs:     [],
      justifLines:  [],
      showRejetModal: false,
      rejetOppId:   null,
      rejetOppRef:  "",
    });
    onWillStart(() => this._load());
    onWillUpdateProps(nextProps => {
      if (nextProps.filtreStatutForce !== this.props.filtreStatutForce) {
        this._load();
      }
    });
  }

  async _load() {
    this.state.loading = true;
    try {
      // Filtre forcé depuis la navigation (ex: Validation étude = initialise)
      const forceStatut = this.props.filtreStatutForce ?? null;
      // Construire le domaine selon le filtre (y compris filtres virtuels)
      let domain;
      if (!forceStatut) {
        // DS voit : à valider pour étude, à affecter, et suivi en cours
        domain = [["statut","in",["initialise","selectionne_etude","affecte_ro",
                                  "affecte_cd","affecte_evaluateur"]]];
      } else if (forceStatut === "en_cours") {
        // Suivi passif : opps affectées, en cours d'évaluation
        domain = [["statut","in",["affecte_ro","affecte_cd","affecte_evaluateur"]]];
      } else {
        domain = [["statut","=",forceStatut]];
      }
      if (!forceStatut && this.state.filtreStatut)
        domain.push(["statut", "=", this.state.filtreStatut]);

      const opps = await this.orm.searchRead(
        "sgao.opportunite", domain,
        ["id","reference","code_affaire","objet","client","source","date_remise",
         "jours_restants","has_rc", "has_cps", "dao_ids", "statut","budget_estime","devise"],
        { limit: 50, order: "date_create desc" }
      );
      this.state.opps = opps.map(o => ({
        ...o,
        jours:        o.jours_restants || 0,
        urgence_cls:  urgCls(o.jours_restants || 0),
        budget_fmt:   fmt(o.budget_estime),
        budget_cls:   budgetPillCls(o.budget_estime),
        statut_label: statutLabel(o.statut),
        statut_cls:   statutCls(o.statut),
        etude:        ["selectionne_etude","affecte_ro","affecte_cd",
                       "affecte_evaluateur","validee"].includes(o.statut),
      }));
    } catch(e) { console.error("DS Liste:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (DS Liste:)", { type: "warning", sticky: false }); } }
    finally { this.state.loading = false; }
  }

  onFiltreChange(ev) {
    this.state.filtreStatut = ev.target.value;
    this._load();
  }

  async validerEtude(opp, ev) {
    if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
    try {
      if (opp.statut === "initialise") {
        await this.orm.call("sgao.opportunite", "action_valider_etude", [[opp.id]]);
        this.notification.add(`${opp.reference} — Sélectionné pour étude ✓`, { type: "success" });
      } else {
        this.notification.add("Le statut ne permet pas cette action", { type: "warning" });
      }
      await this._load();
    } catch(e) {
      this.notification.add("Erreur : " + (e.message || "action impossible"), { type: "danger" });
    }
  }

  async rejeterOpp(opp, ev) {
    if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
    if (opp.statut !== "initialise") {
      this.notification.add("Le statut ne permet pas cette action", { type: "warning" });
      return;
    }
    // Load motifs if needed
    if (!this.state.motifsDs.length) {
      const m = await this.orm.call(
        "sgao.justification.helper", "get_motifs", ["decisionnaire"]
      );
      this.state.motifsDs = [{ key: "", label: "-- Sélectionner un motif --" }, ...m];
    }
    this.state.rejetOppId  = opp.id;
    this.state.rejetOppRef = opp.code_affaire || opp.reference || opp.objet || "";
    this.state.justifLines = [{ motif_key: "", motif_label: "", commentaire: "", label_or_comment: "" }];
    this.state.showRejetModal = true;
  }

    onJustifSelectChangeDs(idx, ev) {
    const key = ev.target.value || "";
    const lines = [...this.state.justifLines];
    if (key === "__libre__") {
      lines[idx] = { ...lines[idx], motif_key: "", motif_label: "", commentaire: lines[idx].commentaire || "", label_or_comment: "" };
    } else {
      const motifs = this.state.motifsDs;
      const found = motifs.find(m => m.key === key);
      lines[idx] = { ...lines[idx], motif_key: key, motif_label: found ? found.label : "", commentaire: "", label_or_comment: found ? found.label : "" };
    }
    this.state.justifLines = lines;
  }

  onJustifInputDs(idx, ev) {
    const val = ev.target.value || "";
    const motifs = this.state.motifsDs;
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
  addJustifLineDs() {
    this.state.justifLines = [...this.state.justifLines, { motif_key: "", motif_label: "", commentaire: "", label_or_comment: "" }];
  }

  removeJustifLineDs(idx) {
    this.state.justifLines = this.state.justifLines.filter((_, i) => i !== idx);
  }

  onJustifMotifChangeDs(idx, ev) {
    const key = ev.target.value || "";
    const found = this.state.motifsDs.find(m => m.key === key);
    const lines = [...this.state.justifLines];
    lines[idx] = { ...lines[idx], motif_key: key, motif_label: found ? found.label : "" };
    this.state.justifLines = lines;
  }

  onJustifCommentChangeDs(idx, ev) {
    const lines = [...this.state.justifLines];
    lines[idx] = { ...lines[idx], commentaire: ev.target.value };
    this.state.justifLines = lines;
  }

  fermerRejetModal() {
    this.state.showRejetModal = false;
    this.state.rejetOppId = null;
    this.state.justifLines = [];
  }

  async confirmerRejet() {
    const hasContent = this.state.justifLines.some(l => l.motif_key || l.commentaire || l.label_or_comment);
    if (!hasContent) {
      this.notification.add("Ajoutez au moins une justification.", { type: "warning" });
      return;
    }
    try {
      const lines = this.state.justifLines.filter(l => l.motif_key || l.commentaire || l.label_or_comment).map(l => ({...l, commentaire: l.commentaire || l.label_or_comment || ""}));
      await this.orm.call(
        "sgao.opportunite",
        "rejeter_avec_justification",
        [[this.state.rejetOppId], lines]
      );
      this.notification.add(`${this.state.rejetOppRef} — Opportunité rejetée ✗`, { type: "warning" });
      this.fermerRejetModal();
      await this._load();
    } catch(e) {
      this.notification.add("Erreur : " + (e.data?.message || e.message), { type: "danger" });
    }
  }
}

/* ══════════════════════════════════════════════════════
   ÉCRAN 3 — Détail opportunité + Décision DS
══════════════════════════════════════════════════════ */
export class DsEcranDetail extends Component {
  static template = "sgao_frontend.DsEcranDetail";

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.action       = useService("action");
    this.state = useState({
      opp:         null,
      loading:     true,
      decision:    null,   // 'oui' | 'non'
      commentaire: "",
      saving:      false,
      etude:       false,
    });
    onWillStart(() => this._load());
  }

  async _load() {
    const id = this.props.oppId;
    if (!id) { this.state.loading = false; return; }
    try {
      const [opp] = await this.orm.read(
        "sgao.opportunite", [id],
        ["id","reference","code_affaire","objet","client","source","type_ao","domaine",
         "financement","pole_id","partenaires","date_publication","date_remise",
         "budget_estime","devise","caution_provisoire","jours_restants","statut",
         "has_rc","has_cps","dao_ids","commentaire","create_date","besoin_validation_budget",
         "num_ordre","is_international","ville","visite_obligatoire","date_visite",
         "adresse_retrait","adresse_depot","cps_sur_portail"]
      );
      const j = opp.jours_restants || 0;
      this.state.opp = {
        ...opp,
        jours:          j,
        urgence_cls:    urgCls(j),
        budget_fmt:     fmt(opp.budget_estime),
        budget_cls:     budgetPillCls(opp.budget_estime),
        statut_label:   statutLabel(opp.statut),
        statut_cls:     statutCls(opp.statut),
        pole_nom:       opp.pole_id   ? opp.pole_id[1]   : "—",
        caution_fmt:    opp.caution_provisoire ? fmtDevise(opp.caution_provisoire, opp.devise) : "Non exigée",
        date_pub_fmt:   opp.date_publication   ? fmtDate(opp.date_publication)   : "—",
        date_rem_fmt:   opp.date_remise        ? fmtDate(opp.date_remise)        : "—",
        date_create_fmt: opp.create_date ? opp.create_date.split(" ")[0] : "—",
        date_creation_fmt: opp.create_date ? opp.create_date.split(" ")[0] : "—",
        source_label: {
          maroc_business:"Maroc Business", portail_ao:"Portail AO",
          banque_mondiale:"Banque Mondiale", bad:"BAD", berd:"BERD",
          pnud:"PNUD", ue:"UE", autre:"Autre",
        }[opp.source] || opp.source,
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
      // [GED] Charger les pièces DAO et construire les propriétés par type
      const daoAtts = await this._loadDaoAttachments(opp.id);
      Object.assign(this.state.opp, buildDaoByType(daoAtts));
      this.state.etude = !["initialise","non_selectionne"].includes(opp.statut);
    } catch(e) { console.error("DS Detail:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (DS Detail:)", { type: "warning", sticky: false }); } }
    finally { this.state.loading = false; }
  }

  viewDocument(attachmentId, fileName) {
    // [GED] Ouvre le document via l'URL GED Odoo native
    if (!attachmentId) { this.notification.add("Document non disponible", {type:"warning"}); return; }
    window.open(`/web/content/${attachmentId}?download=false`, "_blank");
  }

  async _loadDaoAttachments(oppId) {
    // [GED] Charge les pièces DAO depuis ir.attachment via sgao.dossier.dao
    try {
      const daos = await this.orm.searchRead(
        "sgao.dossier.dao", [["opportunite_id","=",oppId]], ["id","attachment_ids","has_rc","has_cps","nb_docs"], {limit:1}
      );
      if (daos.length === 0) return [];
      const dao = daos[0];
      if (!dao.attachment_ids || dao.attachment_ids.length === 0) return [];
      return await this.orm.searchRead(
        "ir.attachment",
        [["id","in",dao.attachment_ids]],
        ["id","name","mimetype","file_size"], {order:"name"}
      );
    } catch(e) { return []; }
  }

  selectDecision(val) {
    this.state.decision = this.state.decision === val ? null : val;
  }

  async enregistrerDecision() {
    if (!this.state.decision || !this.state.opp) return;
    this.state.saving = true;
    try {
      if (this.state.decision === "oui") {
        await this.orm.call("sgao.opportunite", "action_valider_etude", [[this.state.opp.id]]);
        this.notification.add("Opportunité validée pour étude ✓", { type: "success" });
      } else {
        // Call the internal method directly (bypass wizard — handled inline)
        await this.orm.call("sgao.opportunite", "do_rejeter_preselection", [[this.state.opp.id]]);
        this.notification.add("Opportunité rejetée", { type: "warning" });
      }
      // Commentaire via chatter (mail.message)
      if (this.state.commentaire) {
        await this.orm.call("sgao.opportunite", "message_post", [[this.state.opp.id]], {
          body: `[Décision DS] ${this.state.decision === "oui" ? "Validé pour étude" : "Abandonné"} — ${this.state.commentaire}`,
        });
      }
      await this._load();
    } catch(e) {
      this.notification.add("Erreur : " + (e.data?.message || e.message || "action impossible"), { type: "danger" });
    } finally { this.state.saving = false; }
  }
}

/* ══════════════════════════════════════════════════════
   ÉCRAN 4 — Affectation pôle (Organigramme CID)
══════════════════════════════════════════════════════ */
export class DsEcranAffectation extends Component {
  static template = "sgao_frontend.DsEcranAffectation";

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.action       = useService("action");
    this.state = useState({
      oppsOptions:          [],
      selectedOppId:        this.props.initOppId || false,
      poles:                [],
      filialesAvecPoles:    [],   // [{id, name, poles:[...]}, ...]
      polesSansFiliale:     [],   // pôles sans company_id (fallback)
      selectedPoleId:       false,
      selectedPoleNom:      "",
      instructions:         "",
      showModal:            false,
      affectConfirmee:      false,
      loading:              true,
      // Responsable Offre (obligatoire avant affectation)
      responsableOptions:   [],
      selectedResponsableId: false,
      selectedResponsableNom: "",
    });
    onWillStart(() => this._load());
  }

  async _load() {
    this.state.loading = true;
    try {
      const respGroupData = await this.orm.searchRead("ir.model.data", [["module", "=", "sgao_base"], ["name", "=", "group_responsable_opp"]], ["res_id"]);
      const respGroupId = respGroupData.length ? respGroupData[0].res_id : false;
      const respDomain = [["active", "=", true], ["login", "!=", "admin"]];
      if (respGroupId) {
        respDomain.push(["group_ids", "in", [respGroupId]]);
      }
      const [opps, poles, filiales, responsables] = await Promise.all([
        this.orm.searchRead(
          "sgao.opportunite",
          [["active","=",true],["statut", "=", "selectionne_etude"]],
          ["id","reference","objet","responsable_offre_id"],
          { limit: 50, order: "date_create desc" }
        ),
        this.orm.searchRead(
          "sgao.pole", [["active","=",true]],
          ["id","name","code","responsable_id","nb_divisions","company_id"],
          { order: "sequence, name" }
        ),
        this.orm.searchRead(
          "res.company",
          [["is_filiale_cid","=",true]],
          ["id","name","type_filiale"],
          { order: "name" }
        ),
        this.orm.searchRead(
          "res.users",
          respDomain,
          ["id","name","share"],
          { limit: 200, order: "name" }
        ),
      ]);
      this.state.responsableOptions = responsables;
      this.state.oppsOptions = opps;
      // Pré-remplir le responsable offre si une opp est déjà sélectionnée
      if (this.state.selectedOppId) {
        const selOpp = opps.find(o => o.id === this.state.selectedOppId);
        if (selOpp && selOpp.responsable_offre_id) {
          this.state.selectedResponsableId = selOpp.responsable_offre_id[0];
          this.state.selectedResponsableNom = selOpp.responsable_offre_id[1];
        }
      }
      const polesFormatted = poles.map(p => ({
        ...p,
        resp_nom: p.responsable_id ? p.responsable_id[1] : "—",
        resp_id:  p.responsable_id ? p.responsable_id[0] : false,
        filiale_id: p.company_id   ? p.company_id[0]     : false,
        selected:   p.id === this.state.selectedPoleId,
      }));
      this.state.poles = polesFormatted;

      // Grouper les pôles par filiale
      this.state.filialesAvecPoles = filiales.map(f => ({
        ...f,
        poles: polesFormatted.filter(p => p.filiale_id === f.id),
      })).filter(f => f.poles.length > 0);

      // Pôles sans filiale (fallback)
      this.state.polesSansFiliale = polesFormatted.filter(p => !p.filiale_id);

      // Si une opp est passée en paramètre mais pas dans la liste
      if (this.state.selectedOppId && !opps.find(o => o.id === this.state.selectedOppId)) {
        try {
          const [extra] = await this.orm.read("sgao.opportunite", [this.state.selectedOppId], ["id","reference","objet"]);
          this.state.oppsOptions.unshift(extra);
        } catch(_) {}
      }
    } catch(e) { console.error("DS Affectation:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (DS Affectation:)", { type: "warning", sticky: false }); } }
    finally { this.state.loading = false; }
  }

  selectOpp(ev) {
    const oppId = ev.target.value ? Number(ev.target.value) : false;
    this.state.selectedOppId = oppId;
    if (oppId) {
      const opp = this.state.oppsOptions.find(o => o.id === oppId);
      if (opp && opp.responsable_offre_id) {
        this.state.selectedResponsableId = opp.responsable_offre_id[0];
        this.state.selectedResponsableNom = opp.responsable_offre_id[1];
      } else {
        this.state.selectedResponsableId = false;
        this.state.selectedResponsableNom = "";
      }
    } else {
      this.state.selectedResponsableId = false;
      this.state.selectedResponsableNom = "";
    }
  }

  selectResponsable(ev) {
    const id = ev.target.value ? Number(ev.target.value) : false;
    this.state.selectedResponsableId = id;
    const r = this.state.responsableOptions.find(u => u.id === id);
    this.state.selectedResponsableNom = r ? r.name : "";
  }

  selectPole(poleId, poleNom) {
    this.state.selectedPoleId  = poleId;
    this.state.selectedPoleNom = poleNom;
    this.state.poles = this.state.poles.map(p => ({ ...p, selected: p.id === poleId }));

    // Auto-remplir le RO depuis le directeur du pôle
    const pole = this.state.poles.find(p => p.id === poleId);
    if (pole && pole.resp_id) {
      this.state.selectedResponsableId  = pole.resp_id;
      // Chercher le nom dans responsableOptions, sinon utiliser resp_nom
      const r = this.state.responsableOptions.find(r => r.id === pole.resp_id);
      this.state.selectedResponsableNom = r ? r.name : (pole.resp_nom || "");
    }
  }

  isPoleSelected(poleId) {
    return this.state.selectedPoleId === poleId;
  }

  ouvrirModalConfirm() {
    if (!this.state.selectedOppId) {
      this.notification.add("Veuillez sélectionner une opportunité", { type: "warning" });
      return;
    }
    if (!this.state.selectedPoleId) {
      this.notification.add("Veuillez sélectionner un pôle porteur dans l'organigramme", { type: "warning" });
      return;
    }
    if (!this.state.selectedResponsableId) {
      this.notification.add("Veuillez désigner un Responsable Offre", { type: "warning" });
      return;
    }
    this.state.showModal = true;
  }

  closeModal() { this.state.showModal = false; }

  async finaliserAffectation() {
    // Nouveau workflow v2 :
    // 1. Créer la participation 'porteur' sur l'opportunité
    // 2. Appeler action_affecter_pole() qui lit depuis participation_ids
    this.state.showModal = false;
    try {
      const oppId = this.state.selectedOppId;

      // Vérifier si une participation porteur existe déjà
      const existantes = await this.orm.searchRead(
        "sgao.participation.pole",
        [["opportunite_id","=", oppId], ["role","=","porteur"]],
        ["id"]
      );

      if (existantes.length > 0) {
        // Mettre à jour la participation existante (write, pas unlink+create)
        await this.orm.write("sgao.participation.pole", [existantes[0].id], {
          pole_id:              this.state.selectedPoleId,
          responsable_offre_id: this.state.selectedResponsableId,
          statut:               "en_attente",
          instructions:         this.state.instructions || false,
        });
      } else {
        // Créer une nouvelle participation porteur
        await this.orm.create("sgao.participation.pole", [{
          opportunite_id:       oppId,
          pole_id:              this.state.selectedPoleId,
          role:                 "porteur",
          responsable_offre_id: this.state.selectedResponsableId,
          statut:               "en_attente",
          instructions:         this.state.instructions || false,
        }]);
      }

      // 3. Mettre à jour les filiales impliquées sur l'opportunité
      const pole = this.state.poles.find(p => p.id === this.state.selectedPoleId);
      if (pole && pole.filiale_id) {
        await this.orm.write("sgao.opportunite", [oppId], {
          filiale_ids: [[4, pole.filiale_id]],
        });
      }

      // 4. Déclencher la transition de statut
      await this.orm.call("sgao.opportunite", "action_affecter_pole", [[oppId]]);

      this.state.affectConfirmee = true;
      this.notification.add(`Pôle porteur affecté : ${this.state.selectedPoleNom} ✓`, { type: "success" });
      setTimeout(() => {
        if (this.props.onNavigate) this.props.onNavigate("liste");
      }, 1200);
    } catch(e) {
      this.notification.add("Erreur : " + (e.data?.message || e.message || "Impossible d'affecter"), { type: "danger" });
    }
  }

  get oppSelectLabel() {
    if (!this.state.selectedOppId) return "";
    const o = this.state.oppsOptions.find(x => x.id === this.state.selectedOppId);
    return o ? `${o.code_affaire || o.reference} — ${o.objet}` : "";
  }
}

/* ══════════════════════════════════════════════════════
   ÉCRAN 5 — Signatures électroniques
   Liste des opportunités validées + signature électronique
══════════════════════════════════════════════════════ */
export class DsEcranSignatures extends Component {
  static template = "sgao_frontend.DsEcranSignatures";

  setup() {
    this.orm          = useService("orm");
    this.notification = useService("notification");
    this.action       = useService("action");
    this.state = useState({
      opps:        [],
      oppsValideesSignees: [],
      loading:     true,
      // Écran de signature
      mode:        "liste",   // "liste" | "signer"
      oppToSign:   null,
      participations: [],  // participations du pôle pour l'opp en cours de signature
      loadingParts: false,
      // Signature canvas
      drawing:     false,
      hasSignature:false,
      saving:      false,
      signed:      false,
      // Champs formulaire
      signataire:  "",
      qualite:     "",
      lieu:        "Casablanca",
      dateSign:    new Date().toISOString().split("T")[0],
    });
    onWillStart(() => this._load());
  }

  async _load() {
    this.state.loading = true;
    try {
      // [FIX] Chercher dans sgao.fiche.analyse.dao avec statut_circuit = en_attente_dg
      // L'ancien domaine [opp.statut in [validee,soumise]] cherchait des opportunités
      // déjà finalisées. Le DG doit voir les fiches en attente de SA signature.
      const fiches = await this.orm.searchRead(
        "sgao.fiche.analyse.dao",
        [["statut_circuit", "in", ["en_attente_ro_signature", "en_attente_dg_signature", "en_attente_dg"]]],
        ["id","opportunite_id","decision","decision_ro","date_creation",
         "justification","justification_ro",
         "evaluateur_signe_id","ro_signe_id","statut_circuit",
         "opp_objet","opp_client","opp_domaine","opp_budget","opp_devise",
         "opp_date_remise","opp_code_affaire","opp_reference"],
        { limit: 50, order: "date_creation desc" }
      );
      // Charger les détails des opportunités associées
      const oppIds = [...new Set(fiches.map(f => f.opportunite_id[0]))];
      const opps = oppIds.length ? await this.orm.read(
        "sgao.opportunite", oppIds,
        ["id","reference","code_affaire","objet","client","domaine","date_remise",
         "jours_restants","budget_estime","devise","statut","has_rc","has_cps"]
      ) : [];
      const oppMap = Object.fromEntries(opps.map(o => [o.id, o]));
      this.state.opps = fiches.map(f => {
        const o = oppMap[f.opportunite_id[0]] || {};
        const j = o.jours_restants || 0;
        return {
          ...o,
          fiche_id:        f.id,
          decision:        f.decision,
          decision_ro:     f.decision_ro,
          justification:   f.justification   || "",
          justification_ro: f.justification_ro || "",
          jours:           j,
          urgence_cls:     urgCls(j),
          budget_fmt:      fmtDeviseCourt(o.budget_estime, o.devise),
          statut_label:    statutLabel(o.statut),
          statut_cls:      statutCls(o.statut),
          signee:          false,
          eval_signe:      f.evaluateur_signe_id ? f.evaluateur_signe_id[1] : "—",
          ro_signe:        f.ro_signe_id ? f.ro_signe_id[1] : "—",
          // Champs related fiche (fallback si opp pas rechargée)
          fiche_objet:     f.opp_objet    || o.objet  || "—",
          fiche_client:    f.opp_client   || o.client || "—",
          fiche_domaine:   f.opp_domaine  || o.domaine || "—",
          fiche_budget:    f.opp_budget   || o.budget_estime || 0,
          fiche_devise:    f.opp_devise   || o.devise || "MAD",
          fiche_echeance:  f.opp_date_remise || o.date_remise || "—",
          fiche_ref:       f.opp_reference   || o.reference  || "—",
          fiche_code:      f.opp_code_affaire || o.code_affaire || "—",
        };
      });

      // Historique opportunités validées et signées
      try {
        const vs = await this.orm.searchRead(
          "sgao.opportunite",
          [["statut", "=", "validee"]],
          ["id","reference","code_affaire","name","client","budget_estime","devise","date_remise"],
          { limit: 50, order: "date_create desc", context: { active_test: false } }
        );
        this.state.oppsValideesSignees = vs.map(o => ({
          ...o, objet: o.name || "—",
          budget_fmt: fmt(o.budget_estime),
          date_fmt: o.date_remise ? new Date(o.date_remise).toLocaleDateString("fr-FR") : "—",
        }));
      } catch(_) {}
    } catch(e) { console.error("DS Signatures:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (DS Signatures:)", { type: "warning", sticky: false }); } }
    finally { this.state.loading = false; }
  }

  async ouvrirSignature(opp) {
    this.state.oppToSign   = opp;
    this.state.mode        = "signer";
    this.state.hasSignature= false;
    this.state.signed      = false;
    this.state.signataire  = session.name || "";
    this.state.qualite     = "Directeur Général";
    this.state.lieu        = "Casablanca";
    this.state.dateSign    = new Date().toISOString().split("T")[0];
    this.state.participations = [];
    // Initialiser le canvas après rendu
    setTimeout(() => this._initCanvas(), 100);
    // Charger les participations (pôles, coordinateurs, évaluateurs, décisions)
    if (opp && opp.id) {
      this.state.loadingParts = true;
      try {
        const parts = await this.orm.searchRead(
          "sgao.participation.pole",
          [["opportunite_id", "=", opp.id]],
          ["id", "pole_id", "coordinateur_id", "evaluateur_id", "decision_fiche", "role"]
        );
        this.state.participations = parts.map(p => ({
          id:            p.id,
          pole_nom:      Array.isArray(p.pole_id)      ? p.pole_id[1]      : (p.pole_id || "—"),
          coord_nom:     Array.isArray(p.coordinateur_id) ? p.coordinateur_id[1] : (p.coordinateur_id || "—"),
          eval_nom:      Array.isArray(p.evaluateur_id)   ? p.evaluateur_id[1]   : (p.evaluateur_id   || "—"),
          decision:      p.decision_fiche || null,
          role:          p.role || "porteur",
        }));
      } catch(e) { console.warn("DS: Participations load failed:", e.message); }
      this.state.loadingParts = false;
    }
  }

  retourListe() {
    this.state.mode      = "liste";
    this.state.oppToSign = null;
  }

  /* ── Canvas signature ── */
  _initCanvas() {
    const canvas = document.getElementById("sgao-sign-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.strokeStyle = "#0D2233";
    ctx.lineWidth   = 2.5;
    ctx.lineCap     = "round";
    ctx.lineJoin    = "round";
    this._ctx = ctx;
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

  onCanvasMouseUp()   { this.state.drawing = false; }
  onCanvasMouseLeave(){ this.state.drawing = false; }

  /* Touch support mobile */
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
    try {
      // [FIX] Le DG doit signer la FICHE DAO via action_signer_dg (et non l'opportunité).
      // C'est action_signer_dg qui clôture le circuit et met opp.statut → validee/rejete.
      const ficheId = this.state.oppToSign.fiche_id;
      if (!ficheId) throw new Error("Fiche DAO introuvable pour cette opportunité");
      await this.orm.call(
        "sgao.fiche.analyse.dao",
        "action_signer_dg",
        [[ficheId]]
      );
      this.state.signed = true;
      this.notification.add("Opportunité signée électroniquement ✓", { type: "success" });
      setTimeout(() => {
        this.retourListe();
        this._load();
      }, 2000);
    } catch(e) {
      this.notification.add("Erreur : " + (e.data?.message || e.message || "Impossible de signer"), { type: "danger" });
    } finally { this.state.saving = false; }
  }
}
/* ══════════════════════════════════════════════════════
   COMPOSANT RACINE — SgaoDecisionnaire
   Action client Odoo 19 : tag "sgao_decisionnaire_view"
══════════════════════════════════════════════════════ */
export class SgaoDecisionnaire extends Component {
  static template = "sgao_frontend.SgaoDecisionnaire";
  static components = { DsEcranDashboard, DsEcranListe, DsEcranDetail, DsEcranAffectation };

  setup() {
    this.orm = useService("orm");
    this.state = useState({
      screen:             "dashboard",
      detailOppId:        null,
      affectOppId:        null,
      filtreStatutForce:  null,   // filtre imposé à DsEcranListe
      nbAValider:   0,
      nbAAffecter:  0,
      
      userName:     session.name || "Décisionnaire Stratégique",
    });
    onWillStart(() => this._loadBadges());
  }

  async _loadBadges() {
    try {
      const [nv, na, nTotal] = await Promise.all([
        // "Valider pour étude" → statut initialise
        this.orm.searchCount("sgao.opportunite", [["active","=",true],["statut","=","initialise"]]),
        // "Affectation pôles" → statut selectionne_etude
        this.orm.searchCount("sgao.opportunite", [["active","=",true],["statut","=","selectionne_etude"]]),
        // "Opportunités" (liste sans filtre) → tous les statuts actifs visibles
        this.orm.searchCount("sgao.opportunite", [["active","=",true],["statut","in",
          ["initialise","selectionne_etude","affecte_ro","affecte_cd","affecte_evaluateur"]]]),
      ]);
      this.state.nbAValider  = nv;
      this.state.nbAAffecter = na;
      this.state.nbTotal     = nTotal;
    } catch(e) { console.error("Erreur silencieuse:", e); }
  }

  navigate(screen, opts = {}) {
    // Mettre à jour les IDs AVANT de changer d'écran
    if (screen === "detail")       this.state.detailOppId  = opts.oppId      ?? this.state.detailOppId;
    if (screen === "affectation")  this.state.affectOppId  = opts.affectOppId ?? this.state.affectOppId;
    // Filtre de statut forcé (ex: Validation étude → initialise seulement)
    this.state.filtreStatutForce = opts.filtreStatut ?? null;
    // Réinitialiser les IDs quand on quitte l'écran concerné
    if (screen !== "detail")       this.state.detailOppId  = null;
    if (screen !== "affectation")  this.state.affectOppId  = null;
    // Changer d'écran en dernier
    this.state.screen = screen;
    this._loadBadges();
  }

  openDetail(oppId)      { this.navigate("detail",      { oppId }); }
  openAffectation(oppId) { this.navigate("affectation", { affectOppId: oppId }); }
}


registry.category("actions").add("sgao_decisionnaire_view", SgaoDecisionnaire, { force: true });