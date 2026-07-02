/** @odoo-module **/
import { Component, useState, onMounted, useRef } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { registry } from "@web/core/registry";
import { markup } from "@odoo/owl";

const QUICK_QUESTIONS = [
  "Quelles sont les opportunités d'assainissement ?",
  "Montre-moi les exigences du RC pour cette offre.",
  "Existe-t-il des fiches d'analyse pour le pôle Bâtiment ?",
  "Quels sont les risques principaux du dossier lié ?",
  "Cherche les opportunités avec un budget > 5 millions.",
  "Date limite de remise et caution ?",
];

function formatTime() {
  const d = new Date();
  const h = String(d.getHours()).padStart(2, '0');
  const m = String(d.getMinutes()).padStart(2, '0');
  return `${h}:${m}`;
}

// Helper pour formater le texte Markdown simple en HTML safe
function formatAnswer(raw) {
  if (!raw) return "";
  
  // Remplacements basiques de sécurité HTML
  let formatted = raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
    
  // Formatage du gras
  formatted = formatted.replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>");
  
  // Formatage des codes en ligne
  formatted = formatted.replace(/`(.*?)`/g, "<code>$1</code>");
  
  // Formatage des listes à puces
  const lines = formatted.split("\n");
  let inList = false;
  const processedLines = [];
  
  for (let line of lines) {
    if (line.trim().startsWith("• ") || line.trim().startsWith("- ")) {
      const content = line.trim().substring(2);
      if (!inList) {
        processedLines.push("<ul>");
        inList = true;
      }
      processedLines.push(`<li>${content}</li>`);
    } else {
      if (inList) {
        processedLines.push("</ul>");
        inList = false;
      }
      processedLines.push(line);
    }
  }
  if (inList) {
    processedLines.push("</ul>");
  }
  
  return processedLines.join("<br/>");
}

class SgaoChatbot extends Component {
  static template = "sgao_frontend.SgaoChatbot";

  setup() {
    this.orm          = useService("orm");
    this.action       = useService("action");
    this.msgContainer = useRef("msgContainer");
    this.state = useState({
      opps: [], oppId: null, question: "",
      messages: [], loading: false,
      quickQuestions: QUICK_QUESTIONS,
      activeTool: "",
    });
    onMounted(() => this._load());
  }

  async _load() {
    try {
      const opps = await this.orm.searchRead(
        "sgao.opportunite",
        [["statut","not in",["initialise","non_selectionne"]]],
        ["id","reference","objet","code_affaire"],
        { limit: 50, order: "date_create desc" }
      );
      this.state.opps = opps;
      
      // Message de bienvenue initial
      this.state.messages = [{
        role: "bot",
        html: markup(`Bonjour 👋<br/><br/>Je suis votre assistant IA SGAO. Je dispose d'outils intelligents pour interroger directement la base de données (opportunités, risques, fiches d'analyse) et faire du RAG hybride sur les documents DAO.<br/><br/><em>Comment puis-je vous aider aujourd'hui ?</em>`),
        time: formatTime(),
        source: "Système",
        tools: []
      }];
      
      if (opps.length > 0) {
        this.state.oppId = opps[0].id;
      }
    } catch(e) { console.warn("Chatbot load error:", e); }
  }

  onSelectOpp(ev) {
    this.state.oppId = parseInt(ev.target.value) || null;
    this.clearHistory();
  }
  
  onInput(ev) {
    this.state.question = ev.target.value;
  }
  
  onKeydown(ev) {
    if (ev.key === "Enter" && !ev.shiftKey) {
      ev.preventDefault();
      this.sendCurrent();
    }
  }

  clearHistory() {
    this.state.messages = [];
    this.state.question = "";
    this.state.messages = [{
      role: "bot",
      html: markup(`Historique effacé. Je suis prêt à répondre à vos nouvelles questions.<br/><br/><em>Sélectionnez une opportunité ou posez-moi une question globale.</em>`),
      time: formatTime(),
      source: "Système",
      tools: []
    }];
  }

  async sendQuestion(q) {
    this.state.question = q;
    await this.sendCurrent();
  }

  _buildHistory() {
    return this.state.messages
      .filter(m => m.content)
      .map(m => ({
        role: m.role === "user" ? "user" : "assistant",
        content: m.content,
      }));
  }

  async sendCurrent() {
    const q = this.state.question.trim();
    if (!q || this.state.loading) return;

    const userTime = formatTime();
    this.state.messages = [...this.state.messages, {
      role: "user",
      content: q,
      time: userTime
    }];
    
    this.state.question = "";
    this.state.loading  = true;
    this.state.activeTool = "";
    this._scrollToBottom();

    // Détecter les questions de recherche pour afficher un indicateur dynamique d'outil
    const qLower = q.toLowerCase();
    if (qLower.includes("cherche") || qLower.includes("trouve") || qLower.includes("opportunité") || qLower.includes("budget")) {
      this.state.activeTool = "search_opportunities";
    } else if (qLower.includes("fiche") || qLower.includes("analyse") || qLower.includes("évaluation")) {
      this.state.activeTool = "get_fiche_analyse_details";
    } else if (qLower.includes("risque")) {
      this.state.activeTool = "get_opportunity_risks";
    } else if (this.state.oppId) {
      this.state.activeTool = "RAG documents DAO";
    }

    try {
      const history = this._buildHistory();

      const res = await fetch("/sgao/chat/query", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          jsonrpc: "2.0",
          method: "call",
          id: 1,
          params: {
            opp_id:   this.state.oppId,
            question: q,
            history:  history,
          },
        }),
      });

      const data   = await res.json();
      const result = data?.result;

      if (!result) {
        throw new Error("Réponse vide ou invalide du serveur.");
      }

      if (result.status === "error") {
        const errHtml = markup(`<em style="color:#C62828">Erreur : ${result.message || "inconnue"}</em>`);
        this.state.messages = [...this.state.messages, {
          role: "bot",
          html: errHtml,
          time: formatTime(),
          source: "Erreur"
        }];
        return;
      }

      const answer = result.answer || "Aucune réponse obtenue.";
      const html = markup(formatAnswer(answer));

      this.state.messages = [
        ...this.state.messages,
        {
          role: "bot",
          content: answer,
          html: html,
          source: result.source === "gemini" ? "Gemini RAG" : (result.source === "openai" ? "OpenAI RAG" : result.source),
          tools: result.tools_used || [],
          time: formatTime()
        },
      ];

    } catch(e) {
      console.error("Chatbot sendCurrent error:", e);
      const errHtml = markup("<em style='color:#C62828'>Erreur de communication avec le serveur Odoo.</em>");
      this.state.messages = [...this.state.messages, {
        role: "bot",
        html: errHtml,
        time: formatTime(),
        source: "Réseau"
      }];
    } finally {
      this.state.loading = false;
      this.state.activeTool = "";
      this._scrollToBottom();
    }
  }

  _scrollToBottom() {
    setTimeout(() => {
      const el = this.msgContainer.el;
      if (el) el.scrollTop = el.scrollHeight;
    }, 50);
  }

  goBack() {
    this.action.doAction({
      type: "ir.actions.act_window",
      res_model: "sgao.opportunite",
      view_mode: "list,form",
      views: [[false, "list"], [false, "form"]],
    });
  }
}

// Enregistrement Odoo 19 — action client
registry.category("actions").add("sgao_chatbot_view", SgaoChatbot);