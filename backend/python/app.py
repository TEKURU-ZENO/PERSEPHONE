# Scientific Compute Runtime (SCR) REST API server.
#
# Routes are listed once, in GET_ROUTES and POST_ROUTES below, instead of one if-block per route. Errors follow one
# rule for every route: a problem with the request (ValueError, or a Pydantic validation error) is a 400 with its
# message; anything else is a 500 that gives the caller a reference to quote and writes the full traceback to the
# server log, so internal details such as exception text and code paths are not sent to the browser.
import json
import os
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import unquote, urlsplit

# Setup project root import paths
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from backend.python.config.settings import HOST, PORT, VERSION, RUNTIME, MAX_BODY_BYTES, ALLOWED_ORIGIN
from backend.python.compute.registry import ComputeRegistry
from backend.python.compute.common.logger import logger
from backend.python.compute.genomics.vcf import parse_vcf

try:
  from pydantic import ValidationError
except ImportError:  # pragma: no cover - pydantic is a declared dependency
  ValidationError = ValueError

PREFIX = '/api/v1/python'
R = ComputeRegistry


def _health():
  return {"status": "healthy", "runtime": RUNTIME, "version": VERSION}


def _part(key: str) -> Callable[[dict], Any]:
  """A route that returns one part of the Graph-RAG result."""
  return lambda data: R.run_graph_rag(data)[key]


# path -> function of no arguments
GET_ROUTES: Dict[str, Callable[[], Any]] = {
  '/health': _health,
  '/os/health': R.run_os_health,
  '/os/planes': R.run_os_planes,
  '/os/events': R.run_os_events,
  '/validation/ias-benchmark': R.run_validation_ias_benchmark,
  '/tumor-intelligence/status': R.run_tumor_intelligence_status,
  '/tumor-intelligence/cancers': R.run_cancer_catalog,
  '/tumor-intelligence/patients': R.run_tumor_intelligence_patients,
  '/evidence/freshness': R.run_evidence_freshness,
  '/cell-response/gates': R.run_cellgemma_gates,
  '/validation/benchmark-registry': R.run_benchmark_registry,
  '/security/status': R.run_security_status,
  '/cases': R.run_cases_list,
  '/trials/live/version': R.run_trials_live_version,
  '/trials/live/status': R.run_trials_live_status,
  '/mosaic/status': R.run_mosaic_status,
}

# path -> function of the request body
POST_ROUTES: Dict[str, Callable[[dict], Any]] = {
  '/simulation': R.run_simulation,
  '/graph/path': R.run_graph_path,
  '/reasoning/query': R.run_graph_rag,
  '/reasoning/context': _part("context"),
  '/reasoning/validate': _part("grounding"),
  '/reasoning/recommend': _part("recommendation"),
  '/optimization/train': R.run_optimization_train,
  '/optimization/infer': R.run_optimization_infer,
  '/optimization/benchmark': R.run_optimization_benchmark,
  '/ai/generate': R.run_ai_generate,
  '/ai/settings': R.run_ai_settings,
  '/agents/debate': R.run_board_debate,
  '/evidence/recommend': R.run_evidence_recommend,
  '/genomics/analyze': R.run_genomic_analysis,
  '/genomics/vcf': lambda data: parse_vcf(data.get('vcf_text')),
  '/pharmacogenomics/profile': R.run_pharmacogenomics,
  '/trials/match': R.run_trial_matching,
  '/trials/live/sync': R.run_trials_live_sync,
  '/trials/live/search': R.run_trials_live_search,
  '/trials/live/match': R.run_trials_live_match,
  '/mosaic/evaluate': R.run_mosaic_evaluate,
  '/monitoring/timeline': R.run_monitoring_timeline,
  '/monitoring/response': R.run_monitoring_response,
  '/monitoring/alerts': R.run_monitoring_alerts,
  '/response/predict': R.run_response_prediction,
  '/response/biomarkers': R.run_response_biomarkers,
  '/response/resistance': R.run_response_resistance,
  '/counterfactual/cohort': R.run_counterfactual_cohort,
  '/counterfactual/simulate': R.run_counterfactual_simulation,
  '/counterfactual/compare': R.run_counterfactual_comparison,
  '/research/evidence-graph': R.run_research_evidence_graph,
  '/research/claims': R.run_research_claims,
  '/research/literature': R.run_research_literature,
  '/research/guidelines': R.run_research_guidelines,
  '/research/contradictions': R.run_research_contradictions,
  '/research/provenance': R.run_research_provenance,
  '/governance/safety': R.run_governance_safety,
  '/governance/abstention': R.run_governance_abstention,
  '/governance/validation': R.run_governance_validation,
  '/governance/drift': R.run_governance_drift,
  '/governance/audit': R.run_governance_audit,
  '/os/pipeline': R.run_os_pipeline,
  '/os/manifest': R.run_os_manifest,
  '/os/replay': R.run_os_replay,
  '/os/health': R.run_os_health,
  '/os/planes': R.run_os_planes,
  '/os/events': R.run_os_events,
  '/tumor-intelligence/cancers/score': R.run_cancer_score,
  '/tumor-intelligence/simulate': R.run_tumor_intelligence_simulate,
  '/tumor-intelligence/classify': R.run_tumor_intelligence_classify,
  '/ingestion/fhir': R.run_fhir_ingest,
  '/ingestion/export-fhir': R.run_fhir_export,
  '/twin/calibrate-forecast': R.run_calibrated_twin_forecast,
  '/response/outcomes': R.run_validated_outcomes,
  '/imaging/dicom': R.run_imaging_dicom,
  '/imaging/recist': R.run_imaging_recist,
  '/pathology/analyze-tile': R.run_pathology_tile,
  '/security/token': R.run_security_issue_token,
  '/cases/save': R.run_cases_save,
  '/cases/get': R.run_cases_get,
  '/cases/delete': R.run_cases_delete,
}

