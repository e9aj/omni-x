import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/App.tsx', import.meta.url), 'utf8');
const app = ts.createSourceFile('App.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);

test('meeting record and decision helpers stay outside the eager application imports', () => {
  const imports = app.statements.filter(ts.isImportDeclaration);
  const meetingImports = imports.filter((node) => /^\.\/meeting-(record|decisions)$/.test(node.moduleSpecifier.text));
  for (const node of meetingImports) {
    assert.equal(node.importClause?.isTypeOnly, true, 'Meeting helpers must be loaded on demand');
  }
  const dynamic = [];
  function visit(node) {
    if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword &&
        node.arguments.length === 1 && ts.isStringLiteral(node.arguments[0])) dynamic.push(node.arguments[0].text);
    ts.forEachChild(node, visit);
  }
  visit(app);
  assert.ok(dynamic.includes('./voice-meeting-tools'));
  assert.ok(dynamic.includes('./meeting-record'), 'Brain meeting reopen must load its parser on demand');
});
