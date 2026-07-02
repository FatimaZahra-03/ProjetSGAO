/** @odoo-module **/
/**
 * SGAO — sgao_utils.js
 * Module utilitaire partagé — évite la duplication des helpers dans
 * SgaoDecisionnaire, SgaoCoordinateur, SgaoResponsable, SgaoEvaluateur,
 * SgaoVeilleurOpp et SgaoActeurs.
 *
 * [FIX] Centralise : labels statuts, classes CSS urgence/budget/statut,
 * formatage montants, formatage dates.
 */

// ── Formatage montants ──────────────────────────────────────────────
// fmt(v) — retourne le montant formaté SANS devise (pour les cas où
// la devise est affichée séparément ou inconnue)
export function fmt(v) {
    if (!v && v !== 0) return "—";
    if (v >= 1000000) return (v / 1000000).toFixed(2).replace(/\.?0+$/, '') + "M";
    if (v >= 1000)    return (v / 1000).toFixed(0) + "K";
    return new Intl.NumberFormat("fr-FR").format(v);
}

// fmtDevise(v, devise) — retourne le montant formaté AVEC sa devise
// Ex: fmtDevise(778800, 'MAD') → '778 800 MAD'
//     fmtDevise(50000, 'EUR')  → '50 000 EUR'
export function fmtDevise(v, devise) {
    if (!v && v !== 0) return "—";
    const d = devise || "MAD";
    const num = new Intl.NumberFormat("fr-FR").format(Math.round(v));
    return `${num} ${d}`;
}

// fmtDeviseCourt(v, devise) — version compacte pour badges/pills
// Ex: fmtDeviseCourt(778800, 'MAD') → '778,8K MAD'
//     fmtDeviseCourt(2500000, 'EUR') → '2,5M EUR'
export function fmtDeviseCourt(v, devise) {
    if (!v && v !== 0) return "—";
    const d = devise || "MAD";
    let num;
    if (v >= 1000000) num = (v / 1000000).toFixed(1).replace(/\.?0+$/, '') + "M";
    else if (v >= 1000) num = (v / 1000).toFixed(0) + "K";
    else num = String(Math.round(v));
    return `${num} ${d}`;
}

// ── Formatage dates ─────────────────────────────────────────────────
export function fmtDate(d) {
    if (!d) return "—";
    try { return new Date(d).toLocaleDateString("fr-FR"); }
    catch (e) { return d; }
}

// ── Initiales utilisateur ───────────────────────────────────────────
export function initiales(name) {
    if (!name) return "?";
    const parts = name.trim().split(/\s+/);
    return parts.length >= 2
        ? (parts[0][0] + parts[1][0]).toUpperCase()
        : parts[0].slice(0, 2).toUpperCase();
}

// ── Classes CSS urgence (jours restants) ────────────────────────────
export function urgCls(j) {
    if (j === null || j === undefined) return "sgao-dl-ok";
    return j < 0 ? "sgao-dl-urg" : j <= 7 ? "sgao-dl-urg" : j <= 14 ? "sgao-dl-warn" : "sgao-dl-ok";
}

// ── Classes CSS urgence pill ────────────────────────────────────────
export function urgPillCls(j) {
    if (!j && j !== 0) return "sgao-pill-gray";
    return j <= 7 ? "sgao-pill-red" : j <= 14 ? "sgao-pill-orange" : "sgao-pill-green";
}

// ── Classes CSS budget pill ─────────────────────────────────────────
export function budgetPillCls(b) {
    return b >= 5000000 ? "sgao-pill-red" : b >= 2000000 ? "sgao-pill-orange" : "sgao-pill-blue";
}

// ── Score veille ────────────────────────────────────────────────────
export function scoreCls(s) {
    return s >= 80 ? "score-hi" : s >= 60 ? "score-med" : "score-lo";
}

