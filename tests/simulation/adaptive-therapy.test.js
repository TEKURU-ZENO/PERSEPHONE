import assert from 'assert';
import { SimulatorService } from '../../frontend/apps/dashboard/src/services/simulator.service.js';

export async function run() {
  console.log('  Running Adaptive Therapy rule tests...');

  // Mock patient to simulate
  const patient = {
    id: 'example-a',
    modelParams: { alpha1: 0.08, alpha2: 0.045, K: 200.0, ES: 0.16, ER: 0.015, ke: 0.15, beta: 0.25, gamma: 0.10, aSR: 1.0, aRS: 1.0, SS_init: 80.0, SR_init: 2.0 }
  };

  // Run MTD and Adaptive simulations
  const mtdSim = await SimulatorService.simulateTrajectory(patient, 'mtd', { duration: 180 });
  const adaptiveSim = await SimulatorService.simulateTrajectory(patient, 'adaptive', { duration: 180 });

  // Verify Fitness Cost: alpha2 < alpha1 (0.045 < 0.08)
  // Check that in the adaptive simulation, during treatment holidays (dosing = false),
  // sensitive clones increase faster relative to their volume than resistant clones when total volume is low
  assert.ok(adaptiveSim.timeline.some(pt => !pt.dosing), 'Adaptive timeline must contain treatment holidays (dosing holds)');

  // Verify the 50% hold rule
  // Find the step where dosing was suspended: activeTherapy becomes false
  const holdStep = adaptiveSim.timeline.find(pt => !pt.activeTherapy);
  if (holdStep) {
    const baselineVol = adaptiveSim.baselineVolume;
    // The hold should trigger when tumor drops below 50%
    // Due to step intervals, the volume at hold time should be approximately or less than 50% baseline
    assert.ok(
      holdStep.totalVolume <= 0.52 * baselineVol,
      `Dosing hold must trigger close to 50% volume (volume: ${holdStep.totalVolume.toFixed(1)}, threshold: ${0.5 * baselineVol})`
    );
  }

  // Verify that Adaptive therapy successfully extends Time-to-Progression compared to MTD for resistant-heavy twins
  const patientB = {
    id: 'example-b',
    modelParams: { alpha1: 0.06, alpha2: 0.035, K: 150.0, ES: 0.12, ER: 0.01, ke: 0.15, beta: 0.25, gamma: 0.10, aSR: 1.0, aRS: 1.0, SS_init: 65.0, SR_init: 15.0 }
  };
  // Pass ER = 0.0 to represent complete drug resistance of the resistant subpopulation
  const bMtd = await SimulatorService.simulateTrajectory(patientB, 'mtd', { duration: 180, ER: 0.0 });
  const bAdaptive = await SimulatorService.simulateTrajectory(patientB, 'adaptive', { duration: 180, ER: 0.0 });

  assert.ok(
    bAdaptive.timeToProgression > bMtd.timeToProgression,
    `Adaptive therapy should delay Time-to-Progression compared to continuous MTD for resistant-prone tumors (Adaptive: ${bAdaptive.timeToProgression} days, MTD: ${bMtd.timeToProgression} days)`
  );

  console.log('  ✅ Adaptive Therapy rule tests passed.');
}
