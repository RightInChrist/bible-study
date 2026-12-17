/**
 * The sources a Claude candidate's stored snapshot shows the agent
 * actually saw (D2). Rendered next to the source-set label in the
 * reader candidate list and rank cards.
 */
interface Props {
  sources: string[];
  testId: string;
}

export function SourcesSeen({ sources, testId }: Props) {
  return (
    <span className="sources-seen" data-testid={testId}>
      sources seen: {sources.length > 0 ? sources.join(", ") : "none"}
    </span>
  );
}
