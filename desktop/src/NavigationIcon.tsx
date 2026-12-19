import type { ReactNode } from "react";

// React elements are immutable. Build the complete SVG catalogue once, rather than
// rebuilding every icon for every navigation item and each workspace render.
export function createNavigationIconPaths(): Record<string, ReactNode> {
  return {
    chat: <><path d="M4 5.5h16v11H9l-5 3v-14Z"/><path d="M8 9h8M8 13h5"/></>,
    team: <><circle cx="9" cy="8" r="3"/><path d="M3.5 20c.5-3.3 2.3-5 5.5-5s5 1.7 5.5 5M16 5.5a3 3 0 0 1 0 5.8M17 15c2.2.3 3.4 1.9 3.7 4.5"/></>,
    layers: <><path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5M3 16l9 5 9-5"/></>,
    workflow: <><circle cx="6" cy="5" r="2"/><circle cx="18" cy="19" r="2"/><circle cx="6" cy="19" r="2"/><path d="M6 7v10m2 2h8M8 5h5a5 5 0 0 1 5 5v7"/></>,
    brain: <><path d="M12 4a3 3 0 0 0-5.8 1.2A3.5 3.5 0 0 0 5 12a3.5 3.5 0 0 0 2.3 6.8A3 3 0 0 0 12 20V4Zm0 0a3 3 0 0 1 5.8 1.2A3.5 3.5 0 0 1 19 12a3.5 3.5 0 0 1-2.3 6.8A3 3 0 0 1 12 20"/><path d="M8 9h2m4 4h2m-7 3h2"/></>,
    hand: <><path d="M5 12V7a1.5 1.5 0 0 1 3 0v4-6a1.5 1.5 0 0 1 3 0v6-5a1.5 1.5 0 0 1 3 0v5-3a1.5 1.5 0 0 1 3 0v7c0 4-2 6-6 6h-1c-2 0-3.5-1-5-3l-2-3a1.5 1.5 0 0 1 2-2l2 2"/></>,
    browser: <><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M7 6.5h.01M10 6.5h.01M7 13h10M7 16h7"/></>,
    shield: <><path d="M12 3 20 6v5c0 5-3.5 8-8 10-4.5-2-8-5-8-10V6l8-3Z"/><path d="m9 12 2 2 4-4"/></>,
    plug: <><path d="M9 7V3m6 4V3M7 7h10v4a5 5 0 0 1-5 5v5m-4-14v4a4 4 0 0 0 8 0V7"/></>,
    extension: <><path d="M4 4h6v4a2 2 0 1 0 4 0V4h6v6h-4a2 2 0 1 0 0 4h4v6h-6v-4a2 2 0 1 0-4 0v4H4v-6h4a2 2 0 1 0 0-4H4V4Z"/></>,
    control: <><circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><path d="m12 12 6-6m-3 0h3v3"/></>,
    council: <><path d="M12 3 3 8l9 5 9-5-9-5Z"/><path d="m3 12 9 5 9-5m-18 4 9 5 9-5"/></>,
    models: <><path d="M3 18V6m6 12V9m6 9V4m6 14v-7"/></>,
    voice: <><rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0m-7 7v3m-4 0h8"/></>,
    settings: <><circle cx="12" cy="12" r="3"/><path d="m19.4 15 .1.1 1.3 1-1.4 2.4-1.6-.6a8 8 0 0 1-1.5.9L16 20.5h-3l-.4-1.7a8 8 0 0 1-1.5-.9l-1.6.6-1.4-2.4 1.3-1a7 7 0 0 1 0-1.8l-1.3-1 1.4-2.4 1.6.6a8 8 0 0 1 1.5-.9L13 4.5h3l.4 1.7a8 8 0 0 1 1.5.9l1.6-.6 1.4 2.4-1.3 1a7 7 0 0 1-.2 1.8Z" transform="translate(-1 -1)"/></>,
    plus: <><path d="M12 5v14M5 12h14"/></>,
    chevron: <path d="m8 10 4 4 4-4"/>,
  };
}

const paths = createNavigationIconPaths();

export default function Icon({ name, size = 18 }: { name: string; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">{paths[name] ?? paths.chat}</svg>;
}