CANCER_PREFIX = '/tumor-intelligence/cancers/'
LIVE_TRIAL_PROTOCOL_PREFIX = '/trials/live/protocol/'


def _cancer_route(rest: str) -> Callable[[], Any]:
  """GET /tumor-intelligence/cancers/detail/<code> and /genes/<code>/<kind>: parameters travel in the path."""
  parts = [unquote(p) for p in rest.split('/') if p != '']
  if len(parts) == 2 and parts[0] == 'detail':
    return lambda: R.run_cancer_detail(parts[1])
  if len(parts) == 3 and parts[0] == 'genes':
    return lambda: R.run_cancer_genes(parts[1], parts[2])
  raise ValueError(f"Unknown cancer route: {CANCER_PREFIX}{rest}")


def resolve(method: str, path: str) -> Optional[Callable[..., Any]]:
  """The handler for this method and path (without the /api/v1/python prefix), or None."""
  if method == 'GET':
    if path in GET_ROUTES:
      return GET_ROUTES[path]
    if path.startswith(CANCER_PREFIX):
      return lambda: _cancer_route(path[len(CANCER_PREFIX):])()
    if path.startswith(LIVE_TRIAL_PROTOCOL_PREFIX):
      nct_arg = unquote(path[len(LIVE_TRIAL_PROTOCOL_PREFIX):]).strip('/')
      return lambda: R.run_trials_live_protocol(nct_arg)
    return None
  return POST_ROUTES.get(path)


def run_handler(name: str, call: Callable[[], Any]) -> Tuple[int, Any]:
  """Runs one handler and applies the error rule. Returns (status, body)."""
  try:
    return 200, call()
  except (ValueError, ValidationError) as err:
    return 400, {"error": str(err)}
  except Exception:
    reference = uuid.uuid4().hex[:12]
    logger.exception(f"SCR: {name} failed (reference {reference})")
    return 500, {"error": f"The compute runtime hit an internal error. Reference {reference} is in the server log.", "reference": reference}


