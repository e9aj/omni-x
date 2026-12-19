import assert from 'node:assert/strict';
import { createServer } from 'vite';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

// SSR tests load one component directly and do not need a background browser
// dependency scan, which can race server.close() after the assertions finish.
const server = await createServer({ configFile: false, optimizeDeps: { noDiscovery: true, include: [] },
  server: { middlewareMode: true }, appType: 'custom' });
try {
  const { default: SafeMarkdown } = await server.ssrLoadModule('/src/SafeMarkdown.tsx');
  const html = renderToStaticMarkup(createElement(SafeMarkdown, {
    text: '# Title\n\n<script>alert(1)</script>\n\n~~~text\n## Forged\n~~~\n\n- **First**\n- Second',
  }));
  assert.match(html, /<h1>Title<\/h1>/);
  assert.match(html, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /<pre><code>## Forged<\/code><\/pre>/);
  assert.match(html, /<li><strong>First<\/strong><\/li>/);
  console.log('Safe Markdown rendering checks passed');
} finally {
  await server.close();
}
