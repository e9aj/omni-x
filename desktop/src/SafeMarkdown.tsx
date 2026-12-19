import type { ReactNode } from "react";
import { openingMarkdownFence, readMarkdownCodeBlock } from "./safe-markdown-fence";

function renderMarkdownInline(value: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const tokens = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*)/g;
  let cursor = 0;
  for (const match of value.matchAll(tokens)) {
    const index = match.index ?? 0;
    const token = match[0];
    if (index > cursor) nodes.push(value.slice(cursor, index));
    if (token.startsWith("**")) nodes.push(<strong key={`strong-${index}`}>{token.slice(2, -2)}</strong>);
    else if (token.startsWith("`")) nodes.push(<code key={`code-${index}`}>{token.slice(1, -1)}</code>);
    else nodes.push(<em key={`em-${index}`}>{token.slice(1, -1)}</em>);
    cursor = index + token.length;
  }
  if (cursor < value.length) nodes.push(value.slice(cursor));
  return nodes;
}

export function renderSafeMarkdown(markdown: string): ReactNode[] {
  const lines = markdown.replace(/\r\n?/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  const heading = (line: string) => /^(#{1,3})\s+(.+)$/.exec(line);
  const unordered = (line: string) => /^\s*[-*+]\s+(.+)$/.exec(line);
  const ordered = (line: string) => /^\s*\d{1,3}[.)]\s+(.+)$/.exec(line);
  const quote = (line: string) => /^>\s?(.*)$/.exec(line);
  const isBlockStart = (line: string) => Boolean(heading(line) || unordered(line) || ordered(line) || quote(line) || openingMarkdownFence(line));
  for (let index = 0; index < lines.length;) {
    const line = lines[index];
    if (!line.trim()) { index++; continue; }
    const codeBlock = readMarkdownCodeBlock(lines, index);
    if (codeBlock) {
      index = codeBlock.nextIndex;
      blocks.push(<pre key={`pre-${index}`}><code>{codeBlock.code}</code></pre>);
      continue;
    }
    const headingMatch = heading(line);
    if (headingMatch) {
      const Tag = `h${headingMatch[1].length}` as "h1" | "h2" | "h3";
      blocks.push(<Tag key={`heading-${index}`}>{renderMarkdownInline(headingMatch[2])}</Tag>);
      index++;
      continue;
    }
    const listMatch = unordered(line) ?? ordered(line);
    if (listMatch) {
      const isOrdered = ordered(line) !== null;
      const items: ReactNode[] = [];
      while (index < lines.length) {
        const item = isOrdered ? ordered(lines[index]) : unordered(lines[index]);
        if (!item) break;
        items.push(<li key={`item-${index}`}>{renderMarkdownInline(item[1])}</li>);
        index++;
      }
      const List = isOrdered ? "ol" : "ul";
      blocks.push(<List key={`list-${index}`}>{items}</List>);
      continue;
    }
    const quoteMatch = quote(line);
    if (quoteMatch) {
      const quoted = [quoteMatch[1]];
      index++;
      while (index < lines.length) {
        const continuedQuote = quote(lines[index]);
        if (!continuedQuote) break;
        quoted.push(continuedQuote[1]);
        index++;
      }
      blocks.push(<blockquote key={`quote-${index}`}>{renderMarkdownInline(quoted.join(" "))}</blockquote>);
      continue;
    }
    const paragraph = [line.trim()];
    index++;
    while (index < lines.length && lines[index].trim() && !isBlockStart(lines[index])) paragraph.push(lines[index++].trim());
    blocks.push(<p key={`paragraph-${index}`}>{renderMarkdownInline(paragraph.join(" "))}</p>);
  }
  return blocks;
}
export default function SafeMarkdown({ text }: { text: string }) {
  return <>{renderSafeMarkdown(text)}</>;
}
