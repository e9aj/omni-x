import assert from 'node:assert/strict';
import test from 'node:test';
import { persistWorkspaceProfiles, WORKSPACE_PROFILES_KEY } from '../src/workspace-profile-persistence.ts';

function storage(initial = null) {
  let saved = initial;
  return {
    getItem: () => saved,
    setItem: (_key, value) => { saved = value; },
    removeItem: () => { saved = null; },
  };
}

test('profile changes are confirmed by exact local readback before success', () => {
  const local = storage('[]');
  const profiles = [{ id: 'synthetic', name: 'Portable', provider: '' }];
  persistWorkspaceProfiles(local, profiles);
  assert.equal(local.getItem(WORKSPACE_PROFILES_KEY), JSON.stringify(profiles));
});

test('quota failure leaves the previous profile snapshot intact', () => {
  const local = storage('[{"id":"existing"}]');
  local.setItem = () => { throw new Error('private storage failure'); };
  assert.throws(() => persistWorkspaceProfiles(local, [{ id: 'new' }]), /Profile persistence is unconfirmed/);
  assert.equal(local.getItem(WORKSPACE_PROFILES_KEY), '[{"id":"existing"}]');
});

test('mismatched readback restores the exact previous snapshot', () => {
  const local = storage('[{"id":"existing"}]');
  const original = local.setItem;
  let writes = 0;
  local.setItem = (key, value) => { writes++; original(key, writes === 1 ? 'corrupt' : value); };
  assert.throws(() => persistWorkspaceProfiles(local, [{ id: 'new' }]), /Profile was not changed/);
  assert.equal(local.getItem(WORKSPACE_PROFILES_KEY), '[{"id":"existing"}]');
});
