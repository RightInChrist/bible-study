/**
 * Unit tests for the rank-page CandidateCard component.
 *
 * - Renders translation provenance ("BSB · 5:3").
 * - Renders Claude provenance with the five-tuple identity.
 * - Hide button disabled for translation cards (open-source can't be hidden).
 * - Tie toggle calls onToggleTie.
 */
import { describe, it, expect, vi } from "vitest";
import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import {
  CandidateCard,
  cardText,
} from "../src/components/rank/CandidateCard";
import type {
  AvailableCandidate,
  RankingEntry,
} from "../src/api/types";
import { renderWithProviders } from "./test-utils";

function noop(): void {
  return;
}

const TRANSLATION_ENTRY: RankingEntry = {
  position: 1,
  rank: 1,
  tied_with_above: false,
  candidate_ref: { kind: "translation", name: "BSB", verse_range: "5:3" },
};
const TRANSLATION_CARD: AvailableCandidate = {
  kind: "translation",
  name: "BSB",
  verse_range: "5:3",
  text: "Blessed are the poor in spirit, for theirs is the kingdom of heaven.",
};

const CLAUDE_ENTRY: RankingEntry = {
  position: 2,
  rank: 2,
  tied_with_above: false,
  candidate_ref: { kind: "claude", candidate_id: 99 },
};
const CLAUDE_CARD: AvailableCandidate = {
  kind: "claude",
  candidate: {
    candidate_id: 99,
    sentence_id: "mat-5-3",
    style_prompt_version: "first-century-jewish-v1",
    source_set_id: "BOTH_GREEK",
    model: "claude-opus-4-7+xhigh",
    generated_at: "2026-05-05T12:00:00Z",
    candidate_text: "Honored are those poor at the level of breath …",
    source_snapshot_hash: "deadbeef",
    hidden_bool: false,
    sources_seen: ["SBLGNT", "Byzantine", "BSB (neighbour context)"],
  },
};

function claudeCard(candidateText: string): AvailableCandidate {
  return {
    kind: "claude",
    candidate: {
      candidate_id: 99,
      sentence_id: "mat-5-3",
      style_prompt_version: "first-century-jewish-v1",
      source_set_id: "BOTH_GREEK",
      model: "claude-opus-4-7+xhigh",
      generated_at: "2026-05-05T12:00:00Z",
      candidate_text: candidateText,
      source_snapshot_hash: "deadbeef",
      hidden_bool: false,
      sources_seen: ["SBLGNT", "Byzantine", "BSB (neighbour context)"],
    },
  };
}

function renderCard(
  card: AvailableCandidate,
  entry: RankingEntry = CLAUDE_ENTRY,
  onDragStart: () => void = noop,
) {
  return renderWithProviders(
    <CandidateCard
      entry={entry}
      card={card}
      isFocused={false}
      onFocus={noop}
      onToggleTie={noop}
      onHide={noop}
      onDragStart={onDragStart}
      onDragOver={() => undefined}
      onDrop={noop}
      onDragEnd={noop}
    />,
  );
}

const STRUCTURED_JSON = JSON.stringify({
  english: "Blessed are those who are poor at the level of breath.",
  underlying_hypothesis: "Aramaic 'ṭuvayhon le-meskinai b-ruḥa'",
  cultural_notes:
    "Beatitudes are honor-claims pronounced over a marginalised group.",
  intertexts: [
    {
      reference: "Isa 61:1",
      type: "allusion",
      note: "Servant-song echo of preaching to the poor.",
    },
  ],
  audience: "the gathered crowd including disciples",
  pragmatic_act: "pronouncing a blessing on a marginal group",
  confidence: "Substrate is well-attested.",
});

