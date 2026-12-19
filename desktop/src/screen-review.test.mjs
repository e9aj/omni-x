import { strict as assert } from "node:assert";
import { readFileSync } from "node:fs";
import ts from "typescript";

const source = readFileSync(new URL("./screen-review.ts", import.meta.url), "utf8");
const script = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const module = { exports: {} };
new Function("module", "exports", script)(module, module.exports);
const { renderReviewedScreenText, screenNoteMatchesCurrentReview } = module.exports;

const reviewed = "Owner-reviewed λ\nprivate detail [REDACTED]";
const verified = renderReviewedScreenText(reviewed);
assert.equal(screenNoteMatchesCurrentReview(verified, reviewed), true);
assert.equal(screenNoteMatchesCurrentReview(verified, reviewed.replace("λ", "x")), false);
assert.equal(screenNoteMatchesCurrentReview(verified, reviewed.replace("[REDACTED]", "new review")), false);
assert.equal(screenNoteMatchesCurrentReview(verified, ""), false);
assert.equal(screenNoteMatchesCurrentReview("", reviewed), false);
assert.equal(screenNoteMatchesCurrentReview(verified, reviewed.replaceAll("\n", "\r\n")), true);
assert.equal(screenNoteMatchesCurrentReview(verified, reviewed + " changed"), false);
assert.equal(screenNoteMatchesCurrentReview(verified, reviewed), true); // restored exact review
console.log("screen verified-note review checks passed");
