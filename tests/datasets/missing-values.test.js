/**
 * Missing Values Resilience Test Suite
 * Asserts service fallbacks when reference profiles contain missing features,
 * using real GDSC2 + DepMap 24Q4 reference cell lines (MDA-MB-436 carries BRCA1).
 */

import assert from 'assert';
import { TwinBuilderService } from '../../frontend/apps/dashboard/src/services/twin.builder.service.js';

export async function run() {
  console.log('  Running missing-values.test.js...');

  const caseInput = {
    id: "CASE-OV-TEST-01",
    name: "Case OV-01",
    diagnosis: "Ovarian Cancer",
    stage: "Stage IIIC",
    genomics: { variants: [{ gene: "BRCA1" }] }
  };

  // Test 1: Compile twin when requested cell line ID is absent (falls back to highest Jaccard match)
  const twin = await TwinBuilderService.buildDataDrivenTwin(caseInput, "NON-EXISTENT-CELL-LINE");
  assert.ok(twin);
  assert.strictEqual(twin.patientId, "CASE-OV-TEST-01");
  assert.strictEqual(twin.genomics.matchedCellLine, "MDA-MB-436", "Should match real BRCA1-mutant reference line MDA-MB-436");

  // Test 2: Verify parameter overrides return null if cellLine object is null
  const overrides = TwinBuilderService.calculateCalibratedEfficacies(null);
  assert.strictEqual(overrides, null, "Should return null on empty reference calibration");

  console.log('  ✔ missing-values.test.js passed');
}
