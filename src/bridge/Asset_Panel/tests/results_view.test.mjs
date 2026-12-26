import assert from 'node:assert/strict';
import test from 'node:test';
import {readPreference, savePreference} from '../web/preferences.mjs';
import {modelPlacementAction, placementNotice} from '../web/placement-state.mjs';
import {filterRows, memberRows, sortRows} from '../web/results-view.mjs';

test('placement follows verification and source refresh status', () => {
  const installed = {kind: 'model', format: '3dm', available: true, model: 'chair.3dm'};

  assert.equal(modelPlacementAction(installed), 'Verify & place');
  assert.equal(modelPlacementAction({...installed, model_status: 'ready'}), 'Place');

  const stale = {...installed, model_status: 'needs_refresh'};
  assert.equal(modelPlacementAction(stale), '');
  assert.match(placementNotice(stale), /refresh/i);

  const conversion = {...installed, format: 'glb', model_status: 'ready'};
  assert.equal(modelPlacementAction(conversion), '');
  assert.match(placementNotice(conversion), /3DM conversion/i);
});

test('Karamba rows remain selectable by model object and keep unreported utilization blank', () => {
  const report = {result: {results: {per_element_utilization: [
    {source_guids: ['3D119A'], utilization: 1.26},
    {source_guids: ['AE842B']},
    {source_guids: ['CC3300'], utilization: 0},
  ]}}};
  const rows = memberRows(report);
  const selected = filterRows(rows, 'fail', '3d119a');
  assert.deepEqual(selected.map(row => [row.id, row.source_guids, row.partial]), [
    ['M1', ['3D119A'], true],
  ]);
  assert.deepEqual(sortRows(rows, 'utilization', 1).map(row => [row.id, row.utilization]), [
    ['M3', 0],
    ['M1', 1.26],
    ['M2', null],
  ]);
});

test('the panel reads previous settings until the user chooses a new value', t => {
  const data = new Map();
  const original = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  t.after(() => {
    if (original) Object.defineProperty(globalThis, 'localStorage', original);
    else delete globalThis.localStorage;
  });
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: key => data.get(key) ?? null,
      setItem: (key, value) => data.set(key, value),
    },
  });
  for (const [name, previous, current, oldValue, selection] of [
    ['collection', 'almond.saved', 'rhinobeyond.saved', '["desk"]', '[]'],
    ['engine', 'almond-structure-engine', 'rhinobeyond-structure-engine', 'karamba', 'native'],
    ['tab', 'almond-structure-tab', 'rhinobeyond-structure-tab', 'loads', 'model'],
    ['code', 'almond-design-code', 'rhinobeyond-design-code', 'eurocode', 'off'],
  ]) {
    data.set(previous, oldValue);
    assert.equal(readPreference(name), oldValue);
    assert.equal(data.has(current), false);
    savePreference(name, selection);
    assert.equal(readPreference(name), selection);
    assert.equal(data.get(previous), oldValue);
    assert.equal(data.get(current), selection);
  }
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    get() { throw new Error('storage unavailable'); },
  });
  assert.equal(readPreference('engine'), null);
  assert.doesNotThrow(() => savePreference('engine', 'native'));
});
