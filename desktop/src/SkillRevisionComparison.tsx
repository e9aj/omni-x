import { useMemo } from "react";
import { compareSkillRevision, type SkillRevisionSnapshot } from "./skill-revision-comparison";

export function SkillRevisionComparison({ source, name, description, instructions }: {
  source: SkillRevisionSnapshot; name: string; description: string; instructions: string;
}) {
  const comparison = useMemo(() => {
    try { return compareSkillRevision(source.instructions, instructions); }
    catch { return undefined; }
  }, [source.instructions, instructions]);
  return <section className="candidate" aria-label="Skill revision comparison">
    <h4>Review changes to the saved skill</h4>
    <p>Source {source.name} · manifest SHA-256 <code>{source.sha256}</code>. This comparison stays in this window. Creating a separate draft still requires approval and never enables it.</p>
    <dl>
      <dt>Name</dt><dd>{source.name} → {name.trim() || "Empty"}</dd>
      <dt>Description</dt><dd>{source.description} → {description.trim() || "Empty"}</dd>
    </dl>
    {comparison === undefined ? <p role="alert">The instructions exceed the local comparison limit.</p>
      : comparison === null ? <><p>Too many lines for a line comparison. Review both complete texts.</p>
        <h5>Saved instructions</h5><pre className="skill-file-preview">{source.instructions}</pre>
        <h5>Proposed instructions</h5><pre className="skill-file-preview">{instructions}</pre></>
      : <><p>{comparison.some((line) => line.kind !== "same") ? "Instruction changes are labelled by line." : "Instruction text is unchanged."}</p>
        <div className="skill-file-preview" aria-label="Instruction line comparison">{comparison.map((line, index) =>
          <div key={index}><strong>{line.kind === "added" ? "Added" : line.kind === "removed" ? "Removed" : "Unchanged"}
            {line.oldLine && ` · saved ${line.oldLine}`}{line.newLine && ` · proposed ${line.newLine}`}</strong>
            <pre>{line.text || "(empty line)"}</pre></div>)}</div></>}
  </section>;
}
