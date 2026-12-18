import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const source = await readFile(fileURLToPath(new URL('../src/meeting-decisions.ts', import.meta.url)), 'utf8');
const javascript = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { extractExplicitMeetingDecisions, renderMeetingDecisionDraft } = await import(`data:text/javascript;base64,${Buffer.from(javascript).toString('base64')}`);

test('extracts only explicit, bounded decisions and removes duplicates', () => {
  const transcript = [
    'We considered a release date, but did not decide.',
    'Decision: Keep the pilot local',
    'Decisions:',
    '- Use a synthetic fixture',
    '2. Keep the pilot local',
    '## Discussion',
    '- This is not a decision',
    'Action: Send notes to the owner',
  ].join('\n');
  assert.deepEqual(extractExplicitMeetingDecisions(transcript), ['Keep the pilot local', 'Use a synthetic fixture']);
  assert.deepEqual(extractExplicitMeetingDecisions('x'.repeat(20_001)), []);
  assert.deepEqual(extractExplicitMeetingDecisions(`Decision: ${'x'.repeat(501)}`), []);
});

test('staged Studio text is labelled unverified and escapes active markup', () => {
  const draft = renderMeetingDecisionDraft(['Use <script>alert(1)</script> only as a test', '[Open this](https://example.invalid)']);
  assert.match(draft, /untrusted, user-provided transcript/);
  assert.match(draft, /No provider was contacted/);
  assert.doesNotMatch(draft, /<script>/);
  assert.match(draft, /&lt;script&gt;/);
  assert.doesNotMatch(draft, /\[Open this\]\(https:\/\//);
  assert.match(draft, /\\\[Open this\\\]/);
  assert.throws(() => renderMeetingDecisionDraft([]), /Review between one and twelve/);
  assert.throws(() => renderMeetingDecisionDraft(['line\nNew heading']), /Review between one and twelve/);
});
