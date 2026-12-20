import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: "custom" });
try {
  const { default: SecurityView } = await server.ssrLoadModule("/src/SecurityView.tsx");
  const props = {
    status: { connected: false }, securityMethods: [], securityAssessments: [],
    securityTitle: "", securityTargets: "", securityAssessmentId: "",
    securityEngagement: "internal", securityAuthAttested: false,
    securityFindingTitle: "", securityFindingSeverity: "medium", securityFindingTarget: "",
    securityFindingSource: "", securityFindingSummary: "", securityFindingRecommendation: "",
    securitySourcePath: "", securitySourceDirectory: "", securitySecretPath: "", securitySecretDirectory: "",
  };
  const html = renderToStaticMarkup(createElement(SecurityView, props));
  assert.match(html, /Defensive security assessment workspace/);
  assert.match(html, /Connect the local runtime/);
  assert.match(html, /Create local assessment record/);
  assert.match(html, /No local security assessments have been recorded/);
  assert.match(html, /<button[^>]*disabled=""[^>]*>Create local assessment record/);
  const assessment = {
    id: "local-1", title: "<private>", engagement: "internal", state: "draft",
    targets: ["workspace://current"], methods: ["source_review"], findings: [], events: [], created: 1,
  };
  const selected = renderToStaticMarkup(createElement(SecurityView, {
    ...props, securityAssessments: [assessment], selectedSecurityAssessment: assessment,
    securityAssessmentId: assessment.id,
  }));
  assert.match(selected, /&lt;private&gt;/);
  assert.match(selected, /Authorise draft assessment/);
  assert.match(selected, /No assessment is running in the background/);
  console.log("Security workspace rendering checks passed");
} finally {
  await server.close();
}
