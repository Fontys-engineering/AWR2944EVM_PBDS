const assert = require('node:assert/strict');
const { test } = require('node:test');
const { RangeSweep } = require('./range_sweep');

test('fills the 15-second window then starts a clean sweep', () => {
  const sweep = new RangeSweep();
  sweep.push({time_s: 0});
  sweep.push({time_s: 14.99});
  assert.deepEqual(sweep.visible.columns.map(c => c.x), [0, 14.99]);
  sweep.push({time_s: 15});
  assert.equal(sweep.visible.index, 1);
  assert.deepEqual(sweep.visible.columns.map(c => c.x), [0]);
});

test('pause freezes the displayed columns across a reset without stopping collection', () => {
  const sweep = new RangeSweep();
  sweep.push({time_s: 8, missing_chirps: 0});
  sweep.setPaused(true);
  sweep.push({time_s: 9, missing_chirps: 2});
  sweep.push({time_s: 16, missing_chirps: 4});
  assert.deepEqual(sweep.visible.columns.map(c => c.x), [8]);
  sweep.setPaused(false);
  assert.deepEqual(sweep.visible.columns.map(c => c.x), [1]);
  assert.equal(sweep.visible.columns[0].missing_chirps, 4);
});

test('restarting the radar clears the live sweep even within the same time window', () => {
  const sweep = new RangeSweep();
  sweep.push({time_s: 8, series: 1});
  sweep.push({time_s: 0, series: 2});
  assert.deepEqual(sweep.visible.columns.map(c => c.x), [0]);
});
