/** @odoo-module **/
import { Component, useState, onMounted } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { registry } from "@web/core/registry";

const SOURCE_LABELS = {
  portail_ao:     "Portail AO",
  maroc_business: "Maroc Business",
  autre:          "Autre",
};

const FILTERS = [
  { key: "all",      label: "Toutes"      },
  { key: "nouveau",  label: "Nouvelles"   },
  { key: "analyse",  label: "Analysées"   },
  { key: "importe",  label: "Importées"   },
  { key: "score_80", label: "Score ≥ 80%" },
  { key: "docs",     label: "Avec RC/CPS" },
];

class SgaoVeille extends Component {
  static template = "sgao_frontend.SgaoVeille";

  setup() {
    this.orm          = useService("orm");
    this.action       = useService("action");
    this.notification = useService("notification");
    this.state = useState({
      veilles:      [],
      filters:      FILTERS,
      activeFilter: "nouveau",
      message:      "",
      messageType:  "ok",   // "ok" | "error"
      loading:      false,
    });
    onMounted(() => this._load());
  }

  // ─── Chargement depuis la base Odoo ──────────────────────────────

  async _load() {
    try {
      const records = await this.orm.searchRead(
        "sgao.veille",
        this._buildDomain(),
        [
          "id", "name", "objet_ao", "source", "domaine", "client",
          "score_pertinence", "budget_estime_float",
          "date_remise", "statut", "has_rc", "has_cps", "opportunite_id",
          "date_publication",
        ],
        { limit: 10, order: "date_publication desc, id desc" }
      );
      this.state.veilles = records.map(v => ({
        ...v,
        source_label: SOURCE_LABELS[v.source] || v.source,
        score:        v.score_pertinence || 0,
        date_remise:  v.date_remise   || "—",
        date_pub:     v.date_publication || "—",
      }));
    } catch (e) {
      console.error("Veille _load:", e);
    }
  }

  _buildDomain() {
    const f = this.state.activeFilter;
    if (f === "all")      return [["statut", "!=", "ignore"]];
    if (f === "score_80") return [["statut", "!=", "ignore"], ["score_pertinence", ">=", 80]];
    if (f === "docs")     return [["statut", "!=", "ignore"], "|", ["has_rc", "=", true], ["has_cps", "=", true]];
    return [["statut", "=", f]];
  }

  setFilter(key) {
    this.state.activeFilter = key;
    this._load();
  }

  // ─── Actualisation depuis le portail ─────────────────────────────

  async actualiserVeille() {
    this.state.loading     = true;
    this.state.message     = "";
    this.state.messageType = "ok";
    try {
      const res = await fetch("/sgao/veille/sync", {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          jsonrpc: "2.0",
          method:  "call",
          id:      1,
          params:  { sources: ["portail_ao"] },
        }),
      });
      const data   = await res.json();
      const result = data?.result || {};
      if (result.status === "ok") {
        this.state.message     = `Actualisation terminée — ${result.created || 0} nouvelle(s) opportunité(s) détectée(s)`;
        this.state.messageType = "ok";
      } else {
        this.state.message     = `Erreur : ${result.message || "inconnue"}`;
        this.state.messageType = "error";
      }
      await this._load();
    } catch (e) {
      this.state.message     = "Erreur de connexion lors de l'actualisation.";
      this.state.messageType = "error";
      console.error("Veille actualiser:", e);
    } finally {
      this.state.loading = false;
    }
  }

  // ─── Actions sur les cartes ───────────────────────────────────────

  async importVeille(v) {
    try {
      const res = await fetch(`/sgao/veille/${v.id}/import`, {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body:    JSON.stringify({ jsonrpc: "2.0", method: "call", id: 1, params: {} }),
      });
      const data = await res.json();
      if (data?.result?.status === "ok") {
        this.notification.add(
          `Opportunité ${data.result.reference} créée`,
          { type: "success" }
        );
        await this._load();
      } else {
        this.notification.add(data?.result?.message || "Erreur import", { type: "danger" });
      }
    } catch (e) {
      this.notification.add("Erreur lors de l'import", { type: "danger" });
    }
  }

  async ignoreVeille(v) {
    await this.orm.write("sgao.veille", [v.id], { statut: "ignore" });
    await this._load();
  }

  openDetail(v) {
    this.action.doAction({
      type:      "ir.actions.act_window",
      res_model: "sgao.veille",
      view_mode: "form",
      res_id:    v.id,
      views:     [[false, "form"]],
    });
  }

  goBack() {
    this.action.doAction({
      type:      "ir.actions.act_window",
      res_model: "sgao.opportunite",
      view_mode: "list,form",
      views:     [[false, "list"], [false, "form"]],
    });
  }
}

registry.category("actions").add("sgao_veille_view", SgaoVeille);