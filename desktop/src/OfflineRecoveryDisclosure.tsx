import { lazy, Suspense, useState } from "react";
import { FeatureLoadBoundary } from "./FeatureLoadBoundary";

const OfflineRecoveryReview = lazy(() => import("./OfflineRecoveryReview"));

/** Keep the optional checklist and draft export off healthy startup. */
export default function OfflineRecoveryDisclosure(props: {
  connected: boolean;
  onCheck: () => Promise<boolean | undefined>;
  draft?: string;
}) {
  const [requested, setRequested] = useState(false);
  return <details className="candidate" aria-label="Local connection recovery"
    onToggle={(event) => { if (event.currentTarget.open) setRequested(true); }}>
    <summary>Local connection recovery</summary>
    {requested && <FeatureLoadBoundary feature="Local connection recovery">
      <Suspense fallback={<p role="status">Loading local recovery…</p>}>
        <OfflineRecoveryReview {...props} />
      </Suspense>
    </FeatureLoadBoundary>}
  </details>;
}
