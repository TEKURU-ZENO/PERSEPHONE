import assert from 'assert';

export async function run() {
  console.log('  Running Clinical Trials Intelligence Integration tests...');

  let trialsResult;
  try {
    const response = await fetch('http://127.0.0.1:3000/api/v1/python/trials/match', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        variants: ['BRCA1'],
        diagnosis: 'Ovarian Cancer',
        stage: 'Stage III',
        biomarkerTier: 'Tier I-A',
        age: 58,
        country: 'United States',
        city: 'New York'
      })
    });
    assert.strictEqual(response.status, 200, 'Trials match endpoint must return 200');
    trialsResult = await response.json();
  } catch (err) {
    throw new Error(`Clinical Trials match request failed: ${err.message}`);
  }

  assert.ok(trialsResult.result, 'Response must include result object');
  const res = trialsResult.result;
  assert.ok(Array.isArray(res.matchedTrials), 'Result must include matchedTrials list');
  assert.ok(res.totalScreened >= 10, 'Should screen at least 10 trials');
  assert.ok(res.matchedTrials.length >= 1, 'Should find at least 1 matched trial');
  assert.ok(res.totalEligible >= 1, 'Should find at least 1 eligible trial');
  assert.ok(res.topTrial, 'Result must identify a topTrial');
  assert.strictEqual(res.topTrial.rank, 1, 'Top trial rank must be 1');
  assert.ok(res.topTrial.compositeScore > 0, 'Top trial must have positive compositeScore');
  assert.ok(res.topTrial.matchedCriteria.length > 0, 'Top trial should document matched criteria');
  assert.ok(trialsResult.metadata, 'Response must include compute profile metadata');

  // Verify Live ClinicalTrials.gov operational connector routes (isolated from frozen BM-13)
  const liveStatusResp = await fetch('http://127.0.0.1:3000/api/v1/python/trials/live/status');
  assert.strictEqual(liveStatusResp.status, 200, 'Live trials status endpoint must return 200');
  const liveStatusBody = await liveStatusResp.json();
  const liveStatus = liveStatusBody.result || liveStatusBody;
  assert.strictEqual(liveStatus.frozen_bm13_isolated, true, 'Live status must guarantee BM-13 isolation');
  assert.ok(typeof liveStatus.current_protocols_count === 'number', 'Live status must return current_protocols_count');

  const liveMatchResp = await fetch('http://127.0.0.1:3000/api/v1/python/trials/live/match', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      patient: {
        variants: ['EGFR L858R'],
        diagnosis: 'Non-Small Cell Lung Cancer',
        age: 62,
        sex: 'FEMALE',
      },
      sync_live: false,
      top_k_shortlist: 5,
      retrieval_mode: 'bm25',
    }),
  });
  assert.strictEqual(liveMatchResp.status, 200, 'Live trials match endpoint must return 200');
  const liveMatchBody = await liveMatchResp.json();
  const liveMatch = liveMatchBody.result || liveMatchBody;
  assert.strictEqual(liveMatch.frozen_bm13_isolated, true, 'Live match must keep frozen BM-13 isolated');
  assert.strictEqual(liveMatch.human_review_required, true, 'Live match must require clinician review');
  assert.ok(Array.isArray(liveMatch.shortlist), 'Live match must return shortlist array');
  if (liveMatch.shortlist.length > 0) {
    const first = liveMatch.shortlist[0];
    assert.ok(['ELIGIBLE', 'INELIGIBLE', 'INDETERMINATE'].includes(first.eligibility), 'Must return tri-state eligibility');
    assert.ok(first.source_url && first.source_url.startsWith('https://clinicaltrials.gov/study/'), 'Must attach ClinicalTrials.gov source_url');
    assert.ok(first.content_hash && first.content_hash.startsWith('sha256:') && first.content_hash.length === 71, 'Must attach SHA-256 content_hash');
  }

  console.log('  ✅ Clinical Trials Intelligence Integration tests passed.');
}
