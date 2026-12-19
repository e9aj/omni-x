import assert from 'node:assert/strict';
import test from 'node:test';
import { exactScreenNoteReadback, isExplicitMissingScreenNote } from '../src/screen-note-recovery.ts';

const note = { path: 'reviews/screen.md', content: '# Reviewed screenshot text\nprivate local text' };

test('only an exact authenticated note readback confirms an ambiguous create', () => {
  assert.equal(exactScreenNoteReadback(note, { ...note }), true);
  assert.equal(exactScreenNoteReadback(note, { ...note, content: note.content + ' changed' }), false);
  assert.equal(exactScreenNoteReadback(note, { ...note, path: 'reviews/other.md' }), false);
  assert.equal(exactScreenNoteReadback(note, null), false);
});

test('only the fixed missing-note response permits a fresh create attempt', () => {
  assert.equal(isExplicitMissingScreenNote('Brain note not found'), true);
  assert.equal(isExplicitMissingScreenNote(new Error('Brain note not found')), true);
  assert.equal(isExplicitMissingScreenNote('request timed out'), false);
  assert.equal(isExplicitMissingScreenNote('Brain note not found: auth failed'), false);
});
