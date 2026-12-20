import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/App.tsx', import.meta.url), 'utf8');
const app = ts.createSourceFile('App.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);

test('Goal-only review helpers are not eager application imports', () => {
  for (const node of app.statements.filter(ts.isImportDeclaration)) {
    assert.ok(!/^\.\/goal-(prerequisite-review|preview-integrity)$/.test(node.moduleSpecifier.text) || node.importClause?.isTypeOnly,
      'Goal review helpers must load on Task Queue navigation');
  }
  const imports = [];
  function visit(node) {
    if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword &&
        node.arguments.length === 1 && ts.isStringLiteral(node.arguments[0])) imports.push(node.arguments[0].text);
    ts.forEachChild(node, visit);
  }
  visit(app);
  assert.ok(imports.includes('./goal-workspace-tools'));
});
