import logging
from odoo import models, api, _

_logger = logging.getLogger('sgao.opportunite.workflow')

# XML-IDs des templates mail définis dans data/mail_templates.xml
TPL_RESPONSABLE   = 'sgao_opportunite.mail_tpl_affectation_responsable'
TPL_COORDINATEUR  = 'sgao_opportunite.mail_tpl_affectation_coordinateur'
TPL_EVALUATEUR    = 'sgao_opportunite.mail_tpl_affectation_evaluateur'
TPL_BUDGET        = 'sgao_opportunite.mail_tpl_validation_budget'
TPL_DECISION      = 'sgao_opportunite.mail_tpl_decision_finale'


class SgaoOpportuniteWorkflow(models.Model):
    """
    Extension de sgao.opportunite — couche notifications email.
    Surcharge les actions de workflow pour envoyer les emails
    aux bons destinataires à chaque transition d'état.
    Les templates sont définis dans data/mail_templates.xml.
    """
    _inherit = 'sgao.opportunite'

    def _send_notification(self, template_xml_id):
        """Envoie l'email du template si les champs requis sont renseignés."""
        self.ensure_one()
        try:
            template = self.env.ref(template_xml_id, raise_if_not_found=False)
            if template:
                template.send_mail(self.id, force_send=True)
                _logger.info(
                    'SGAO Notif: template %s envoyé pour opp %s',
                    template_xml_id, self.reference
                )
        except Exception as e:
            _logger.warning(
                'SGAO Notif: échec envoi %s pour opp %s : %s',
                template_xml_id, self.reference, e
            )

    # ── Surcharge action_affecter_pole → notifie le Responsable Opp ──
    def action_affecter_pole(self):
        res = super().action_affecter_pole()
        if self.responsable_offre_id and self.responsable_offre_id.email:
            self._send_notification(TPL_RESPONSABLE)
        return res

    # ── Surcharge action_affecter_direct_evaluateur → notifie l'Évaluateur ─
    def action_affecter_direct_evaluateur(self, evaluateur_id=None, instructions=None, pole_id=None):
        res = super().action_affecter_direct_evaluateur(
            evaluateur_id=evaluateur_id,
            instructions=instructions,
            pole_id=pole_id,
        )
        if self.evaluateur_id and self.evaluateur_id.email:
            self._send_notification(TPL_EVALUATEUR)
        return res

    # ── Surcharge action_affecter_division → notifie le Coordinateur ──
    # [v3] Ajout de division_principale_id pour supporter la division principale
    def action_affecter_division(self, division_ids=None, division_principale_id=None,
                                  coordinateur_id=None, instructions=None, pole_id=None):
        res = super().action_affecter_division(
            division_ids=division_ids,
            coordinateur_id=coordinateur_id,
            instructions=instructions,
            pole_id=pole_id,
        )
        if self.coordinateur_id and self.coordinateur_id.email:
            self._send_notification(TPL_COORDINATEUR)
        return res

    # ── Surcharge action_affecter_evaluateur → notifie l'Évaluateur ──
    def action_affecter_evaluateur(self, evaluateur_id=None, instructions=None, division_id=None):
        res = super().action_affecter_evaluateur(
            evaluateur_id=evaluateur_id,
            instructions=instructions,
            division_id=division_id,
        )
        if self.evaluateur_id and self.evaluateur_id.email:
            self._send_notification(TPL_EVALUATEUR)
        return res

    # ── Surcharge action_valider_budget → notifie les parties prenantes ─
    def action_valider_budget(self):
        res = super().action_valider_budget()
        self._send_notification(TPL_DECISION)
        return res

    # ── Surcharge action_rejeter_budget → notifie les parties prenantes ─
    def action_rejeter_budget(self):
        res = super().action_rejeter_budget()
        self._send_notification(TPL_DECISION)
        return res

    # ── Surcharge action_valider_ro → notifie DG + Évaluateur ──────────
    def action_valider_ro(self):
        res = super().action_valider_ro()
        self._send_notification(TPL_DECISION)
        return res

    # ── Notification budget ≥ 5M → Validateur Budget ───────────────────
    def _notify_validateur_budget(self):
        """
        Appelé automatiquement depuis fiche_analyse_dao.action_signer_evaluateur()
        quand la décision est 'contrainte_budget'.
        Envoie l'email au Validateur Budget désigné sur l'opportunité.
        """
        self.ensure_one()
        if self.validateur_budget_id and self.validateur_budget_id.email:
            self._send_notification(TPL_BUDGET)
        else:
            _logger.warning(
                'SGAO Notif: aucun validateur budget désigné pour opp %s',
                self.reference
            )