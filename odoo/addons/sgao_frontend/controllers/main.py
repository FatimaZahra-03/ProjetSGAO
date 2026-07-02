import logging
from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)

class SgaoJsLogController(http.Controller):

    @http.route('/sgao/js_log', type='jsonrpc', auth='none', cors='*')
    def js_log(self, **kwargs):
        # Read JSON request payload
        req_data = request.dispatcher.jsonrequest
        msg = req_data.get('params', {}).get('message', '')
        _logger.info("SGAO_JS_LOG: %s", msg)
        return {"status": "ok"}
