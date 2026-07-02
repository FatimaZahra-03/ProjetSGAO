/** @odoo-module **/
// [FIX] Import utilitaires partagés — supprime les helpers dupliqués localement
import { fmt, urgCls, fmtDate, enrichOpp, statutLabel, statutCls, initiales, scoreCls, fmtDevise, fmtDeviseCourt} from "./sgao_utils";
/**
 * SGAO — SgaoVeilleurOpp
 * Composant OWL principal pour le Veilleur d'Opportunités.
 * 4 écrans dans un composant racine routeur :
 *   - VeilleurOppVeille  : Veille IA (liste + filtres + détail latéral)
 *   - VeilleurOppForm    : Formulaire 5 étapes avec stepper
 *   - VeilleurOppListe   : Liste des opportunités enregistrées
 *   - VeilleurOppDetail  : Détail d'une opportunité + pièces DAO + ChatBot
 *   - SgaoVeilleurOpp    : Composant racine (router d'écrans)
 */

import { Component, useState, onWillStart } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { registry } from "@web/core/registry";
import { session } from "@web/session";

/* ── Helpers ── */
/* ══════════════════════════════════════════════════════
   SOUS-COMPOSANT : Écran Veille IA
══════════════════════════════════════════════════════ */
export class VeilleurOppVeille extends Component {
  static template = "sgao_frontend.VeilleurOppVeille";

  setup() {
    this.orm = useService("orm");
    this.notification = useService("notification");
    this.state = useState({
      userName:     session.name || "Veilleur Opportunité",
      veilles:      [],
      selected:     null,
      loading:      false,
      filtres:      { domaine: "", source: "" },
      last_sync:    null,
      new_count:    0,
      plateformes: [
        { key: "portail_ao",     name: "Portail des Marchés Publics", actif: true  },
        { key: "maroc_business", name: "Maroc Business",              actif: false },
      ],
    });
    onWillStart(async () => {
      await this._loadStatus();
      await this._load();
      this._startPolling();
    });
  }

  async _load() {
    this.state.loading = true;
    try {
      // Filtre de base : exclure ignorés, supprimés, importés
      // active_test:false → bypass le filtre automatique Odoo sur _active_name
      // Les veilles archivées (importe/supprime) sont exclues via statut
      const domain = [["statut", "not in", ["ignore", "supprime", "importe"]]];
      if (this.state.filtres.domaine)
        domain.push(["domaine", "=", this.state.filtres.domaine]);
      if (this.state.filtres.source)
        domain.push(["source", "=", this.state.filtres.source]);

      const veilles = await this.orm.searchRead(
        "sgao.veille", domain,
        ["id","name","objet_ao","description","source","domaine","client","is_bailleur",
         "score_pertinence","budget_estime_float","date_remise","date_publication",
         "has_rc","has_cps","statut"],
        { limit: 50, order: "score_pertinence desc", context: { active_test: false } }
      );
      this.state.veilles = veilles.map((v) => ({
        ...v,
        // Afficher l'objet en priorité, sinon la description, sinon la référence
        objet_ao: v.objet_ao || v.description || v.name,
        score: v.score_pertinence || 0,
        budget_fmt: v.budget_estime_float > 0 ? fmt(v.budget_estime_float) : 'Non communiqué',
        jours: v.date_remise
          ? Math.ceil((new Date(v.date_remise) - new Date()) / 86400000)
          : "—",
        score_cls: scoreCls(v.score_pertinence || 0),
      }));
      if (this.state.veilles.length > 0 && !this.state.selected)
        this.state.selected = this.state.veilles[0];
    } catch (e) { console.warn("Veille load:", e); }
    finally { this.state.loading = false; }
  }

  async _loadStatus() {
    try {
      const res  = await fetch("/sgao/veille/status");
      const data = await res.json();
      if (data.status === "ok") {
        this.state.last_sync = data.last_sync;
      }
    } catch (e) { /* silencieux */ }
  }

  _startPolling() {
    // Vérifie toutes les 5 minutes si de nouveaux AO sont disponibles
    setInterval(async () => {
      try {
        const res  = await fetch("/sgao/veille/status");
        const data = await res.json();
        if (data.status === "ok" && data.last_sync !== this.state.last_sync) {
          this.state.last_sync = data.last_sync;
          const before = this.state.veilles.length;
          await this._load();
          const added = this.state.veilles.length - before;
          if (added > 0) {
            this.notification.add(
              `🔔 ${added} nouvelle(s) opportunité(s) disponible(s)`,
              { type: "info", sticky: false }
            );
          }
        }
      } catch (e) { /* silencieux */ }
    }, 5 * 60 * 1000);
  }

  fmtLastSync() {
    if (!this.state.last_sync) return "Jamais synchronisé";
    const d    = new Date(this.state.last_sync);
    const now  = new Date();
    const diff = Math.floor((now - d) / 60000);
    if (diff < 1)   return "À l'instant";
    if (diff < 60)  return `Il y a ${diff} min`;
    const h = Math.floor(diff / 60);
    if (h < 24)     return `Il y a ${h}h`;
    return `Il y a ${Math.floor(h / 24)}j`;
  }

  selectVeille(v) { this.state.selected = v; }

  async importVeille(v, ev) {
    if (ev) ev.stopPropagation();
    if (this.props.onImport) this.props.onImport(v);
  }

  async supprimerVeille(v, ev) {
    if (ev) ev.stopPropagation();
    await this.orm.write("sgao.veille", [v.id], { statut: "supprime" });
    if (this.state.selected && this.state.selected.id === v.id)
      this.state.selected = null;
    await this._load();
  }

