/** @odoo-module **/
import { fmt, urgCls, fmtDate, statutLabel, statutPillCls, fmtDevise, fmtDeviseCourt} from "./sgao_utils";
/**
 * SGAO — SgaoCadreAdmin (Cadre Administratif)
 * Composant OWL — 2 écrans :
 *   - CaEcranListe      : Liste des opportunités validées à traiter
 *   - CaEcranDetail     : Détail + actions (Passer en préparation / Marquer soumise)
 *   - SgaoCadreAdmin    : Composant racine
 *
 * Le Cadre Administratif gère la phase finale du workflow :
 *   validee → en_preparation → soumise
 */

import { Component, useState, onWillStart } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { registry } from "@web/core/registry";
import { session } from "@web/session";

/* ══════════════════════════════════════════════════════
   ÉCRAN 1 — Liste des opportunités à traiter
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

export class CaEcranListe extends Component {
    static template = "sgao_frontend.CaEcranListe";

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
      userName: session.name || "Cadre Administratif",
            opps: [],
            loading: true,
            filtreStatut: "",
            filtreSearch: "",
            kpi: { validees: 0, enPreparation: 0, soumises: 0 },
        });
        onWillStart(() => this._load());
    }

    async _load() {
        this.state.loading = true;
        try {
            const opps = await this.orm.searchRead(
                "sgao.opportunite",
                [["statut", "in", ["validee", "en_preparation", "soumise"]]],
                ["id", "reference", "objet", "client", "domaine", "budget_estime","devise",
                 "date_remise", "jours_restants", "statut", "pole_id", "code_affaire"],
                { limit: 100, order: "date_remise asc" }
            );
            this.state.opps = opps.map(o => ({
                ...o,
                titre: o.objet || "—",
                budget_fmt: fmt(o.budget_estime),
                jours: o.jours_restants || 0,
                dl_cls: urgCls(o.jours_restants || 0),
                date_remise_fmt: fmtDate(o.date_remise),
                statut_label: statutLabel(o.statut),
                statut_cls: statutPillCls(o.statut),
                pole_name: o.pole_id ? o.pole_id[1] : "—",
            }));
            this.state.kpi.validees      = opps.filter(o => o.statut === "validee").length;
            this.state.kpi.enPreparation = opps.filter(o => o.statut === "en_preparation").length;
            this.state.kpi.soumises      = opps.filter(o => o.statut === "soumise").length;
        } catch (e) {
            console.warn("CaEcranListe._load:", e);
            this.notification.add("Erreur lors du chargement des opportunités", { type: "danger" });
        }
        this.state.loading = false;
    }

    get oppsFiltrees() {
        let list = this.state.opps;
        if (this.state.filtreStatut) {
            list = list.filter(o => o.statut === this.state.filtreStatut);
        }
        if (this.state.filtreSearch) {
            const q = this.state.filtreSearch.toLowerCase();
            list = list.filter(o =>
                (o.objet || "").toLowerCase().includes(q) ||
                (o.reference || "").toLowerCase().includes(q) ||
                (o.client || "").toLowerCase().includes(q) ||
                (o.code_affaire || "").toLowerCase().includes(q)
            );
        }
        return list;
    }

    setFiltre(s) { this.state.filtreStatut = s; }
    setSearch(ev) { this.state.filtreSearch = ev.target.value; }
    ouvrirDetail(oppId) { this.props.onOpenDetail(oppId); }
}
CaEcranListe.props = { onOpenDetail: Function };


/* ══════════════════════════════════════════════════════
   ÉCRAN 2 — Détail + Actions Cadre Admin
══════════════════════════════════════════════════════ */
export class CaEcranDetail extends Component {
    static template = "sgao_frontend.CaEcranDetail";

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
            opp: null,
            loading: true,
            actionLoading: false,
        });
        onWillStart(() => this._load());
    }

    async _load() {
        this.state.loading = true;
        try {
            const res = await this.orm.searchRead(
                "sgao.opportunite",
                [["id", "=", this.props.oppId]],
                ["id", "reference", "objet", "client", "domaine", "budget_estime","devise",
                 "date_remise", "jours_restants", "statut", "pole_id", "code_affaire",
                 "responsable_offre_id", "evaluateur_id", "commentaire",
                 "fiche_signee_cd", "fiche_signee_date", "caution_provisoire","has_rc","has_cps",
                 "date_publication"]
            );
            if (res.length > 0) {
                const o = res[0];
                this.state.opp = {
                    ...o,
                    titre: o.objet || "—",
                    budget_fmt: fmt(o.budget_estime),
                    caution_fmt: o.caution_provisoire ? fmtDevise(o.caution_provisoire, o.devise) : "Non exigée",
                    date_remise_fmt: fmtDate(o.date_remise),
                    date_rem_fmt: o.date_remise ? fmtDate(o.date_remise) : "—",
                    date_pub_fmt: o.date_publication ? fmtDate(o.date_publication) : "—",
                    jours: o.jours_restants || 0,
                    urgence_cls: urgCls(o.jours_restants || 0),
                    statut_label: statutLabel(o.statut),
                    statut_cls: statutPillCls(o.statut),
                    pole_name: o.pole_id ? o.pole_id[1] : "—",
                    responsable_name: o.responsable_offre_id ? o.responsable_offre_id[1] : "—",
                    evaluateur_name: o.evaluateur_id ? o.evaluateur_id[1] : "—",
                };
            }
        } catch (e) {
            console.warn("CaEcranDetail._load:", e);
        }

            // [GED] Charger les pièces DAO
            try {
                const daoAtts = await this._loadDaoAttachments(this.props.oppId);
                Object.assign(this.state.opp, buildDaoByType(daoAtts));
            } catch(e) {}
        this.state.loading = false;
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

    async passerEnPreparation() {
        if (!this.state.opp || this.state.actionLoading) return;
        this.state.actionLoading = true;
        try {
            await this.orm.call("sgao.opportunite", "action_passer_en_preparation", [[this.state.opp.id]]);
            this.notification.add("Opportunité prise en charge — En préparation", { type: "success" });
            await this._load();
        } catch (e) {
            this.notification.add(e.data?.message || "Erreur lors du passage en préparation", { type: "danger" });
        }
        this.state.actionLoading = false;
    }

    async marquerSoumise() {
        if (!this.state.opp || this.state.actionLoading) return;
        this.state.actionLoading = true;
        try {
            await this.orm.call("sgao.opportunite", "action_marquer_soumise", [[this.state.opp.id]]);
            this.notification.add("Dossier marqué comme soumis ✓", { type: "success" });
            await this._load();
        } catch (e) {
            this.notification.add(e.data?.message || "Erreur lors du marquage soumis", { type: "danger" });
        }
        this.state.actionLoading = false;
    }

    retour() { this.props.onBack(); }
}
CaEcranDetail.props = { oppId: Number, onBack: Function };


/* ══════════════════════════════════════════════════════
   RACINE — SgaoCadreAdmin
══════════════════════════════════════════════════════ */
export class SgaoCadreAdmin extends Component {
    static template = "sgao_frontend.SgaoCadreAdmin";

    setup() {
        this.state = useState({
      userName: session.name || "Cadre Administratif",
            ecran: "liste",
            selectedOppId: null,
        });
    }

    navigate(ecran) { this.state.ecran = ecran; }
    openDetail(oppId) { this.state.selectedOppId = oppId; this.state.ecran = "detail"; }
    backToListe() { this.state.ecran = "liste"; this.state.selectedOppId = null; }
}
SgaoCadreAdmin.components = { CaEcranListe, CaEcranDetail };

registry.category("actions").add("sgao_cadre_admin_view", SgaoCadreAdmin);