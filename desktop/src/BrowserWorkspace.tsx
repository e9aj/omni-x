import { lazy, Suspense, type FormEvent } from "react";
import { FeatureLoadBoundary } from "./FeatureLoadBoundary";

const LocalHtmlReview = lazy(() => import("./LocalHtmlReview"));
const BrowserPageExcerpt = lazy(() => import("./BrowserPageExcerpt"));

type Props = {
  connected: boolean; browserUrl: string; setBrowserUrl: (value: string) => void;
  browserBusy: boolean; browserClearBusy: boolean; browserCancelBusy: boolean;
  browserRequestId: string; browserMessage: string; browserResult: string;
  browserSourceId: string; browserSourceUrl: string; councilSourceCount: number; studioSaving: boolean;
  fetchPublicPage: (event: FormEvent) => Promise<void>; cancelPublicPage: () => Promise<void>;
  clearBrowserSources: () => Promise<void>; addBrowserSourceToCouncil: () => void;
  stageReviewedLocalDraft: (content: string, title: string) => boolean;
};

export default function BrowserWorkspace({ connected, browserUrl, setBrowserUrl, browserBusy,
  browserClearBusy, browserCancelBusy, browserRequestId, browserMessage, browserResult,
  browserSourceId, browserSourceUrl, councilSourceCount, studioSaving, fetchPublicPage,
  cancelPublicPage, clearBrowserSources, addBrowserSourceToCouncil, stageReviewedLocalDraft }: Props) {
  return (
          <section className="panel panel-browser">
            <p className="eyebrow">Read-only public page</p>
            <h2>Browser</h2>
            <p className="muted">Fetch one public HTTPS page for review. OMNI-X pins DNS, rejects private addresses and redirects, sends no cookies, and does not load scripts or page resources. The destination receives your request only after you approve it in Hands.</p>
            <form className="council-form" onSubmit={fetchPublicPage}>
              <label>Public HTTPS page URL<input type="url" inputMode="url" maxLength={2048} value={browserUrl} onChange={(event) => setBrowserUrl(event.target.value)} placeholder="https://example.org/page" /></label>
              <button type="submit" disabled={!connected || browserBusy || browserClearBusy || !browserUrl.trim()}>{browserBusy ? "Waiting for approval or page response…" : "Request page fetch"}</button>
              {browserRequestId && <button type="button" disabled={browserCancelBusy} onClick={() => void cancelPublicPage()}>{browserCancelBusy ? "Cancelling…" : "Cancel page request"}</button>}
              <button type="button" disabled={!connected || browserBusy || browserClearBusy} onClick={() => void clearBrowserSources()}>{browserClearBusy ? "Clearing cached pages…" : "Clear cached page excerpts"}</button>
            </form>
            <p className="muted">Clear removes in-memory page excerpts from future Council selection. It cannot retract an already submitted Council request or erase a saved output.</p>
            {browserMessage && <p className="muted" role="status" aria-live="polite">{browserMessage}</p>}
            {browserResult && <section className="candidate"><strong>Untrusted page text</strong><pre>{browserResult}</pre><button type="button" disabled={!browserSourceId || councilSourceCount >= 5} onClick={addBrowserSourceToCouncil}>Add fetched excerpt to Council</button>
              {browserSourceId && browserSourceUrl && <FeatureLoadBoundary feature="Page excerpt"><Suspense fallback={<p role="status">Loading local excerpt review…</p>}><BrowserPageExcerpt key={browserSourceId}
                source={{ id: browserSourceId, url: browserSourceUrl, text: browserResult }} disabled={browserBusy || browserClearBusy || studioSaving} onStage={stageReviewedLocalDraft}
              /></Suspense></FeatureLoadBoundary>}
            </section>}
            <FeatureLoadBoundary feature="Local HTML review"><Suspense fallback={<p role="status">Loading local HTML review…</p>}>
              <LocalHtmlReview connected={connected} onStage={stageReviewedLocalDraft} studioBusy={studioSaving} />
            </Suspense></FeatureLoadBoundary>
          </section>
  );
}