  async retryDocs(v, ev) {
    if (ev) ev.stopPropagation();
    try {
      const res  = await fetch(`/sgao/veille/${v.id}/retry_docs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ jsonrpc: "2.0", method: "call", id: 1, params: {} }),
      });
      const data = await res.json();
      const r    = data?.result || {};
      if (r.status === "ok") {
        this.notification.add(r.message, { type: r.added > 0 ? "success" : "warning" });
        await this._load();
      } else {
        this.notification.add(r.message || "Erreur", { type: "danger" });
      }
    } catch (e) {
      this.notification.add("Erreur réseau", { type: "danger" });
    }
  }

  async syncVeille() {
    try {
      this.state.loading = true;
      this.notification.add("Synchronisation lancée… (peut prendre quelques secondes)", { type: "info", sticky: false });
      const syncRes  = await fetch("/sgao/veille/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ jsonrpc: "2.0", method: "call", id: 1, params: {} }),
      });
      const syncData = await syncRes.json();
      const created  = syncData?.result?.created ?? syncData?.created ?? 0;
      // Recharger le statut
      const res2  = await fetch("/sgao/veille/status");
      const sdata = await res2.json();
      if (sdata.status === "ok") this.state.last_sync = sdata.last_sync;
      // Recharger la liste immédiatement
      await this._load();
      const msg = created > 0
        ? `✓ ${created} nouvelle(s) opportunité(s) détectée(s) !`
        : `Synchronisation terminée — ${this.state.veilles.length} AO disponible(s)`;
      this.notification.add(msg, { type: created > 0 ? "success" : "info", sticky: false });
    } catch (e) {
      console.error("Sync error:", e);
      this.notification.add("Erreur synchronisation : " + (e.message || e), { type: "danger" });
    } finally {
      this.state.loading = false;
    }
  }

  onFiltreChange() { this._load(); }
  goNouvelleOpp() { if (this.props.onNavigate) this.props.onNavigate("form"); }
}

/* ══════════════════════════════════════════════════════
   SOUS-COMPOSANT : Formulaire 5 étapes
══════════════════════════════════════════════════════ */
export class VeilleurOppForm extends Component {
  static template = "sgao_frontend.VeilleurOppForm";

  setup() {
    this.orm = useService("orm");
    this.notification = useService("notification");
    this.state = useState({
      step: 1,
      importFromVeille: false,
      importTitle: "",
      editMode: false,
      editOppId: null,
      editDaoId: null,
      clientsOpts: [],
      countriesOpts: [],
      villesOpts: [],
      allStates: [],
      currenciesOpts: [],
      form: {
        source: "portail_ao", lien: "", type_ao: "ao_ouvert",
        lieu_remise: "electronique", objet: "", client: "",
        pays: "Maroc", ville: "",
        observations: "", date_publication: "", date_remise: "",
        budget: "", caution: "", financement: "", devise: "MAD",
        is_international: false,
        adresse_retrait: "", reference: "",
      },
      pieces: {
        rc:        { present: false, label: "RC — Règlement de la Consultation",               origine: null, filename: null, data: null },
        cps:       { present: false, label: "CPS — Cahier des Prescriptions Spéciales",        origine: null, filename: null, data: null },
      },
      autresPieces: [],
      saving: false,
    });
    onWillStart(async () => {
      // Charger la liste des clients (res.partner)
      try {
        const clients = await this.orm.searchRead(
          "res.partner",
          [["is_company","=",true],["active","=",true]],
          ["id","name"],
          { limit: 200, order: "name asc" }
        );
        this.state.clientsOpts = clients;
      } catch(e) { console.error("Clients load:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (Clients load:)", { type: "warning", sticky: false }); } }

      // Charger les pays (res.country)
      try {
        const countries = await this.orm.searchRead(
          "res.country", [], ["id", "name"], { order: "name asc", limit: 300 }
        );
        this.state.countriesOpts = countries;
      } catch(e) { console.error("Countries load:", e); }

      // Charger les villes/régions depuis res.country.state
      try {
        const states = await this.orm.searchRead(
          "res.country.state", [], ["id", "name", "country_id"], { order: "name asc", limit: 1000 }
        );
        this.state.allStates = states;
        this.state.villesOpts = states.map(s => s.name);
      } catch(e) {
        console.error("States load:", e);
        this.state.villesOpts = [
          "Agadir","Al Hoceima","Béni Mellal","Casablanca","Dakhla","El Jadida",
          "Errachidia","Essaouira","Fès","Guelmim","Kénitra","Khénifra","Khouribga",
          "Laâyoune","Marrakech","Meknès","Nador","Ouarzazate","Oujda",
          "Rabat","Safi","Salé","Settat","Tanger","Taroudant","Taza","Tétouan","Tiznit"
        ];
      }

      // Charger les devises (res.currency) — actives ET inactives pour avoir la liste complète
      try {
        // On essaie d'abord avec active_test:false pour récupérer toutes les devises
        const currencies = await this.orm.searchRead(
          "res.currency", [], ["id", "name"], { order: "name asc", limit: 200, context: { active_test: false } }
        );
        if (currencies.length === 0) throw new Error("empty");
        const mad = currencies.filter(c => c.name === "MAD");
        const rest = currencies.filter(c => c.name !== "MAD");
        this.state.currenciesOpts = [...mad, ...rest];
      } catch(e) {
        // Fallback : liste des devises courantes
        this.state.currenciesOpts = [
          {id:1,name:"MAD"},{id:2,name:"EUR"},{id:3,name:"USD"},{id:4,name:"GBP"},
          {id:5,name:"XOF"},{id:6,name:"XAF"},{id:7,name:"SAR"},{id:8,name:"AED"},
          {id:9,name:"CHF"},{id:10,name:"JPY"},{id:11,name:"CNY"},{id:12,name:"CAD"}
        ];
      }

      // Mode édition : charger les données de l'opportunité existante
      const editId = this.props.editOppId;
      if (editId) {
        this.state.editMode = true;
        this.state.editOppId = editId;
        try {
          const [opp] = await this.orm.read(
            "sgao.opportunite", [editId],
            ["id","name","client","source","lien_source","type_ao","lieu_remise",
             "pays","ville","commentaire","date_publication","date_remise",
             "budget_estime","devise","caution_provisoire","financement",
             "is_international","adresse_retrait","reference","domaine",
             "has_rc","has_cps","dao_ids"]
          );
          Object.assign(this.state.form, {
            objet:           opp.name || "",
            client:          opp.client || "",
            source:          opp.source || "portail_ao",
            lien:            opp.lien_source || "",
            type_ao:         opp.type_ao || "ao_ouvert",
            lieu_remise:     opp.lieu_remise || "electronique",
            pays:            opp.pays || "Maroc",
            ville:           opp.ville || "",
            observations:    opp.commentaire || "",
            date_publication:opp.date_publication || "",
            date_remise:     opp.date_remise || "",
            budget:          opp.budget_estime ? String(opp.budget_estime) : "",
            caution:         opp.caution_provisoire || "",
            financement:     opp.financement || "",
            devise:          opp.devise || "MAD",
            is_international:opp.is_international || false,
            adresse_retrait: opp.adresse_retrait || "",
            reference:       opp.reference || "",
            domaine:         opp.domaine || "",
          });
          // Charger les pièces existantes depuis la GED
          if (opp.dao_ids && opp.dao_ids.length > 0) {
            const atts = await this.orm.searchRead(
              "ir.attachment",
              [["res_model","=","sgao.dossier.dao"],["res_id","in",opp.dao_ids]],
              ["id","name"], { order: "name" }
            );
            const daos = await this.orm.searchRead(
              "sgao.dossier.dao", [["opportunite_id","=",editId]], ["id"], { limit: 1 }
            );
            if (daos.length > 0) this.state.editDaoId = daos[0].id;
            for (const att of atts) {
              const n = (att.name || "").toLowerCase();
              if (n.includes("rc") || n.includes("reglement") || n.includes("consultation")) {
                Object.assign(this.state.pieces.rc, { present: true, origine: "existant", filename: att.name, attId: att.id });
              } else if (n.includes("cps") || n.includes("prescriptions") || n.includes("cahier")) {
                Object.assign(this.state.pieces.cps, { present: true, origine: "existant", filename: att.name, attId: att.id });
              }
            }
          }
        } catch(e) { console.error("Chargement édition:", e); if (this.notification) { this.notification.add("Erreur lors du chargement (Chargement édition:)", { type: "warning", sticky: false }); } }
        return;
      }

      // Mode import depuis Veille IA
      const imp = this.props.importData;
      if (imp) {
        this.state.importFromVeille = true;
        this.state.importTitle = imp.objet_ao || imp.name || "";
        Object.assign(this.state.form, {
          source: imp.source || "portail_ao",
          objet: imp.objet_ao || imp.name || "",
          client: imp.client || "",
          budget: imp.budget_estime_float || "",
          date_remise: imp.date_remise || "",
          pays: imp.pays || "Maroc",
          lien: imp.name || "",
          ville: imp.ville || "",
          reference: imp.name || "",
          date_publication: imp.date_publication || "",
          domaine: imp.domaine || "",
        });
        if (imp.has_rc) {
          Object.assign(this.state.pieces.rc, { present: true, origine: "veille_ia",
            filename: "RC_" + (imp.name || "").substring(0, 20).replace(/\s/g, "_") + ".pdf" });
        }
        if (imp.has_cps) {
          Object.assign(this.state.pieces.cps, { present: true, origine: "veille_ia",
            filename: "CPS_" + (imp.name || "").substring(0, 20).replace(/\s/g, "_") + ".pdf" });
        }

        // Récupérer les fichiers RC/CPS en base64 depuis le backend
        if (imp.id && (imp.has_rc || imp.has_cps)) {
          try {
            const resp = await fetch(`/sgao/veille/${imp.id}/data`);
            const vdata = await resp.json();
            if (vdata.status === "ok") {
              if (vdata.doc_rc) {
                Object.assign(this.state.pieces.rc, {
                  data: vdata.doc_rc,
                  filename: vdata.doc_rc_name || this.state.pieces.rc.filename,
                });
              }
              if (vdata.doc_cps) {
                Object.assign(this.state.pieces.cps, {
                  data: vdata.doc_cps,
                  filename: vdata.doc_cps_name || this.state.pieces.cps.filename,
                });
              }
            }
          } catch (e) { console.warn("Chargement docs veille:", e); }
        }
      }
    });
  }

  get budgetNeedsValidation() {
    return this.state.form.budget && Number(this.state.form.budget) >= 5000000;
  }

  get joursRestants() {
    if (!this.state.form.date_remise) return null;
    return Math.ceil((new Date(this.state.form.date_remise) - new Date()) / 86400000);
  }

  nextStep() {
    if (this.state.step === 3) { this._enregistrer(); }
    else { this.state.step++; }
  }
  prevStep() { if (this.state.step > 1) this.state.step--; }
  annuler() { if (this.props.onNavigate) this.props.onNavigate("veille"); }

  onPaysChange(ev) {
    const selectedCountry = ev.target.value;
    this.state.form.pays = selectedCountry;
    this.state.form.ville = ""; // reset ville when country changes
    if (this.state.allStates && this.state.allStates.length > 0) {
      // Find matching country id
      const countryObj = this.state.countriesOpts.find(c => c.name === selectedCountry);
      if (countryObj) {
        const filtered = this.state.allStates
          .filter(s => s.country_id && s.country_id[0] === countryObj.id)
          .map(s => s.name);
        this.state.villesOpts = filtered.length > 0 ? filtered : this.state.allStates.map(s => s.name);
      } else {
        this.state.villesOpts = this.state.allStates.map(s => s.name);
      }
    }
  }

  async _enregistrer() {
    this.state.saving = true;
    try {
      const vals = {
        source:              this.state.form.source,
        lien_source:         this.state.form.lien,
        type_ao:             this.state.form.type_ao,
        name:                this.state.form.objet,
        client:              this.state.form.client,
        pays:                this.state.form.pays || "Maroc",
        ville:               this.state.form.ville || false,
        commentaire:         this.state.form.observations,
        date_publication:    this.state.form.date_publication || false,
        date_remise:         this.state.form.date_remise || false,
        budget_estime:       this.state.form.budget ? Number(this.state.form.budget) : 0,
        caution_provisoire:  this.state.form.caution || false,
        financement:         this.state.form.financement || false,
        devise:              this.state.form.devise || "MAD",
        is_international:    this.state.form.is_international || false,
        adresse_retrait:     this.state.form.adresse_retrait || false,
        reference:           this.state.form.reference || "",
        domaine:             this.state.form.domaine || false,
      };

      let oppId;
      let daoId = this.state.editDaoId;

      if (this.state.editMode && this.state.editOppId) {
        // Mode édition : write sur l'enregistrement existant
        await this.orm.write("sgao.opportunite", [this.state.editOppId], vals);
        oppId = this.state.editOppId;
      } else {
        // Mode création
        const ids = await this.orm.create("sgao.opportunite", [vals]);
        oppId = ids[0];
      }

      // Récupérer ou créer le dossier DAO
      if (!daoId) {
        const daos = await this.orm.searchRead(
          "sgao.dossier.dao",
          [["opportunite_id", "=", oppId]],
          ["id"], { limit: 1 }
        );
        if (daos.length > 0) {
          daoId = daos[0].id;
        } else {
          const daoIds = await this.orm.create("sgao.dossier.dao", [{ opportunite_id: oppId }]);
          daoId = daoIds[0];
        }
      }

      // Uploader uniquement les nouvelles pièces (celles avec data = base64)
      const p = this.state.pieces;
      for (const key of ["rc", "cps"]) {
        if (p[key] && p[key].present && p[key].data) {
          const attId = await this.orm.create("ir.attachment", [{
            name:      p[key].filename || (key === "rc" ? "RC.pdf" : "CPS.pdf"),
            type:      "binary",
            datas:     p[key].data,
            mimetype:  "application/pdf",
            res_model: "sgao.dossier.dao",
            res_id:    daoId,
          }]);
          await this.orm.write("sgao.dossier.dao", [daoId], {
            attachment_ids: [[4, attId[0]]],
          });
        }
      }

      // Uploader les autres pièces dynamiques
      for (const piece of this.state.autresPieces) {
        if (piece.data) {
          const attId = await this.orm.create("ir.attachment", [{
            name:      piece.filename,
            type:      "binary",
            datas:     piece.data,
            mimetype:  "application/pdf",
            res_model: "sgao.dossier.dao",
            res_id:    daoId,
          }]);
          await this.orm.write("sgao.dossier.dao", [daoId], {
            attachment_ids: [[4, attId[0]]],
          });
        }
      }

      this.notification.add(
        this.state.editMode ? "Opportunité mise à jour ✓" : "Opportunité enregistrée et transmise ✓",
        { type: "success" }
      );

      // Import depuis veille IA : archiver la veille + l'opportunité créée
      const imp = this.props.importData;
      if (!this.state.editMode && imp && imp.id) {
        try {
          // Archiver la veille : disparaît de la liste Veille IA
          await this.orm.write("sgao.veille", [imp.id], {
            statut: "importe",
            opportunite_id: oppId,
            active: false,
          });
        } catch (e) { console.warn("Archivage veille:", e); }
        // L'opp créée depuis import reste visible (statut='nouveau') dans la liste Veilleur
        // jusqu'à ce qu'il l'initialise ou la rejette
      }

      if (this.props.onSaved) this.props.onSaved();
    } catch (e) {
      this.notification.add(
        "Erreur lors de l'enregistrement : " + (e.data?.message || e.message || ""),
        { type: "danger" }
      );
    } finally { this.state.saving = false; }
  }

  onPieceUpload(key, ev) {
    const file = ev.target.files && ev.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (e) => {
      // e.target.result = "data:<mime>;base64,<data>"
      const base64 = e.target.result.split(",")[1];
      Object.assign(this.state.pieces[key], {
        present: true,
        origine: "manuel",
        filename: file.name,
        data: base64,
      });
    };
    reader.readAsDataURL(file);
  }

  onAutrePieceUpload(ev) {
    const files = ev.target.files;
    if (!files || files.length === 0) return;
    for (const file of files) {
      const reader = new FileReader();
      reader.onload = (e) => {
        const base64 = e.target.result.split(",")[1];
        this.state.autresPieces.push({
          filename: file.name,
          data: base64,
        });
      };
      reader.readAsDataURL(file);
    }
  }

  removeAutrePiece(index) {
    this.state.autresPieces.splice(index, 1);
  }
}

/* ══════════════════════════════════════════════════════
   SOUS-COMPOSANT : Liste des opportunités
══════════════════════════════════════════════════════ */
export class VeilleurOppListe extends Component {
  static template = "sgao_frontend.VeilleurOppListe";

  setup() {
    this.orm = useService("orm");
    this.notification = useService("notification");
    this.state = useState({ opps: [], loading: false, showModal: false, toDelete: null, showRejetModal: false, oppARejeter: null, justifLines: [{ motif_key: '', commentaire: '' }], motifsVeilleur: [{ key: '', label: '-- Sélectionner un motif (optionnel) --' }] });
    onWillStart(() => this._load());
  }

  async _load() {
    this.state.loading = true;
    try {
      const opps = await this.orm.searchRead(
        "sgao.opportunite",
        [["active","=",true],["statut","=","nouveau"]],
        // [FIX] 'objet' et 'client' sont computed store=True → on les lit directement
        ["id","reference","code_affaire","name","client","source","date_remise",
         "jours_restants","has_rc","has_cps","statut","urgence","dao_ids","create_date","domaine"],
        { limit: 50, order: "create_date desc" }
      );
      const DOMAINE_LABEL = {
        hydraulique:'Hydraulique & Eau potable', assainissement:'Assainissement',
        infrastructure:'Infrastructure routière', batiment:'Bâtiment & Génie civil',
        environnement:'Environnement & Impact', geotechnique:'Géotechnique & Topographie',
        si:"Systèmes d'information", energie:'Énergie & Renouvelables',
        conseil:'Conseil & Management', autre:'Autre',
      };
      const STATUT_MAP = {
        nouveau:"Nouveau", initialise:"Initialisé",
        selectionne_etude:"Sélectionné Étude", affecte_ro:"Affecté pôle",
        affecte_cd:"Affecté division", affecte_evaluateur:"En analyse",
        a_valider:"À valider", a_valider_budget:"À valider (Budget)", validee:"Validé",
      };
      const CLS_MAP = {
        nouveau:"status-initialise", initialise:"status-initialise",
        selectionne_etude:"status-en-etude", validee:"status-validee",
      };
      // Priorité : nouveau en haut (action requise), ensuite le reste par date desc
      const PRIORITE = { nouveau: 0 };
      const mapped = opps.map((o) => ({
        ...o,
        objet: o.name || '',
        client: o.client || '',
        jours: o.jours_restants || 0,
        urgence_cls: urgCls(o.jours_restants || 0),
        statut_label: STATUT_MAP[o.statut] || o.statut,
        statut_cls: CLS_MAP[o.statut] || "status-initialise",
        domaine_label: o.domaine ? (DOMAINE_LABEL[o.domaine] || o.domaine) : "—",
      }));
      mapped.sort((a, b) => {
        const pa = PRIORITE[a.statut] ?? 2;
        const pb = PRIORITE[b.statut] ?? 2;
        if (pa !== pb) return pa - pb;
        // même groupe → plus récent d'abord
        return (b.create_date || '').localeCompare(a.create_date || '');
      });
      this.state.opps = mapped;
    } catch (e) { console.warn("Liste:", e); }
    finally { this.state.loading = false; }
  }

  async preselectionner(opp, ev) {
    ev.stopPropagation();
    try {
      // action_initialiser() : change statut + active=False côté Python
      await this.orm.call("sgao.opportunite", "action_initialiser", [[opp.id]]);
      this.notification.add("Opportunité transmise au Décisionnaire ✓", { type: "success" });
      await this._load();
    } catch (e) {
      this.notification.add("Erreur: " + (e.data?.message || e.message), { type: "danger" });
    }
  }

  async nonPreselectionner(opp, ev) {
    ev.stopPropagation();
    this.state.oppARejeter  = opp;
    this.state.justifLines  = [{ motif_key: '', commentaire: '' }];
    this.state.showRejetModal = true;
    await this._loadMotifsVeilleur();
  }

  fermerRejetModal() {
    this.state.showRejetModal = false;
    this.state.oppARejeter    = null;
    this.state.justifLines    = [{ motif_key: '', commentaire: '' }];
  }

  async _loadMotifsVeilleur() {
    if (this.state.motifsVeilleur.length > 1) return;
    const m = await this.orm.call("sgao.justification.helper", "get_motifs", ["veilleur"]);
    this.state.motifsVeilleur = [{ key: "", label: "-- Sélectionner un motif (optionnel) --" }, ...m];
  }

    onJustifSelectChangeVeilleur(idx, ev) {
    const key = ev.target.value || "";
    const lines = [...this.state.justifLines];
    if (key === "__libre__") {
      lines[idx] = { ...lines[idx], motif_key: "", motif_label: "", commentaire: lines[idx].commentaire || "", label_or_comment: "" };
    } else {
      const motifs = this.state.motifsVeilleur;
      const found = motifs.find(m => m.key === key);
      lines[idx] = { ...lines[idx], motif_key: key, motif_label: found ? found.label : "", commentaire: "", label_or_comment: found ? found.label : "" };
    }
    this.state.justifLines = lines;
  }

  onJustifInputVeilleur(idx, ev) {
    const val = ev.target.value || "";
    const motifs = this.state.motifsVeilleur;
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
  addJustifLineVeilleur() { this.state.justifLines = [...this.state.justifLines, { motif_key: "", commentaire: "", label_or_comment: "" }]; }
  removeJustifLineVeilleur(idx) { this.state.justifLines = this.state.justifLines.filter((_, i) => i !== idx); }
  onJustifMotifChangeVeilleur(idx, ev) {
    const key = ev.target.value || "";
    const lines = [...this.state.justifLines];
    lines[idx] = { ...lines[idx], motif_key: key };
    this.state.justifLines = lines;
  }
  onJustifCommentChangeVeilleur(idx, ev) {
    const lines = [...this.state.justifLines];
    lines[idx] = { ...lines[idx], commentaire: ev.target.value };
    this.state.justifLines = lines;
  }

  async confirmerRejet() {
    const opp = this.state.oppARejeter;
    if (!opp) return;
    const hasContent = this.state.justifLines.some(l => l.motif_key || (l.commentaire && l.commentaire.trim()) || (l.label_or_comment && l.label_or_comment.trim()));
    if (!hasContent) {
      this.notification.add("Veuillez saisir au moins une justification", { type: "warning" });
      return;
    }
    const lines = this.state.justifLines.filter(l => l.motif_key || (l.commentaire && l.commentaire.trim()) || (l.label_or_comment && l.label_or_comment.trim())).map(l => ({...l, commentaire: l.commentaire || l.label_or_comment || ""}));
    try {
      await this.orm.call("sgao.opportunite", "rejeter_veilleur_avec_justification",
        [[opp.id], lines]);
      this.notification.add("Opportunité rejetée ✓", { type: "success" });
      this.fermerRejetModal();
      await this._load();
    } catch (e) {
      this.notification.add("Erreur: " + (e.data?.message || e.message), { type: "danger" });
    }
  }

  openDetail(opp) { if (this.props.onOpenDetail) this.props.onOpenDetail(opp); }
  openModif(opp, ev) { ev.stopPropagation(); if (this.props.onEditOpp) this.props.onEditOpp(opp.id); }
  confirmerSuppression(opp, ev) { ev.stopPropagation(); this.state.toDelete = opp; this.state.showModal = true; }
  fermerModal() { this.state.showModal = false; this.state.toDelete = null; }
  goNouvelleOpp() { if (this.props.onNavigate) this.props.onNavigate("form"); }

  async supprimer() {
    if (!this.state.toDelete) return;
    // [FIX] Vérifier le statut avant suppression — protection côté JS en complément
    // du unlink() protégé côté Python dans opportunite.py
    const STATUTS_OK = ["nouveau", "initialise", "non_selectionne", "rejete", "rejete_budget"];
    if (!STATUTS_OK.includes(this.state.toDelete.statut)) {
      this.notification.add(
        "Impossible de supprimer une opportunité en cours de traitement (statut : " +
        (this.state.toDelete.statut || "inconnu") + ")",
        { type: "danger" }
      );
      this.fermerModal();
      return;
    }
    try {
      await this.orm.unlink("sgao.opportunite", [this.state.toDelete.id]);
      this.notification.add("Opportunité supprimée ✓", { type: "success" });
      this.fermerModal();
      await this._load();
    } catch (e) {
      this.notification.add(
        "Erreur : " + (e.data?.message || e.message || "Suppression impossible"),
        { type: "danger" }
      );
    }
  }
}

/* ══════════════════════════════════════════════════════
   SOUS-COMPOSANT : Détail opportunité
══════════════════════════════════════════════════════ */
export class VeilleurOppDetail extends Component {
  static template = "sgao_frontend.VeilleurOppDetail";

  setup() {
    this.orm = useService("orm");
    this.notification = useService("notification");
    this.state = useState({ opp: null, loading: true, showModal: false, showRejetModal: false, justifLines: [{ motif_key: '', commentaire: '' }], motifsVeilleur: [{ key: '', label: '-- Sélectionner un motif (optionnel) --' }] });
    onWillStart(() => this._load());
  }

  async _load() {
    const id = this.props.oppId;
    if (!id) { this.state.loading = false; return; }
    try {
      const [opp] = await this.orm.read(
        "sgao.opportunite", [id],
        // [FIX] 'objet' et 'client' sont computed store=True → on les lit directement
        ["id","reference","code_affaire","name","client","source","type_ao","domaine",
         "financement","pole_id","partenaires",
         "date_publication","date_remise","budget_estime","devise","caution_provisoire",
         "jours_restants","statut",
         // [GED] Champs Binary supprimés - documents chargés depuis sgao.dossier.dao
         "has_rc","has_cps","dao_ids",
         "commentaire","create_date"]
      );
      // [FIX] Mapper vers les alias utilisés dans le template
      opp.objet  = opp.name || '';
      opp.client = opp.client || '';
      const j = opp.jours_restants || 0;
      const STATUT_LABEL = { nouveau:"Nouveau", initialise:"Initialisé",
        non_selectionne:"Rejeté", selectionne_etude:"Sélectionné Étude",
        validee:"Validé", rejete:"Rejeté" };
      const STATUT_CLS = { initialise:"status-initialise",
        non_selectionne:"status-rejetee", selectionne_etude:"status-en-etude",
        validee:"status-validee", rejete:"status-rejetee" };
      // Charger les pièces DAO depuis la GED
      let daoAttachments = [];
      if (opp.dao_ids && opp.dao_ids.length > 0) {
        daoAttachments = await this.orm.searchRead(
          "ir.attachment",
          [["res_model","=","sgao.dossier.dao"],["res_id","in", opp.dao_ids]],
          ["id","name","mimetype","file_size"],
          { order: "name" }
        );
      }
      // [GED] Construire les objets par type depuis dao_attachments
      const TYPE_PREFIXES = {
        rc:    ['rc', 'reglement', 'règlement', 'consultation'],
        cps:   ['cps', 'prescriptions', 'special', 'cahier'],
      };
      function guessType(name) {
        const t = (name || '').toLowerCase();
        for (const [type, prefixes] of Object.entries(TYPE_PREFIXES)) {
          if (prefixes.some(p => t.includes(p))) return type;
        }
        return 'autre';
      }
      const byType = { rc: null, cps: null };
      for (const att of daoAttachments) {
        const type = guessType(att.name);
        if (type in byType && !byType[type]) byType[type] = att;
      }
      const otherAttachments = daoAttachments.filter(att => att.id !== byType.rc?.id && att.id !== byType.cps?.id);

      const DOMAINE_LABEL = {
        hydraulique:    "Hydraulique & Eau potable",
        assainissement: "Assainissement",
        infrastructure: "Infrastructure routière",
        batiment:       "Bâtiment & Génie civil",
        environnement:  "Environnement & Impact",
        geotechnique:   "Géotechnique & Topographie",
        si:             "Systèmes d'information",
        energie:        "Énergie & Renouvelables",
        conseil:        "Conseil & Management",
        autre:          "Autre",
      };
      this.state.opp = {
        ...opp,
        jours: j,
        urgence_cls: urgCls(j),
        budget_fmt: fmt(opp.budget_estime),
        statut_label: STATUT_LABEL[opp.statut] || opp.statut,
        statut_cls: STATUT_CLS[opp.statut] || "status-initialise",
        domaine_label: opp.domaine ? (DOMAINE_LABEL[opp.domaine] || opp.domaine) : "—",
        pole_nom: opp.pole_id ? opp.pole_id[1] : "—",
        caution_fmt: opp.caution_provisoire ? fmtDevise(opp.caution_provisoire, opp.devise || "MAD") : "Non exigée",
        date_pub_fmt: opp.date_publication ? opp.date_publication : "—",
        date_rem_fmt: opp.date_remise ? opp.date_remise : "—",
        date_creation_fmt: opp.create_date ? opp.create_date.split(" ")[0] : "—",
        dao_attachments: daoAttachments,
        dao_others: otherAttachments,
        // Accès rapide par type pour le template
        dao_rc:       byType.rc  ? byType.rc.id   : false,
        dao_rc_name:  byType.rc  ? byType.rc.name : false,
        dao_cps:      byType.cps ? byType.cps.id   : false,
        dao_cps_name: byType.cps ? byType.cps.name : false,
      };
    } catch (e) { console.warn("Detail:", e); }
    finally { this.state.loading = false; }
  }

  async preselectionner() {
    if (!this.state.opp) return;
    try {
      // action_initialiser() : change statut + active=False côté Python
      await this.orm.call("sgao.opportunite", "action_initialiser", [[this.state.opp.id]]);
      this.notification.add("Opportunité transmise au Décisionnaire ✓", { type: "success" });
      await this._load();
    } catch (e) {
      this.notification.add("Erreur: " + (e.data?.message || e.message), { type: "danger" });
    }
  }

  async nonPreselectionner() {
    this.state.justifLines    = [{ motif_key: '', commentaire: '' }];
    this.state.showRejetModal = true;
    await this._loadMotifsVeilleur();
  }

  fermerRejetModal() {
    this.state.showRejetModal = false;
    this.state.justifLines    = [{ motif_key: '', commentaire: '' }];
  }

  async _loadMotifsVeilleur() {
    if (this.state.motifsVeilleur.length > 1) return;
    const m = await this.orm.call("sgao.justification.helper", "get_motifs", ["veilleur"]);
    this.state.motifsVeilleur = [{ key: "", label: "-- Sélectionner un motif (optionnel) --" }, ...m];
  }

  onJustifSelectChangeVeilleur(idx, ev) {
    const key = ev.target.value || "";
    const lines = [...this.state.justifLines];
    if (key === "__libre__") {
      lines[idx] = { ...lines[idx], motif_key: "", motif_label: "", commentaire: lines[idx].commentaire || "", label_or_comment: "" };
    } else {
      const motifs = this.state.motifsVeilleur;
      const found = motifs.find(m => m.key === key);
      lines[idx] = { ...lines[idx], motif_key: key, motif_label: found ? found.label : "", commentaire: "", label_or_comment: found ? found.label : "" };
    }
    this.state.justifLines = lines;
  }

  onJustifInputVeilleur(idx, ev) {
    const val = ev.target.value || "";
    const motifs = this.state.motifsVeilleur;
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
  addJustifLineVeilleur() { this.state.justifLines = [...this.state.justifLines, { motif_key: "", commentaire: "", label_or_comment: "" }]; }
  removeJustifLineVeilleur(idx) { this.state.justifLines = this.state.justifLines.filter((_, i) => i !== idx); }
  onJustifMotifChangeVeilleur(idx, ev) {
    const key = ev.target.value || "";
    const lines = [...this.state.justifLines];
    lines[idx] = { ...lines[idx], motif_key: key };
    this.state.justifLines = lines;
  }
  onJustifCommentChangeVeilleur(idx, ev) {
    const lines = [...this.state.justifLines];
    lines[idx] = { ...lines[idx], commentaire: ev.target.value };
    this.state.justifLines = lines;
  }

  async confirmerRejet() {
    if (!this.state.opp) return;
    const hasContent = this.state.justifLines.some(l => l.motif_key || (l.commentaire && l.commentaire.trim()) || (l.label_or_comment && l.label_or_comment.trim()));
    if (!hasContent) {
      this.notification.add("Veuillez saisir au moins une justification", { type: "warning" });
      return;
    }
    const lines = this.state.justifLines.filter(l => l.motif_key || (l.commentaire && l.commentaire.trim()) || (l.label_or_comment && l.label_or_comment.trim())).map(l => ({...l, commentaire: l.commentaire || l.label_or_comment || ""}));
    try {
      await this.orm.call("sgao.opportunite", "rejeter_veilleur_avec_justification",
        [[this.state.opp.id], lines]);
      this.notification.add("Opportunité rejetée ✓", { type: "success" });
      if (this.props.onNavigate) this.props.onNavigate("liste");
    } catch (e) {
      this.notification.add("Erreur: " + (e.data?.message || e.message), { type: "danger" });
    }
  }

  retourListe()         { if (this.props.onNavigate) this.props.onNavigate("liste"); }
  modifierOpp()         { if (this.props.onEditOpp && this.state.opp) this.props.onEditOpp(this.state.opp.id); }
  confirmerSuppression(){ this.state.showModal = true; }
  fermerModal()         { this.state.showModal = false; }

  /**
   * [GED] Ouvre un attachment GED Odoo dans un nouvel onglet.
   * @param {number} attachmentId  - ID du ir.attachment
   * @param {string} fileName      - nom du fichier (pour le titre de l'onglet)
   */
  voirDocument(attachmentId, fileName) {
    if (!attachmentId) {
      this.notification.add("Document non disponible", { type: "warning" });
      return;
    }
    // URL native Odoo GED — supporte PDF, images, etc. avec prévisualisation
    const url = `/web/content/${attachmentId}?download=false`;
    window.open(url, "_blank");
  }

  /**
   * [GED] Télécharge un attachment GED Odoo.
   * @param {number} attachmentId  - ID du ir.attachment
   * @param {string} fileName      - nom du fichier
   */
  telechargerDocument(attachmentId, fileName) {
    if (!attachmentId) {
      this.notification.add("Document non disponible", { type: "warning" });
      return;
    }
    const url = `/web/content/${attachmentId}?download=true`;
    const a = document.createElement("a");
    a.href = url;
    a.download = fileName || "document.pdf";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }

  async supprimer() {
    if (!this.state.opp) return;
    // [FIX] Vérifier le statut — la suppression est bloquée côté Python aussi
    const STATUTS_OK = ["nouveau", "initialise", "non_selectionne", "rejete", "rejete_budget"];
    if (!STATUTS_OK.includes(this.state.opp.statut)) {
      this.notification.add(
        "Impossible de supprimer une opportunité en cours de traitement.",
        { type: "danger" }
      );
      this.fermerModal();
      return;
    }
    try {
      await this.orm.unlink("sgao.opportunite", [this.state.opp.id]);
      this.notification.add("Opportunité supprimée ✓", { type: "success" });
      if (this.props.onNavigate) this.props.onNavigate("liste");
    } catch (e) {
      this.notification.add(
        "Erreur : " + (e.data?.message || e.message || "Suppression impossible"),
        { type: "danger" }
      );
    }
  }
}

/* ══════════════════════════════════════════════════════
   SOUS-COMPOSANT : Tableau de bord Veilleur
══════════════════════════════════════════════════════ */
export class VeilleurOppDashboard extends Component {
  static template = "sgao_frontend.VeilleurOppDashboard";

  setup() {
    this.orm = useService("orm");
    this.notification = useService("notification");
    this.state = useState({
      loading: true,
      kpis: {
        totalVeille: 0,
        totalOpp: 0,
      },
      recentVeilles: [],
      recentOpps: [],
    });
    onWillStart(() => this._load());
  }

  async _load() {
    this.state.loading = true;
    try {
      // 1. Charger les veilles (active_test:false car sgao.veille a _active_name)
      // [FIX] Exclure aussi "supprime" pour cohérence avec la sidebar
      const veilles = await this.orm.searchRead(
        "sgao.veille",
        [["statut", "not in", ["ignore", "importe", "supprime"]]],
        ["id", "name", "objet_ao", "description", "source", "domaine", "score_pertinence", "budget_estime_float", "date_remise", "date_publication", "has_rc", "has_cps"],
        { order: "score_pertinence desc, id desc", context: { active_test: false } }
      );

      // 2. Charger les opportunités
      const opps = await this.orm.searchRead(
        "sgao.opportunite",
        [["statut","=","nouveau"]],
        ["id", "reference", "code_affaire", "name", "client", "statut", "date_remise", "jours_restants", "create_date"],
        { order: "date_create desc" }
      );

      // Calcul des KPIs
      const totalVeille = veilles.length;
      const totalOpp = opps.length;

      this.state.kpis = { totalVeille, totalOpp };

      // Top 4 opportunités détectées (Veille IA)
      this.state.recentVeilles = veilles.slice(0, 4).map(v => ({
        ...v,
        objet_ao: v.objet_ao || v.description || v.name,
        score: v.score_pertinence || 0,
        score_cls: scoreCls(v.score_pertinence || 0),
        budget_fmt: v.budget_estime_float > 0 ? fmt(v.budget_estime_float) : 'Non communiqué',
        jours: v.date_remise
          ? Math.ceil((new Date(v.date_remise) - new Date()) / 86400000)
          : "—",
      }));

      // Top 4 opportunités enregistrées
      const STATUT_MAP = {
        nouveau: "Nouveau",
        initialise: "Initialisé",
        non_selectionne: "Rejeté",
        selectionne_etude: "Initialisé",
        affecte_ro: "Affecté pôle",
        affecte_cd: "Affecté division",
        affecte_evaluateur: "En analyse",
        a_valider: "À valider",
        validee: "Validé",
        rejete: "Rejeté",
      };
      const CLS_MAP = {
        nouveau: "status-initialise",
        initialise: "status-initialise",
        non_selectionne: "status-rejetee",
        selectionne_etude: "status-validee",
        validee: "status-validee",
        rejete: "status-rejetee",
      };

      this.state.recentOpps = opps.slice(0, 4).map(o => ({
        ...o,
        objet: o.name || '',
        client: o.client || '',
        jours: o.jours_restants || 0,
        urgence_cls: urgCls(o.jours_restants || 0),
        statut_label: STATUT_MAP[o.statut] || o.statut,
        statut_cls: CLS_MAP[o.statut] || "status-initialise",
      }));

    } catch (e) {
      console.warn("Dashboard Veilleur load:", e);
    } finally {
      this.state.loading = false;
    }
  }

  async importVeille(v, ev) {
    if (ev) ev.stopPropagation();
    if (this.props.onImport) this.props.onImport(v);
  }

  async supprimerVeille(v, ev) {
    if (ev) ev.stopPropagation();
    await this.orm.write("sgao.veille", [v.id], { statut: "supprime" });
    await this._load();
  }

  openDetail(opp) {
    if (this.props.onOpenDetail) this.props.onOpenDetail(opp);
  }
}

/* ══════════════════════════════════════════════════════
   COMPOSANT RACINE — SgaoVeilleurOpp
   Enregistré comme action client Odoo 19
══════════════════════════════════════════════════════ */
export class SgaoVeilleurOpp extends Component {
  static template = "sgao_frontend.SgaoVeilleurOpp";
  static components = { VeilleurOppDashboard, VeilleurOppVeille, VeilleurOppForm, VeilleurOppListe, VeilleurOppDetail };

  setup() {
    this.orm = useService("orm");
    this.state = useState({
      userName: session.name || "Veilleur Opportunité",
      screen: "dashboard",
      nbVeille: 0,
      nbOpp: 0,
      importData: null,
      detailOppId: null,
      editOppId: null,
    });
    onWillStart(() => this._loadKpi());
  }

  async _loadKpi() {
    try {
      const [nv, no] = await Promise.all([
        // [FIX] Compter uniquement les veilles non traitées (exclure ignore, supprime ET importe)
        this.orm.searchCount("sgao.veille", [["statut", "not in", ["ignore", "supprime", "importe"]]], { context: { active_test: false } }),
        // [FIX] Compter uniquement les opportunités en attente d'action veilleur (statut = nouveau)
        this.orm.searchCount("sgao.opportunite", [["active","=",true],["statut","=","nouveau"]]),
      ]);
      this.state.nbVeille = nv;
      this.state.nbOpp = no;
    } catch (e) { /* silencieux */ }
  }

  navigate(screen) {
    this.state.screen = screen;
    if (screen !== "detail") this.state.detailOppId = null;
    if (screen !== "form")   { this.state.importData = null; this.state.editOppId = null; }
    this._loadKpi();
  }

  onImportVeille(veille) {
    this.state.importData = veille;
    this.state.editOppId = null;
    this.state.screen = "form";
  }

  onEditOpp(oppId) {
    this.state.editOppId = oppId;
    this.state.importData = null;
    this.state.screen = "form";
  }

  onOpenDetail(opp) {
    this.state.detailOppId = opp.id;
    this.state.screen = "detail";
  }

  onFormSaved() {
    this.state.screen = "liste";
    this.state.importData = null;
    this.state.editOppId = null;
    this._loadKpi();
  }
}

registry.category("actions").add("sgao_veilleur_opp_view", SgaoVeilleurOpp, { force: true });