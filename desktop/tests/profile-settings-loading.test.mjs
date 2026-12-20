import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createServer } from "vite";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

test("profile settings load on demand and retain their accessible controls", async () => {
  const app = await readFile(new URL("../src/App.tsx", import.meta.url), "utf8");
  assert.match(app, /const ProfileSettings = lazy\(\(\) => import\("\.\/ProfileSettings"\)\)/);
  assert.doesNotMatch(app, /import ProfileSettings from/);
  const server = await createServer({ server: { middlewareMode: true }, appType: "custom" });
  try {
    const { default: ProfileSettings } = await server.ssrLoadModule("/src/ProfileSettings.tsx");
    const noop = () => {};
    const props = {
      profile: { displayName: "Alex", nickname: "", description: "", language: "English (UK)", timeZone: "Europe/London",
        communication: "balanced", assistantBehaviour: "standard", defaultModel: "", defaultReasoning: "standard",
        defaultMode: "FREE", avatar: "initials", avatarBackground: "#303030", picture: "" },
      updateProfile: noop, handleProfilePicture: noop, writingSample: "", setWritingSample: noop,
      learnCommunicationPreference: noop, writingStyleError: "", writingStyleChoice: "balanced",
      setWritingStyleChoice: noop, setWritingStyleDraft: noop, applyLearnedCommunicationPreference: noop,
      writingStyleEnabled: false, setWritingStyleEnabled: noop, clearLearnedWritingStyle: noop,
      changeContentPreference: noop, connected: false, modelsLoading: false, models: [], provider: "",
      openModels: noop, model: "", reasoningSupported: false, applyProfileDefaults: noop,
    };
    const html = renderToStaticMarkup(React.createElement(ProfileSettings, props));
    for (const label of ["Display name", "Profile image", "Communication preference", "Authorised writing sample",
      "Default model", "Default reasoning effort", "Default execution mode", "Apply supported defaults"]) {
      assert.ok(html.includes(label), `Missing ${label}`);
    }
    assert.match(html, /<select disabled=""/);
    assert.match(html, /<button[^>]*disabled=""[^>]*>Apply supported defaults/);
  } finally {
    await server.close();
  }
});