describe("CandidateCard (rank)", () => {
  it("renders translation provenance footer", () => {
    renderWithProviders(
      <CandidateCard
        entry={TRANSLATION_ENTRY}
        card={TRANSLATION_CARD}
        isFocused={false}
        onFocus={noop}
        onToggleTie={noop}
        onHide={noop}
        onDragStart={noop}
        onDragOver={() => undefined}
        onDrop={noop}
        onDragEnd={noop}
      />,
    );
    expect(screen.getByText("BSB · 5:3")).toBeInTheDocument();
  });

  it("renders Claude provenance with the full five-tuple identity", () => {
    renderWithProviders(
      <CandidateCard
        entry={CLAUDE_ENTRY}
        card={CLAUDE_CARD}
        isFocused={false}
        onFocus={noop}
        onToggleTie={noop}
        onHide={noop}
        onDragStart={noop}
        onDragOver={() => undefined}
        onDrop={noop}
        onDragEnd={noop}
      />,
    );
    expect(
      screen.getByText(
        /claude · first-century-jewish-v1 · BOTH_GREEK/,
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /claude-opus-4-7\+xhigh · 2026-05-05T12:00:00Z/,
      ),
    ).toBeInTheDocument();
    expect(screen.getByTestId("rank-card-sources-seen")).toHaveTextContent(
      "sources seen: SBLGNT, Byzantine, BSB (neighbour context)",
    );
  });

  it("disables the hide button for translation cards", () => {
    renderWithProviders(
      <CandidateCard
        entry={TRANSLATION_ENTRY}
        card={TRANSLATION_CARD}
        isFocused={false}
        onFocus={noop}
        onToggleTie={noop}
        onHide={noop}
        onDragStart={noop}
        onDragOver={() => undefined}
        onDrop={noop}
        onDragEnd={noop}
      />,
    );
    expect(screen.getByTestId("rank-card__hide")).toBeDisabled();
  });

  it("calls onToggleTie when the tie button is clicked", async () => {
    const onToggleTie = vi.fn();
    renderWithProviders(
      <CandidateCard
        entry={CLAUDE_ENTRY}
        card={CLAUDE_CARD}
        isFocused={false}
        onFocus={noop}
        onToggleTie={onToggleTie}
        onHide={noop}
        onDragStart={noop}
        onDragOver={() => undefined}
        onDrop={noop}
        onDragEnd={noop}
      />,
    );
    await userEvent.click(screen.getByTestId("rank-card__tie"));
    expect(onToggleTie).toHaveBeenCalledOnce();
  });

  it("calls onHide for Claude cards (hide button enabled)", async () => {
    const onHide = vi.fn();
    renderWithProviders(
      <CandidateCard
        entry={CLAUDE_ENTRY}
        card={CLAUDE_CARD}
        isFocused={false}
        onFocus={noop}
        onToggleTie={noop}
        onHide={onHide}
        onDragStart={noop}
        onDragOver={() => undefined}
        onDrop={noop}
        onDragEnd={noop}
      />,
    );
    const hideBtn = screen.getByTestId("rank-card__hide");
    expect(hideBtn).not.toBeDisabled();
    await userEvent.click(hideBtn);
    expect(onHide).toHaveBeenCalledOnce();
  });

  it("shows a structured candidate's English and puts notes in a closed details", async () => {
    renderCard(claudeCard(STRUCTURED_JSON));
    const card = screen.getByTestId("rank-card");
    expect(
      screen.getByText("Blessed are those who are poor at the level of breath."),
    ).toBeInTheDocument();
    expect(card.textContent).not.toContain('"english"');
    expect(card.textContent).not.toContain("{");
    expect(card.textContent).not.toContain("cultural_notes");

    const summary = screen.getByText("Notes");
    const details = summary.closest("details");
    expect(details).not.toBeNull();
    expect(details).not.toHaveAttribute("open");
    expect(details?.textContent).not.toContain(
      "Blessed are those who are poor at the level of breath.",
    );

    await userEvent.click(summary);
    expect(details).toHaveAttribute("open");
    expect(screen.getByTestId("candidate-structured__cultural")).toHaveTextContent(
      /honor-claims/,
    );
    expect(screen.getByTestId("candidate-structured__intertexts")).toHaveTextContent(
      /Isa 61:1/,
    );
  });

  it("renders a plain-text Claude candidate without a details block", () => {
    const card = claudeCard("Honored are those poor at the level of breath …");
    expect(cardText(card)).toBe("Honored are those poor at the level of breath …");
    renderCard(card);
    expect(
      screen.getByText("Honored are those poor at the level of breath …"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Notes")).not.toBeInTheDocument();
    expect(screen.getByTestId("rank-card").querySelector("details")).toBeNull();
  });

  it("omits the details block when a structured candidate has no extra fields", () => {
    renderCard(claudeCard(JSON.stringify({ english: "Only the English." })));
    expect(screen.getByText("Only the English.")).toBeInTheDocument();
    expect(screen.queryByText("Notes")).not.toBeInTheDocument();
    expect(screen.getByTestId("rank-card").querySelector("details")).toBeNull();
  });

  it("does not throw when structured notes fields are malformed", () => {
    const malformed = JSON.stringify({
      english: "Still readable English.",
      underlying_hypothesis: ["not", "a", "string"],
      cultural_notes: { not: "a string" },
      intertexts: "not an array",
      audience: 42,
      pragmatic_act: null,
      confidence: true,
    });
    expect(() => renderCard(claudeCard(malformed))).not.toThrow();
    expect(screen.getByText("Still readable English.")).toBeInTheDocument();
    expect(screen.queryByText("Notes")).not.toBeInTheDocument();
    expect(screen.getByTestId("rank-card").querySelector("details")).toBeNull();
  });

  it("skips malformed intertexts while still showing valid notes", async () => {
    const mixed = JSON.stringify({
      english: "Mixed validity.",
      cultural_notes: "A real cultural note.",
      intertexts: { reference: "Isa 61:1" },
    });
    renderCard(claudeCard(mixed));
    const details = screen.getByText("Notes").closest("details");
    expect(details).not.toBeNull();
    expect(screen.getByTestId("candidate-structured__cultural")).toHaveTextContent(
      /A real cultural note/,
    );
    expect(
      screen.queryByTestId("candidate-structured__intertexts"),
    ).not.toBeInTheDocument();
  });

  it("keeps Enter and Space on the notes summary from reaching a window keydown listener", async () => {
    const windowListener = vi.fn();
    window.addEventListener("keydown", windowListener);
    try {
      renderCard(claudeCard(STRUCTURED_JSON));
      const summary = screen.getByText("Notes");
      summary.focus();
      await userEvent.keyboard("{Enter}");
      expect(windowListener).not.toHaveBeenCalled();
      await userEvent.keyboard(" ");
      expect(windowListener).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener("keydown", windowListener);
    }
  });

  it("does not start a card drag from the notes summary", async () => {
    const onDragStart = vi.fn();
    renderCard(claudeCard(STRUCTURED_JSON), CLAUDE_ENTRY, onDragStart);
    const card = screen.getByTestId("rank-card");
    const summary = screen.getByText("Notes");
    fireEvent.mouseDown(summary);
    fireEvent.dragStart(card);
    expect(onDragStart).not.toHaveBeenCalled();
    fireEvent.mouseUp(summary);
    fireEvent.dragStart(card);
    expect(onDragStart).toHaveBeenCalledOnce();

    const details = summary.closest("details");
    expect(details).not.toHaveAttribute("open");
    await userEvent.click(summary);
    expect(details).toHaveAttribute("open");
    expect(onDragStart).toHaveBeenCalledOnce();
  });
});
