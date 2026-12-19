import assert from "node:assert/strict";
import test from "node:test";
import { confirmScreenHandoffReview, prepareScreenHandoffReview } from "./screen-handoff-review.ts";
import { renderScreenChatBlock } from "./screen-chat-draft.ts";
import { prepareReviewedScreenStudioDraft } from "./screen-review.ts";

test("previews the exact local destination fragment without changing the source", () => {
  const text = "Example\n``` quoted";
  const chat = prepareScreenHandoffReview(text, 3, "chat");
  const studio = prepareScreenHandoffReview(text, 3, "studio");
  assert.equal(chat.payload, renderScreenChatBlock(text));
  assert.equal(studio.payload, prepareReviewedScreenStudioDraft(text).content);
  assert.equal(confirmScreenHandoffReview(chat, text, 3, "chat"), true);
  assert.equal(confirmScreenHandoffReview(studio, text, 3, "studio"), true);
});

test("changed text, screenshot revision, destination or payload invalidates review", () => {
  const review = prepareScreenHandoffReview("Example", 4, "studio");
  assert.equal(confirmScreenHandoffReview(review, "Changed", 4, "studio"), false);
  assert.equal(confirmScreenHandoffReview(review, "Example", 5, "studio"), false);
  assert.equal(confirmScreenHandoffReview(review, "Example", 4, "chat"), false);
  assert.equal(confirmScreenHandoffReview({ ...review, payload: "Changed" }, "Example", 4, "studio"), false);
  assert.throws(() => prepareScreenHandoffReview("", 4, "studio"));
  assert.throws(() => prepareScreenHandoffReview("x".repeat(20_001), 4, "chat"));
  assert.throws(() => prepareScreenHandoffReview("Example", -1, "chat"));
});
