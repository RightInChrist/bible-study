import type { ReadingBody } from "../../api/types";

interface Props {
  body: ReadingBody;
}

const META_KEYS = new Set([
  "english",
  "schema",
  "schema_version",
  "maybe_more_than_the_sentence",
  "legacy_candidate_id",
]);

function textValue(value: unknown): string | null {
  if (typeof value === "string") return value.length > 0 ? value : null;
  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  return null;
}

function isMeaningful(value: unknown): boolean {
  if (value === null || value === undefined) return false;
  if (typeof value === "string") return value.length > 0;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === "object") return Object.keys(value).length > 0;
  return true;
}

function labelForKey(key: string): string {
  if (key === "heard_as") return "Heard as";
  if (key === "grounds") return "Grounds";
  if (key === "unsure") return "Unsure";
  return key.replace(/_/g, " ");
}

function formatUnknown(value: unknown): string {
  const text = textValue(value);
  if (text !== null) return text;
  try {
    const serialized = JSON.stringify(value);
    return serialized ?? String(value);
  } catch {
    return String(value);
  }
}

export function hasReadingNotes(body: ReadingBody | null | undefined): boolean {
  if (!body) return false;
  if (textValue(body.heard_as) !== null) return true;
  if (textValue(body.grounds) !== null) return true;
  if (textValue(body.unsure) !== null) return true;
  if (isMeaningful(body.notes)) return true;
  if (isMeaningful(body.intertexts)) return true;
  return Object.entries(body).some(
    ([key, value]) => !META_KEYS.has(key) && isMeaningful(value),
  );
}

function isReadingNote(value: unknown): value is { label: string; text: string } {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return false;
  }
  const record = value as Record<string, unknown>;
  return typeof record.label === "string" && typeof record.text === "string";
}

function intertextParts(value: unknown): {
  reference: string | null;
  type: string | null;
  note: string | null;
} {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return { reference: null, type: null, note: formatUnknown(value) };
  }
  const record = value as Record<string, unknown>;
  return {
    reference: textValue(record.reference),
    type: textValue(record.type),
    note: textValue(record.note),
  };
}

export function ReadingNotes({ body }: Props) {
  const known = new Set([
    "english",
    "heard_as",
    "grounds",
    "unsure",
    "schema",
    "schema_version",
    "maybe_more_than_the_sentence",
    "legacy_candidate_id",
  ]);
  const heardAs = textValue(body.heard_as);
  const grounds = textValue(body.grounds);
  const unsure = textValue(body.unsure);
  const notes = Array.isArray(body.notes) ? body.notes : [];
  const notesIsList = notes.length > 0 && notes.every(isReadingNote);
  const intertexts = Array.isArray(body.intertexts) ? body.intertexts : [];
  const intertextsIsList = intertexts.length > 0;
  const extras = Object.entries(body).filter(([key, value]) => {
    if (known.has(key)) return false;
    if (key === "notes" && notesIsList) return false;
    if (key === "intertexts" && intertextsIsList) return false;
    return isMeaningful(value);
  });
  return (
    <div className="candidate-list__structured" data-testid="reading-notes">
      {heardAs !== null ? (
        <ReadingSection label="Heard as" testId="reading-note__heard_as">
          {heardAs}
        </ReadingSection>
      ) : null}
      {notesIsList ? (
        <ReadingSection label="Labelled notes" testId="reading-note__notes">
          <ul>
            {notes.map((note, index) => (
              <li key={index}>
                <strong>{note.label}</strong>: {note.text}
              </li>
            ))}
          </ul>
        </ReadingSection>
      ) : null}
      {intertextsIsList ? (
        <ReadingSection label="Intertexts" testId="reading-note__intertexts">
          <ul>
            {intertexts.map((intertext, index) => {
              const parts = intertextParts(intertext);
              return (
                <li key={index}>
                  {parts.reference !== null ? (
                    <strong>{parts.reference}</strong>
                  ) : null}
                  {parts.type !== null ? ` (${parts.type})` : null}
                  {parts.note !== null ? ` — ${parts.note}` : null}
                </li>
              );
            })}
          </ul>
        </ReadingSection>
      ) : null}
      {grounds !== null ? (
        <ReadingSection label="Grounds" testId="reading-note__grounds">
          {grounds}
        </ReadingSection>
      ) : null}
      {unsure !== null ? (
        <ReadingSection label="Unsure" testId="reading-note__unsure">
          {unsure}
        </ReadingSection>
      ) : null}
      {extras.map(([key, value]) => (
        <ReadingSection
          key={key}
          label={labelForKey(key)}
          testId={`reading-note__${key}`}
        >
          {formatUnknown(value)}
        </ReadingSection>
      ))}
    </div>
  );
}

interface SectionProps {
  label: string;
  testId: string;
  children: React.ReactNode;
}

function ReadingSection({ label, testId, children }: SectionProps) {
  return (
    <div className="candidate-list__section" data-testid={testId}>
      <div className="candidate-list__section-label">{label}</div>
      <div className="candidate-list__section-body">{children}</div>
    </div>
  );
}