class SCRHTTPRequestHandler(BaseHTTPRequestHandler):
  def log_message(self, format, *args):
    # Route built-in HTTP server logs to standard logger
    logger.info(f"SCR_HTTP: {format % args}")

  def _set_headers(self, status=200):
    self.send_response(status)
    self.send_header('Content-Type', 'application/json')
    self.send_header('Access-Control-Allow-Origin', ALLOWED_ORIGIN)
    self.send_header('Vary', 'Origin')
    self.send_header('X-Content-Type-Options', 'nosniff')
    self.send_header('Cache-Control', 'no-store')
    self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
    self.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization')
    self.end_headers()

  def _send(self, status: int, body: Any) -> None:
    payload = json.dumps(body).encode('utf-8')
    self._set_headers(status)
    self.wfile.write(payload)

  def _route_path(self) -> Optional[str]:
    path = urlsplit(self.path).path
    return path[len(PREFIX):] if path.startswith(PREFIX + '/') else None

  def _authorize(self, method: str, path: str, case_id: Optional[str] = None):
    from backend.python.compute.security.auth_rbac import check_request_access
    client_ip = self.client_address[0] if getattr(self, 'client_address', None) else '127.0.0.1'
    auth_hdr = self.headers.get('Authorization') if getattr(self, 'headers', None) else None
    return check_request_access(method, path, auth_hdr, client_ip=client_ip, requested_case_id=case_id)

  def do_OPTIONS(self):
    self._set_headers(200)

  def do_GET(self):
    path = self._route_path()
    handler = resolve('GET', path) if path is not None else None
    if handler is None:
      self._send(404, {"error": f"Route not found: GET {urlsplit(self.path).path}"})
      return
    decision = self._authorize('GET', path)
    if not decision.allowed:
      self._send(decision.status_code, {"error": decision.reason})
      return
    if path == '/cases':
      scope_ctx = {
        "_actor_id": decision.actor_id,
        "_actor_role": decision.role,
        "_case_scopes": list(decision.case_scopes),
      }
      self._send(*run_handler(f"GET {path}", lambda: handler(scope_ctx)))
      return
    self._send(*run_handler(f"GET {path}", handler))

  def do_POST(self):
    try:
      content_length = int(self.headers.get('Content-Length', 0))
    except ValueError:
      content_length = -1
    if content_length < 0 or content_length > MAX_BODY_BYTES:
      self._send(413 if content_length > MAX_BODY_BYTES else 400, {"error": f"Request body must be between 0 and {MAX_BODY_BYTES} bytes."})
      return
    post_data = self.rfile.read(content_length)

    path = self._route_path()
    handler = resolve('POST', path) if path is not None else None
    if handler is None:
      self._send(404, {"error": f"Route not found: POST {urlsplit(self.path).path}"})
      return

    try:
      data = json.loads(post_data.decode('utf-8')) if post_data else {}
    except (UnicodeDecodeError, ValueError) as err:
      self._send(400, {"error": f"Invalid JSON payload: {err}"})
      return
    if not isinstance(data, dict):
      self._send(400, {"error": "The request body must be a JSON object."})
      return

    req_case_id = str(data.get("case_id") or data.get("id") or (data.get("patient") or {}).get("id") or "") or None
    decision = self._authorize('POST', path, case_id=req_case_id)
    if not decision.allowed:
      self._send(decision.status_code, {"error": decision.reason})
      return
    if path in ('/cases/save', '/cases/get', '/cases/delete'):
      data = {
        **data,
        "_actor_id": decision.actor_id,
        "_actor_role": decision.role,
        "_case_scopes": list(decision.case_scopes),
      }

    self._send(*run_handler(f"POST {path}", lambda: handler(data)))


def warm_entailment_model():
  """Loads the claim support model in the background, since a first load can take about a minute."""
  from backend.python.compute.evidence_rag import entailment
  if entailment.enabled():
    logger.info(f"Claim support model {'ready' if entailment.available() else 'unavailable; claims will be marked not checked'}.")


def start_server():
  server_address = (HOST, PORT)
  # One thread per request, so a long evidence run or training job does not block health checks and other users.
  httpd = ThreadingHTTPServer(server_address, SCRHTTPRequestHandler)
  httpd.daemon_threads = True
  threading.Thread(target=warm_entailment_model, name="entailment-warmup", daemon=True).start()
  logger.info("======================================================")
  logger.info("PERSEPHONE OS // Scientific Compute Runtime (SCR)")
  logger.info(f"SCR server running on http://{HOST}:{PORT}")
  logger.info("======================================================")
  try:
    httpd.serve_forever()
  except KeyboardInterrupt:
    logger.info("SCR server shutting down...")
    httpd.server_close()


if __name__ == '__main__':
  start_server()
