/**
 * Response Intelligence over HTTP: biomarker status from the record, and no response, kinetics or resistance
 * estimates, since no model for them has been validated on outcomes. Missing inputs stay missing.
 */

import assert from 'assert';

const BASE = 'http://127.0.0.1:3000/api/v1/python/response';

async function post(path, body) {
  const res = await fetch(`${BASE}/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  assert.strictEqual(res.status, 200, `${path} must return 200`);
  return (await res.json()).result;
}

function notAvailable(result, label) {
  assert.ok(result, `${label} must be present`);
  assert.strictEqual(result.status, 'NOT_AVAILABLE', `${label} must be not available`);
  assert.strictEqual(result.value, null, `${label} must have no value`);
  assert.strictEqual(result.confidence, null, `${label} must have no confidence`);
  assert.ok(result.reason, `${label} must say why`);
}

export async function run() {
  console.log('  Running Response Intelligence integration tests...');

  // 1. Prediction: full inputs still give no estimate.
  const pred = await post('predict', {
    patientId: 'patient-a',
    proposed_drug: 'Olaparib',
    genomics: { primary_variant: 'BRCA1 pathogenic', hrd_score: 48.0 },
    imaging: { til_density: 0.70 },
    pharmacogenomics: { candidate_drug: 'Olaparib', synergy_score: 0.80, predicted_ic50_um: 1.5 },
    monitoring: { volume_velocity: -0.05, ctdna_vaf_pct: 0.8 }
  });
  assert.strictEqual(pred.prediction.drug_evaluated, 'Olaparib');
  for (const key of ['predicted_orr', 'predicted_dcr', 'predicted_pfs_days', 'predicted_depth_of_response']) notAvailable(pred.prediction[key], key);
  notAvailable(pred.classification, 'classification');
  notAvailable(pred.kinetics, 'kinetics');
  assert.deepStrictEqual(pred.kinetics.projected_trajectory, []);

  // 2. An empty request is not turned into olaparib for a BRCA1 tumor, and a blank HRD does not crash.
  const empty = await post('predict', { patientId: 'patient-a', genomic: { hrd_score: null } });
  assert.strictEqual(empty.prediction.drug_evaluated, null);
  assert.strictEqual(empty.provenance.imputed_features, 0);

  // 3. Biomarkers: HRD, TMB and MSI status from the record.
  const bio = await post('biomarkers', { patientId: 'patient-a', genomics: { hrd_score: 50, tmb: 4, variants: ['BRCA2 VUS'] } });
  assert.strictEqual(bio.genomic.metrics.hrd_status, 'positive');
  assert.strictEqual(bio.genomic.metrics.tmb_status, 'not high');
  assert.strictEqual(bio.genomic.metrics.msi_status, 'not assessed');
  notAvailable(bio.composite, 'composite score');
  notAvailable(bio.digital, 'digital biomarker index');
  const none = await post('biomarkers', { patientId: 'patient-a' });
  assert.strictEqual(none.genomic.metrics.hrd_status, 'not assessed');

  // 4. Resistance: nothing guessed from a ctDNA level, and no stock escape pathways.
  const res = await post('resistance', { patientId: 'patient-a', genomics: { primary_variant: 'BRCA1 pathogenic' }, monitoring: { ctdna_vaf_pct: 3.5, volume_velocity: 0.07 } });
  assert.deepStrictEqual(res.detection.mechanisms, []);
  notAvailable(res.escape_prediction.resistance_risk, 'resistance risk');
  notAvailable(res.escape_prediction.time_to_acquired_resistance_days, 'time to resistance');
  assert.deepStrictEqual(res.escape_prediction.predicted_escape_pathways, []);

  console.log('  ✅ Response Intelligence integration tests passed.');
}
