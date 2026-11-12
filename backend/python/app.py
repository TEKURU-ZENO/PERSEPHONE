# Scientific Compute Runtime (SCR) REST Compute API Server
import os
import sys
import json
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import unquote

# Setup project root import paths
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from backend.python.config.settings import HOST, PORT, VERSION, RUNTIME, MAX_BODY_BYTES, ALLOWED_ORIGIN
from backend.python.compute.registry import ComputeRegistry
from backend.python.compute.common.logger import logger

class SCRHTTPRequestHandler(BaseHTTPRequestHandler):
  def log_message(self, format, *args):
    # Route built-in HTTP server logs to standard logger
    logger.info(f"SCR_HTTP: {format%args}")

  def _set_headers(self, status=200):
    self.send_response(status)
    self.send_header('Content-Type', 'application/json')
    self.send_header('Access-Control-Allow-Origin', ALLOWED_ORIGIN)
    self.send_header('Vary', 'Origin')
    self.send_header('X-Content-Type-Options', 'nosniff')
    self.send_header('Cache-Control', 'no-store')
    self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
    self.send_header('Access-Control-Allow-Headers', 'Content-Type')
    self.end_headers()

  def do_OPTIONS(self):
    self._set_headers(200)

  def do_GET(self):
    clean_path = self.path.split('?')[0]
    if clean_path == '/api/v1/python/health':
      self._set_headers(200)
      response = {
        "status": "healthy",
        "runtime": RUNTIME,
        "version": VERSION
      }
      self.wfile.write(json.dumps(response).encode('utf-8'))
      return

    elif clean_path == '/api/v1/python/os/health':
      try:
        response = ComputeRegistry.run_os_health()
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif clean_path == '/api/v1/python/os/planes':
      try:
        response = ComputeRegistry.run_os_planes()
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif clean_path == '/api/v1/python/os/events':
      try:
        response = ComputeRegistry.run_os_events()
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif clean_path == '/api/v1/python/validation/ias-benchmark':
      try:
        response = ComputeRegistry.run_validation_ias_benchmark()
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif clean_path == '/api/v1/python/tumor-intelligence/status':
      try:
        response = ComputeRegistry.run_tumor_intelligence_status()
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif clean_path == '/api/v1/python/tumor-intelligence/cancers':
      try:
        response = ComputeRegistry.run_cancer_catalog()
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif clean_path.startswith('/api/v1/python/tumor-intelligence/cancers/'):
      try:
        # The gateway forwards paths without query strings, so parameters travel in the path.
        parts = [unquote(p) for p in clean_path.split('/')[6:]]
        if len(parts) == 2 and parts[0] == 'detail':
          response = ComputeRegistry.run_cancer_detail(parts[1])
        elif len(parts) == 3 and parts[0] == 'genes':
          response = ComputeRegistry.run_cancer_genes(parts[1], parts[2])
        else:
          raise ValueError(f"Unknown cancer route: {clean_path}")
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except ValueError as err:
        self._set_headers(400)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif clean_path == '/api/v1/python/tumor-intelligence/patients':
      try:
        response = ComputeRegistry.run_tumor_intelligence_patients()
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    self._set_headers(404)
    self.wfile.write(json.dumps({"error": f"Route not found: {self.path}"}).encode('utf-8'))

  def do_POST(self):
    try:
      content_length = int(self.headers.get('Content-Length', 0))
    except ValueError:
      content_length = -1
    if content_length < 0 or content_length > MAX_BODY_BYTES:
      self._set_headers(413 if content_length > MAX_BODY_BYTES else 400)
      self.wfile.write(json.dumps({"error": f"Request body must be between 0 and {MAX_BODY_BYTES} bytes."}).encode('utf-8'))
      return
    post_data = self.rfile.read(content_length)

    try:
      data = json.loads(post_data.decode('utf-8')) if post_data else {}
    except Exception as e:
      self._set_headers(400)
      self.wfile.write(json.dumps({"error": f"Invalid JSON payload: {e}"}).encode('utf-8'))
      return

    # Routing
    if self.path == '/api/v1/python/simulation':
      try:
        response = ComputeRegistry.run_simulation(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/graph/path':
      try:
        response = ComputeRegistry.run_graph_path(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/reasoning/query':
      try:
        response = ComputeRegistry.run_graph_rag(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/reasoning/context':
      try:
        response = ComputeRegistry.run_graph_rag(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response["context"]).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/reasoning/validate':
      try:
        response = ComputeRegistry.run_graph_rag(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response["grounding"]).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/reasoning/recommend':
      try:
        response = ComputeRegistry.run_graph_rag(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response["recommendation"]).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/optimization/train':
      try:
        response = ComputeRegistry.run_optimization_train(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/optimization/infer':
      try:
        response = ComputeRegistry.run_optimization_infer(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/optimization/benchmark':
      try:
        response = ComputeRegistry.run_optimization_benchmark(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/ai/generate':
      try:
        response = ComputeRegistry.run_ai_generate(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/ai/settings':
      try:
        response = ComputeRegistry.run_ai_settings(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/agents/debate':
      try:
        response = ComputeRegistry.run_board_debate(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except ValueError as err:
        self._set_headers(400)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/evidence/recommend':
      try:
        response = ComputeRegistry.run_evidence_recommend(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except ValueError as err:
        self._set_headers(400)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/genomics/analyze':
      try:
        response = ComputeRegistry.run_genomic_analysis(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/pharmacogenomics/profile':
      try:
        response = ComputeRegistry.run_pharmacogenomics(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/trials/match':
      try:
        response = ComputeRegistry.run_trial_matching(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/monitoring/timeline':
      try:
        response = ComputeRegistry.run_monitoring_timeline(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/monitoring/response':
      try:
        response = ComputeRegistry.run_monitoring_response(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/monitoring/alerts':
      try:
        response = ComputeRegistry.run_monitoring_alerts(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/response/predict':
      try:
        response = ComputeRegistry.run_response_prediction(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/response/biomarkers':
      try:
        response = ComputeRegistry.run_response_biomarkers(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/response/resistance':
      try:
        response = ComputeRegistry.run_response_resistance(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/counterfactual/cohort':
      try:
        response = ComputeRegistry.run_counterfactual_cohort(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/counterfactual/simulate':
      try:
        response = ComputeRegistry.run_counterfactual_simulation(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/counterfactual/compare':
      try:
        response = ComputeRegistry.run_counterfactual_comparison(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/research/evidence-graph':
      try:
        response = ComputeRegistry.run_research_evidence_graph(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/research/claims':
      try:
        response = ComputeRegistry.run_research_claims(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/research/literature':
      try:
        response = ComputeRegistry.run_research_literature(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/research/guidelines':
      try:
        response = ComputeRegistry.run_research_guidelines(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/research/contradictions':
      try:
        response = ComputeRegistry.run_research_contradictions(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/research/provenance':
      try:
        response = ComputeRegistry.run_research_provenance(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/governance/safety':
      try:
        response = ComputeRegistry.run_governance_safety(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/governance/abstention':
      try:
        response = ComputeRegistry.run_governance_abstention(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/governance/validation':
      try:
        response = ComputeRegistry.run_governance_validation(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/governance/drift':
      try:
        response = ComputeRegistry.run_governance_drift(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/governance/audit':
      try:
        response = ComputeRegistry.run_governance_audit(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/os/pipeline':
      try:
        response = ComputeRegistry.run_os_pipeline(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except ValueError as err:
        self._set_headers(400)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/os/manifest':
      try:
        response = ComputeRegistry.run_os_manifest(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/os/replay':
      try:
        response = ComputeRegistry.run_os_replay(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/os/health':
      try:
        response = ComputeRegistry.run_os_health(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/os/planes':
      try:
        response = ComputeRegistry.run_os_planes(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/os/events':
      try:
        response = ComputeRegistry.run_os_events(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/tumor-intelligence/cancers/score':
      try:
        response = ComputeRegistry.run_cancer_score(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except ValueError as err:
        self._set_headers(400)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/tumor-intelligence/simulate':
      try:
        response = ComputeRegistry.run_tumor_intelligence_simulate(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except ValueError as err:
        self._set_headers(400)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    elif self.path == '/api/v1/python/tumor-intelligence/classify':
      try:
        response = ComputeRegistry.run_tumor_intelligence_classify(data)
        self._set_headers(200)
        self.wfile.write(json.dumps(response).encode('utf-8'))
      except ValueError as err:
        self._set_headers(400)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      except Exception as err:
        self._set_headers(500)
        self.wfile.write(json.dumps({"error": str(err)}).encode('utf-8'))
      return

    self._set_headers(404)
    self.wfile.write(json.dumps({"error": f"Post route not found: {self.path}"}).encode('utf-8'))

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
  logger.info(f"======================================================")
  logger.info(f"PERSEPHONE OS // Scientific Compute Runtime (SCR)")
  logger.info(f"SCR server running on http://{HOST}:{PORT}")
  logger.info(f"======================================================")
  try:
    httpd.serve_forever()
  except KeyboardInterrupt:
    logger.info("SCR server shutting down...")
    httpd.server_close()

if __name__ == '__main__':
  start_server()
