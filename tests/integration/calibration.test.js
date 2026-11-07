import assert from 'assert';

export async function run() {
  console.log('  Running IAS Benchmark Integration tests...');

  const response = await fetch('http://127.0.0.1:3000/api/v1/python/validation/ias-benchmark');
  assert.strictEqual(response.status, 200, 'Gateway proxy IAS benchmark must return status code 200');
  const result = await response.json();
  assert.ok(result, 'Should return the recorded Bruchovsky benchmark');

  for (const removed of ['fit', 'sensitivity', 'uncertainty', 'ablation']) {
    const fake = await fetch(`http://127.0.0.1:3000/api/v1/python/validation/${removed}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}'
    });
    assert.notStrictEqual(fake.status, 200, `The ${removed} route ran on made-up data and must stay removed`);
  }

  console.log('  ✅ IAS Benchmark Integration tests passed.');
}
