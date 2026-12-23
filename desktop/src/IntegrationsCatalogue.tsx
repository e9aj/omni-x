import { lazy, Suspense } from "react";
import { FeatureLoadBoundary } from "./FeatureLoadBoundary";

const IntegrationHistory = lazy(() => import("./IntegrationHistory").then((module) => ({ default: module.IntegrationHistory })));

export type IntegrationItem = {
  name: string;
  kind: string;
  interface: string;
  credentials: string[];
  permissions: string[];
  dependencies: string[];
  endpoints: string[];
  installed: boolean;
  enabled: boolean;
  revoked: boolean;
  configured: boolean;
  version: string;
  health: { healthy: boolean; status?: string; error?: string };
};

type Props = {
  integrations: IntegrationItem[]; connected: boolean; modelsError: unknown;
  integrationQuery: string; setIntegrationQuery: (value: string) => void;
  setIntegration: (name: string, action: "install" | "enable" | "disable" | "revoke") => Promise<void>;
};

export default function IntegrationsCatalogue({ integrations, connected, modelsError, integrationQuery, setIntegrationQuery, setIntegration }: Props) {
  const matchingIntegrations = integrations.filter((item) => `${item.name} ${item.kind} ${item.interface}`.toLowerCase().includes(integrationQuery.trim().toLowerCase()));
  return <>
            <p className="eyebrow">
              Disabled by default
            </p>
            <h2>Integrations</h2>
            <p className="muted">
              Integrations are disabled by default. Review and enable each one
              explicitly; this screen does not connect services or reveal credentials.
            </p>
            {integrations.length > 0 && <label className="catalogue-search">Search integrations<input value={integrationQuery} onChange={(event) => setIntegrationQuery(event.target.value)} placeholder="Name or category" /></label>}
            {integrations.length === 0 ? (
              <p className="muted">{!connected ? "Connect the local runtime to load integrations." : modelsError ? "Integrations may be incomplete." : "No catalogue entries available."}</p>
            ) : matchingIntegrations.length === 0 ? (
              <p className="muted">No integrations match this search.</p>
            ) : (
              <div className="integration-list">{matchingIntegrations.map((item) => (
                <article className="candidate integration-card" key={item.name}>
                  <strong>{item.name}</strong>
                  <span>
                    {item.kind} · {item.interface} ·{" "}
                    {item.health.status ||
                      (item.health.healthy ? "healthy" : "unhealthy")}
                  </span>
                  <small>
                    {item.credentials.length
                      ? `Credentials: ${item.credentials.join(", ")}`
                      : "No credentials declared"}{" "}
                    ·{" "}
                    {item.permissions.length
                      ? `Permissions: ${item.permissions.join(", ")}`
                      : "No permissions declared"}
                  </small>
                  <div>
                    {!item.installed && (
                      <button
                        disabled={!connected}
                        onClick={() =>
                          void setIntegration(item.name, "install")
                        }
                      >
                        Record install
                      </button>
                    )}
                    {item.installed && !item.enabled && !item.revoked && (
                      <button
                        disabled={!connected}
                        onClick={() => void setIntegration(item.name, "enable")}
                      >
                        Enable
                      </button>
                    )}
                    {item.enabled && (
                      <button
                        disabled={!connected}
                        onClick={() =>
                          void setIntegration(item.name, "disable")
                        }
                      >
                        Disable
                      </button>
                    )}
                    {!item.revoked && (
                      <button
                        disabled={!connected}
                        onClick={() => void setIntegration(item.name, "revoke")}
                      >
                        Revoke
                      </button>
                    )}
                  </div>
                  <FeatureLoadBoundary feature="Integration history"><Suspense fallback={<p role="status">Loading history controls…</p>}><IntegrationHistory name={item.name} connected={connected} /></Suspense></FeatureLoadBoundary>
                </article>
              ))}</div>
            )}
  </>;
}
