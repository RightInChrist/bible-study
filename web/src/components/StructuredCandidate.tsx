import type { FirstCenturyJewishCandidate } from "../api/types";

export function hasStructuredSections(
  candidate: FirstCenturyJewishCandidate,
): boolean {
  return Boolean(
    candidate.underlying_hypothesis ||
      candidate.cultural_notes ||
      candidate.audience ||
      candidate.pragmatic_act ||
      candidate.confidence ||
      (Array.isArray(candidate.intertexts) &&
        candidate.intertexts.length > 0),
  );
}

interface Props {
  candidate: FirstCenturyJewishCandidate;
  showEnglish?: boolean;
}

export function StructuredCandidate({ candidate, showEnglish = true }: Props) {
  const intertexts = Array.isArray(candidate.intertexts)
    ? candidate.intertexts
    : [];
  return (
    <div
      className="candidate-list__structured"
      data-testid="candidate-structured"
    >
      {showEnglish ? (
        <div className="candidate-list__english">{candidate.english}</div>
      ) : null}
      {candidate.underlying_hypothesis ? (
        <Section
          label="Underlying-language hypothesis"
          testId="candidate-structured__underlying"
        >
          {candidate.underlying_hypothesis}
        </Section>
      ) : null}
      {candidate.cultural_notes ? (
        <Section label="Cultural notes" testId="candidate-structured__cultural">
          {candidate.cultural_notes}
        </Section>
      ) : null}
      {intertexts.length > 0 ? (
        <Section label="Intertexts" testId="candidate-structured__intertexts">
          <ul>
            {intertexts.map((it, i) => (
              <li key={i}>
                {it.reference ? <strong>{it.reference}</strong> : null}
                {it.type ? ` (${it.type})` : null}
                {it.note ? ` — ${it.note}` : null}
              </li>
            ))}
          </ul>
        </Section>
      ) : null}
      {candidate.audience ? (
        <Section label="Audience" testId="candidate-structured__audience">
          {candidate.audience}
        </Section>
      ) : null}
      {candidate.pragmatic_act ? (
        <Section
          label="Pragmatic act"
          testId="candidate-structured__pragmatic"
        >
          {candidate.pragmatic_act}
        </Section>
      ) : null}
      {candidate.confidence ? (
        <Section
          label="Confidence"
          testId="candidate-structured__confidence"
        >
          {candidate.confidence}
        </Section>
      ) : null}
    </div>
  );
}

interface SectionProps {
  label: string;
  testId: string;
  children: React.ReactNode;
}

function Section({ label, testId, children }: SectionProps) {
  return (
    <div className="candidate-list__section" data-testid={testId}>
      <div className="candidate-list__section-label">{label}</div>
      <div className="candidate-list__section-body">{children}</div>
    </div>
  );
}
