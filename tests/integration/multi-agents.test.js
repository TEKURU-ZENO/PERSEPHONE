import assert from 'assert';

export async function run() {
  console.log('  Running Agent Council Integration tests...');

  let debateResult;
  try {
    const response = await fetch('http://127.0.0.1:3000/api/v1/python/agents/debate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ 
        patient: {
          id: 'patient-a',
          name: 'Elena Rostova',
          diagnosis: 'Ovarian Cancer',
          stage: 'Stage III',
          variants: ['BRCA1']
        }
      })
    });
    
    assert.strictEqual(response.status, 200, 'Gateway proxy debate must return status code 200');
    debateResult = await response.json();
  } catch (err) {
    throw new Error(`Agent debate request failed: ${err.message}`);
  }

  assert.strictEqual(debateResult.consensusStatus, 'unavailable', 'Without a model the council must not produce output');
  assert.ok(debateResult.finalDecision.recommendation.includes('No language model'), 'The council should say that no model is configured');
  assert.strictEqual(debateResult.debateTranscript.length, 0, 'No agents should run without a model');
  console.log('  ✅ Agent Council Integration tests passed.');
}

