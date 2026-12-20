import { parseGatewayAdmission, type GatewayAdmissionStatus } from "./gateway-admission-review";

const descriptions: Record<GatewayAdmissionStatus, string> = {
  unavailable: "The gateway catalogue could not be checked.",
  authentication_required: "The gateway requires authentication before its catalogue can be checked.",
  no_selection: "No valid model is selected.",
  not_listed: "The selected model is absent from the current catalogue.",
  ambiguous: "The selected model appears more than once. Its price cannot be established.",
  zero_price_unverified: "The selected entry does not establish zero pricing.",
  advertised_free: "The current catalogue uniquely advertises the selected model as free.",
};

export default function GatewayAdmissionReview({ snapshot, selected }: { snapshot: unknown; selected: string }) {
  const review = parseGatewayAdmission(snapshot);
  if (!review || review.selected !== selected) {
    return <p role="status">The catalogue review is out of date. Refresh models to review the current selection.</p>;
  }
  return <section aria-label="Gateway Strict Free catalogue review">
    <h3>Strict Free catalogue review</h3>
    <p role="status">{descriptions[review.status]} {review.savedFree
      ? "The saved routing list includes this model."
      : "The saved routing list does not include this model."}</p>
    <p className="muted">This is a catalogue snapshot, not a billing guarantee. Strict Free checks the current gateway entry again before inference. This review sends no inference request.</p>
    {review.alternatives.length > 0 && <>
      <p>Other uniquely advertised free entries in this snapshot{review.truncated ? " (first 20)" : ""} are listed below. Select an entry in the model list to change the saved routing list.</p>
      <ul>{review.alternatives.map(id => <li key={id}><code>{id}</code></li>)}</ul>
    </>}
  </section>;
}