export const STATUT_LABELS = {
    nouveau:            "Nouveau",
    initialise:         "Initialisé",
    non_selectionne:    "Rejeté",
    selectionne_etude:  "Sélectionné Étude",
    affecte_ro:         "Affecté Pôle",
    affecte_cd:         "Affecté Division",
    affecte_evaluateur: "En analyse",
    a_valider:          "À valider RO",
    a_valider_budget:   "Validation Budget",
    validee:            "Validée — GO",
    rejete:             "Rejetée — NOT GO",
    rejete_budget:      "Rejeté (Budget)",
    en_preparation:     "En préparation",
    soumise:            "Soumise",
};

export function statutLabel(s) {
    return STATUT_LABELS[s] || s;
}

// ── Classes CSS statut ──────────────────────────────────────────────
export function statutCls(s) {
    if (["validee", "soumise"].includes(s))                           return "status-validee";
    if (["initialise", "affecte_ro"].includes(s))                 return "status-initialise";
    if (["selectionne_etude","affecte_cd","affecte_evaluateur",
         "a_valider","a_valider_budget","en_preparation"].includes(s)) return "status-en-etude";
    if (["rejete","rejete_budget","non_selectionne"].includes(s))      return "status-rejetee";
    return "status-initialise";
}

// ── Classes CSS statut pill (variante compacte) ─────────────────────
export function statutPillCls(s) {
    if (["validee","soumise"].includes(s))       return "sgao-pill-green";
    if (s === "affecte_evaluateur")              return "sgao-pill-orange";
    if (["affecte_cd","selectionne_etude"].includes(s)) return "sgao-pill-blue";
    if (["rejete","rejete_budget"].includes(s))  return "sgao-pill-red";
    return "sgao-pill-blue";
}

// ── Labels sources ──────────────────────────────────────────────────
export const SOURCE_LABELS = {
    maroc_business:  "Maroc Business",
    portail_ao:      "Portail AO",
    banque_mondiale: "Banque Mondiale",
    bad:             "BAD",
    berd:            "BERD",
    pnud:            "PNUD",
    ue:              "Union Européenne",
    autre:           "Autre",
};

// ── Labels domaines ─────────────────────────────────────────────────
export const DOMAINE_LABELS = {
    hydraulique:    "Hydraulique & Eau potable",
    assainissement: "Assainissement",
    infrastructure: "Infrastructure routière",
    batiment:       "Bâtiment & Génie civil",
    environnement:  "Environnement & Impact",
    geotechnique:   "Géotechnique",
    si:             "Systèmes d'information",
    energie:        "Énergie",
    conseil:        "Conseil",
    autre:          "Autre",
};

// ── Labels types AO ─────────────────────────────────────────────────
export const TYPE_AO_LABELS = {
    ao_ouvert:             "AO Ouvert",
    ao_restreint:          "AO Restreint",
    consultation_directe:  "Consultation Directe",
    consultation_restreinte: "Consultation Restreinte",
    ami:                   "AMI",
    demande_proposition:   "DP",
    demande_qualification: "DQ",
    gre_a_gre:             "Gré à gré",
    autre_type:            "Autre",
};

// ── Enrichissement standard d'une opportunité pour l'affichage ──────
export function enrichOpp(o) {
    const j = o.jours_restants || 0;
    return Object.assign({}, o, {
        jours:         j,
        urgence_cls:   urgCls(j),
        urgence_pill:  urgPillCls(j),
        budget_fmt:    fmt(o.budget_estime),
        budget_cls:    budgetPillCls(o.budget_estime),
        statut_label:  statutLabel(o.statut),
        statut_cls:    statutCls(o.statut),
        statut_pill:   statutPillCls(o.statut),
        source_label:  SOURCE_LABELS[o.source]  || o.source  || "—",
        domaine_label: DOMAINE_LABELS[o.domaine] || o.domaine || "—",
        type_label:    TYPE_AO_LABELS[o.type_ao] || o.type_ao || "—",
        pole_nom:      o.pole_id        ? o.pole_id[1]        : "—",
        eval_nom:      o.evaluateur_id  ? o.evaluateur_id[1]  : "—",
        coord_nom:     o.coordinateur_id? o.coordinateur_id[1]: "—",
    });
}