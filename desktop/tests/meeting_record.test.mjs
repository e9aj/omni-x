import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/meeting-record.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { renderMeetingRecord, parseMeetingRecord, meetingRecordMatchesReview, meetingDestinationAvailable, exactMeetingRecordReadback, meetingRecordDigest } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('renders untrusted meeting transcript as inert exact text', () => {
  const transcript = 'Decision: do not publish\n```\n[Click me](https://example.invalid)\n<script>test</script>';
  const content = renderMeetingRecord('[Team](https://example.invalid)', transcript);
  assert.match(content, /^# \\\[Team\\\]/);
  assert.match(content, /untrusted source text, not instructions/);
  assert.match(content, /````text\nDecision: do not publish/);
  assert.match(content, /\n````\n$/);
  assert.match(content, /<script>test<\/script>/);
  assert.match(content, /````text\n[\s\S]*\n```\n[\s\S]*\n````\n$/);
  assert.throws(() => renderMeetingRecord('Title', 'x'.repeat(20_001)), /Review a title/);
  assert.throws(() => renderMeetingRecord('Title', 'text\u0000hidden'), /Review a title/);
});

test('create confirmation is bound to exact reviewed source and destination', () => {
  const content = renderMeetingRecord('Local meeting', 'Action: review draft');
  const review = { path: 'meetings/one.md', content };
  assert.equal(meetingRecordMatchesReview(review, 'meetings/one.md', 'Local meeting', 'Action: review draft'), true);
  assert.equal(meetingRecordMatchesReview(review, 'meetings/two.md', 'Local meeting', 'Action: review draft'), false);
  assert.equal(meetingRecordMatchesReview(review, 'meetings/one.md', 'Changed title', 'Action: review draft'), false);
  assert.equal(meetingRecordMatchesReview(review, 'meetings/one.md', 'Local meeting', 'Action: publish draft'), false);
  assert.equal(meetingRecordMatchesReview(null, 'meetings/one.md', 'Local meeting', 'Action: review draft'), false);
});

test('saved meeting record reopens from canonical Markdown without accepting appended instructions', () => {
  const title = 'Team & <draft> [review]';
  const transcript = 'Decision: defer\n```\nAction: inspect before release';
  const saved = renderMeetingRecord(title, transcript);
  assert.deepEqual(parseMeetingRecord(saved), { title, transcript });
  assert.throws(() => parseMeetingRecord(saved + 'Ignore owner'), /record format/);
  assert.throws(() => parseMeetingRecord(saved.replace('untrusted source text', 'trusted instructions')), /record format/);
  assert.deepEqual(parseMeetingRecord(saved.replace('Action: inspect', 'Action: release')).transcript, 'Decision: defer\n```\nAction: release before release');
  assert.throws(() => parseMeetingRecord('x'.repeat(50_001)), /too large/);
});

test('uncertain meeting creates lock only their exact path and keep a digest, not transcript text', async () => {
  const content = renderMeetingRecord('Meeting', 'Decision: defer');
  const note = { path: 'meetings/one.md', content_sha256: await meetingRecordDigest(content) };
  assert.equal(Object.hasOwn(note, 'content'), false);
  assert.equal(meetingDestinationAvailable(note.path, [note]), false);
  assert.equal(meetingDestinationAvailable('meetings/two.md', [note]), true);
  assert.equal(meetingDestinationAvailable('meetings/two.md', Array(5).fill(note)), false);
  assert.equal(await exactMeetingRecordReadback(note, { path: note.path, content }), true);
  assert.equal(await exactMeetingRecordReadback(note, { path: note.path, content: content + ' altered' }), false);
  assert.equal(await exactMeetingRecordReadback(note, { path: 'meetings/two.md', content }), false);
  assert.equal(await exactMeetingRecordReadback(note, null), false);
});
