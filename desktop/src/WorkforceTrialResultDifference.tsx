import { compareTrialResultLines } from "./workforce-trial-result-difference";

export function WorkforceTrialResultDifference({ source, proposed }: { source: string; proposed: string }) {
  const lines = compareTrialResultLines(source, proposed);
  return <details className="candidate">
    <summary>Compare exact result lines</summary>
    <p className="muted">This local comparison shows matching and changed lines. Assess quality using the full results.</p>
    {!lines ? <p>The results exceed the line comparison limit. Review the full results separately.</p> :
      <table><thead><tr><th>Line</th><th>Result</th><th>Text</th></tr></thead>
        <tbody>{lines.map((line, index) => <tr key={index}>
          <td>{line.kind === "same" ? `${line.sourceLine} / ${line.proposedLine}` : line.sourceLine ?? line.proposedLine}</td>
          <td>{line.kind === "same" ? "Both" : line.kind === "source" ? "Source only" : "Proposed only"}</td>
          <td><pre>{line.text === "" ? "(empty line)" : line.text.replaceAll("\r", "␍")}</pre></td>
        </tr>)}</tbody>
      </table>}
    <p className="muted">Carriage returns are shown as ␍. Line numbers for matching rows are source / proposed.</p>
  </details>;
}
