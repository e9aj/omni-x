import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

// Guard the scheduling boundary in the actual component. These checks do not
// claim a native startup timing improvement.
const source = ts.createSourceFile("App.tsx", readFileSync(new URL("./App.tsx", import.meta.url), "utf8"),
  ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
const effects = [];
function visit(node) {
  if (ts.isCallExpression(node) && node.expression.getText(source) === "useEffect" && node.arguments.length >= 2) {
    effects.push({ body: node.arguments[0].getText(source), dependencies: node.arguments[1].getText(source) });
  }
  ts.forEachChild(node, visit);
}
visit(source);

function effectFor(command) {
  const matches = effects.filter(({ body }) => body.includes(`"${command}"`));
  assert.equal(matches.length, 1, command);
  return matches[0];
}

test("selected conversation remains loading until its deferred read completes", () => {
  const { body, dependencies } = effectFor("backend_session");
  const loading = body.indexOf("setSessionLoading(true)");
  const gate = body.indexOf("if (!chatHydrationReady) return");
  const read = body.indexOf('"backend_session"');
  assert.ok(loading >= 0 && loading < gate && gate < read);
  assert.ok(body.includes("finally") && body.includes("setSessionLoading(false)"));
  assert.ok(dependencies.includes("chatHydrationReady"));
});

test("queue and conversation list reads wait for the accessible Chat frame", () => {
  for (const [command, gate, dependency] of [
    ["backend_session_queue", "!status.connected || !chatHydrationReady", "chatHydrationReady"],
    ["backend_sessions", "!chatStartupReady", "chatStartupReady"],
  ]) {
    const { body, dependencies } = effectFor(command);
    assert.ok(body.indexOf(gate) >= 0 && body.indexOf(gate) < body.indexOf(`"${command}"`));
    assert.ok(dependencies.includes(dependency));
  }
});

test("compact suggestions do not load their chunk or request state before the Chat frame", () => {
  const guards = [];
  function findCompact(node) {
    if (ts.isJsxSelfClosingElement(node) && node.tagName.getText(source) === "ProactiveAssistance" &&
        node.attributes.properties.some((attribute) => ts.isJsxAttribute(attribute) && attribute.name.getText(source) === "compact")) {
      let parent = node.parent;
      while (parent && !ts.isJsxExpression(parent)) parent = parent.parent;
      guards.push(parent?.expression?.getText(source) ?? "");
    }
    ts.forEachChild(node, findCompact);
  }
  findCompact(source);
  assert.equal(guards.length, 1);
  assert.match(guards[0], /!booting\s*&&\s*status\.connected\s*&&\s*chatHydrationReady\s*&&/);
  assert.match(source.text, /const chatHydrationReady = chatStartupReady \|\| section !== "Chat"/);
});
