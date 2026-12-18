/**
 * Per-sentence ranking surface (Designer Flow 5).
 *
 * Loads `GET /sentences/{id}/parallel` for the reference strip and
 * `GET /sentences/{id}/ranking` for the available cards + saved entries
 * + notes + hidden combos.
 *
 * State machine:
 *   - `draftEntries` is what the user is editing (drag-reorder, ties).
 *   - `draftNotes` is the textarea contents.
 *   - `serverVersion` is the OCC token from the last successful read or
 *     write; sent as `If-Match` on the next save.
 *   - `conflict` is set when a save returns 409; clears when the user
 *     chooses Discard or Reapply.
 *
 * Wrapped in `<AuthOnly>` so the static export tree-shakes the rank
 * page out — ranking is an authoring surface, not a public read view.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { ApiError } from "../api/client";
import {
  useHideCombo,
  useHideRecipe,
  useRanking,
  useSaveRanking,
  useSentenceParallel,
  useSentencesByChapter,
  useTieBreak,
  useUnhideCombo,
  useUnhideRecipe,
} from "../api/hooks";
import type {
  AvailableCandidate,
  CandidateResponseRef,
  HiddenCombo,
  HiddenRecipe,
  RankingEntry,
  RankingResponse,
  SentenceListItem,
  SentenceParallelResponse,
} from "../api/types";
import { AuthOnly } from "../components/AuthOnly";
import { ChapterNav } from "../components/ChapterNav";
import { cardText } from "../components/rank/CandidateCard";
import {
  buildCardLookup,
  candidateRefForCard,
  candidateRefKey,
  CandidateList,
  entryForCard,
  moveEntry,
  normalizeEntries,
} from "../components/rank/CandidateList";
import { ConflictModal, type ConflictPayload } from "../components/rank/ConflictModal";
import { comboIdFor, HiddenList } from "../components/rank/HiddenList";
import { KeyboardHelp } from "../components/rank/KeyboardHelp";
import { NotesField } from "../components/rank/NotesField";
import {
  candidateResponseRefLabel,
  toRequestCandidateRef,
} from "../components/rank/reading";
import { ReferenceStrip } from "../components/rank/ReferenceStrip";
import { SaveBar } from "../components/rank/SaveBar";
import {
  TieBreakControl,
  type TieBreakOption,
  type TieBreakResultView,
} from "../components/rank/TieBreakControl";
import { UnrankedList } from "../components/rank/UnrankedList";
import { isButtonLikeTarget, isEditableTarget } from "../lib/keyboard";

interface ParsedId {
  chapter: number | null;
  raw: string;
}

function parseSentenceId(id: string | undefined): ParsedId {
  if (!id) return { chapter: null, raw: "" };
  const match = /^mat-(\d+)-(\d+)$/.exec(id);
  if (!match) return { chapter: null, raw: id };
  const chapter = Number.parseInt(match[1] ?? "0", 10);
  if (!Number.isInteger(chapter) || chapter < 1 || chapter > 28) {
    return { chapter: null, raw: id };
  }
  return { chapter, raw: id };
}

function entriesEqual(a: RankingEntry[], b: RankingEntry[]): boolean {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    const ea = a[i];
    const eb = b[i];
    if (ea.position !== eb.position) return false;
    if (ea.rank !== eb.rank) return false;
    if (ea.tied_with_above !== eb.tied_with_above) return false;
    if (candidateRefKey(ea.candidate_ref) !== candidateRefKey(eb.candidate_ref)) return false;
  }
  return true;
}

type ComboIdentity = {
  style_prompt_version: string;
  source_set_id: string;
  model: string;
};

function comboKey(combo: ComboIdentity): string {
  return `${combo.style_prompt_version}\u0000${combo.source_set_id}\u0000${combo.model}`;
}

function conflictFromError(err: unknown): ConflictPayload | null {
  if (!(err instanceof ApiError) || err.status !== 409 || !err.body) return null;
  const details = err.body.details as Record<string, unknown> | null;
  if (!details) return null;
  return {
    current_version:
      typeof details.current_version === "number"
        ? details.current_version
        : 0,
    current_entries: Array.isArray(details.current_entries)
      ? (details.current_entries as RankingEntry[])
      : [],
    current_notes:
      typeof details.current_notes === "string"
        ? details.current_notes
        : null,
  };
}

export function RankPage() {
  return (
    <AuthOnly>
      <RankPageRoute />
    </AuthOnly>
  );
}

function RankPageRoute() {
  const { id } = useParams<{ id: string }>();
  const parsed = parseSentenceId(id);
  const sentenceId = parsed.raw || null;
  const parallelQuery = useSentenceParallel(sentenceId);
  const rankingQuery = useRanking(sentenceId);
  const chapterQuery = useSentencesByChapter(parsed.chapter ?? 0);

  if (parsed.chapter === null) {
    return (
      <div className="error-block" role="alert">
        <span className="error-block__code">invalid_sentence_id</span>
        <strong>Sentence ID {parsed.raw || "(empty)"} is malformed.</strong>
      </div>
    );
  }
  if (
    parallelQuery.isError &&
    parallelQuery.error instanceof ApiError &&
    parallelQuery.error.status === 404
  ) {
    return (
      <div className="error-block" role="alert">
        <span className="error-block__code">sentence_not_found</span>
        <strong>
          Sentence <code>{parsed.raw}</code> is not in the current fixture set.
        </strong>
      </div>
    );
  }
  if (!parallelQuery.data || !rankingQuery.data) {
    return (
      <div className="rank-page">
        <ChapterNav chapter={parsed.chapter} />
        <div className="empty-block">Loading rank surface…</div>
      </div>
    );
  }

  return (
    <RankEditor
      key={parsed.raw}
      sentenceId={parsed.raw}
      chapter={parsed.chapter}
      parallel={parallelQuery.data}
      server={rankingQuery.data}
      sentencesInChapter={chapterQuery.data?.sentences ?? []}
    />
  );
}

interface RankEditorProps {
  sentenceId: string;
  chapter: number;
  parallel: SentenceParallelResponse;
  server: RankingResponse;
  sentencesInChapter: SentenceListItem[];
}

function RankEditor({
  sentenceId,
  chapter,
  parallel,
  server,
  sentencesInChapter,
}: RankEditorProps) {
  const navigate = useNavigate();
  const saveMutation = useSaveRanking();
  const hideMutation = useHideCombo();
  const hideRecipeMutation = useHideRecipe();
  const unhideComboMutation = useUnhideCombo();
  const unhideRecipeMutation = useUnhideRecipe();
  const tieBreakMutation = useTieBreak();

  const [draftEntries, setDraftEntries] = useState<RankingEntry[]>(
    () => server.entries,
  );
  const [draftNotes, setDraftNotes] = useState<string>(
    () => server.notes ?? "",
  );
  const [serverVersion, setServerVersion] = useState<number>(
    () => server.version,
  );
  const [focusedIndex, setFocusedIndex] = useState<number>(0);
  const [liftedIndex, setLiftedIndex] = useState<number | null>(null);
  const [conflict, setConflict] = useState<ConflictPayload | null>(null);
  const [helpOpen, setHelpOpen] = useState<boolean>(false);
  const [lastSavedAt, setLastSavedAt] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [saveError, setSaveError] = useState<{
    code: string;
    message: string;
  } | null>(null);
  const [tieBreakResult, setTieBreakResult] =
    useState<TieBreakResultView | null>(null);
  const [isHiding, setIsHiding] = useState<boolean>(false);
  const [isTieBreaking, setIsTieBreaking] = useState<boolean>(false);
  const saveInFlightRef = useRef<boolean>(false);
  const unrankedDragRef = useRef<string | null>(null);
  const [knownServer, setKnownServer] = useState<RankingResponse>(server);
  const latestDraftRef = useRef<{ entries: RankingEntry[]; notes: string }>({
    entries: draftEntries,
    notes: draftNotes,
  });
  latestDraftRef.current = { entries: draftEntries, notes: draftNotes };

  // If a background refetch brings new server state, adopt it when the
  // draft is clean; when dirty keep the draft and its older version so
  // a save 409s instead of silently overwriting the other tab. Done
  // during render so a stale passive effect cannot revive old state.
  if (knownServer !== server) {
    const wasClean =
      (knownServer.notes ?? "") === draftNotes &&
      entriesEqual(knownServer.entries, draftEntries);
    setKnownServer(server);
    if (wasClean) {
      setDraftEntries(server.entries);
      setDraftNotes(server.notes ?? "");
      setServerVersion(server.version);
    }
  }

  useEffect(() => {
    setTieBreakResult(null);
  }, [sentenceId]);

  // Keep focus and lift indices inside the ranked list as it shrinks.
  useEffect(() => {
    if (draftEntries.length === 0) {
      setFocusedIndex(0);
      setLiftedIndex(null);
    } else {
      setFocusedIndex((i) =>
        Math.min(Math.max(i, 0), draftEntries.length - 1),
      );
      setLiftedIndex((l) =>
        l === null ? null : Math.min(Math.max(l, 0), draftEntries.length - 1),
      );
    }
  }, [draftEntries.length]);

  const cardLookup = useMemo(
    () => buildCardLookup(server.available_candidates, server.entries),
    [server.available_candidates, server.entries],
  );

  const entriesSaved = useMemo(
    () => entriesEqual(server.entries, draftEntries),
    [server.entries, draftEntries],
  );

  const isDirty = useMemo(() => {
    if ((server.notes ?? "") !== draftNotes) return true;
    return !entriesSaved;
  }, [entriesSaved, server.notes, draftNotes]);

  const savedTopEntries = useMemo(
    () => server.entries.filter((e) => e.rank === 1),
    [server.entries],
  );

  const tieBreakSaved = entriesSaved && savedTopEntries.length >= 2;

  const activeTieBreakResult = useMemo<TieBreakResultView | null>(() => {
    if (tieBreakResult === null) return null;
    if (savedTopEntries.length < 2) return null;
    const winnerKey = candidateRefKey(tieBreakResult.winner);
    if (
      !savedTopEntries.some(
        (entry) => candidateRefKey(entry.candidate_ref) === winnerKey,
      )
    ) {
      return null;
    }
    return tieBreakResult;
  }, [tieBreakResult, savedTopEntries]);

  const hiddenRecipes = useMemo(
    () => server.hidden_recipes ?? [],
    [server.hidden_recipes],
  );

  const unrankedCards = useMemo(() => {
    const rankedKeys = new Set(
      draftEntries.map((e) => candidateRefKey(e.candidate_ref)),
    );
    const hiddenKeys = new Set(server.hidden_combos.map(comboKey));
    const hiddenRecipeIds = new Set(hiddenRecipes.map((r) => r.recipe_id));
    return server.available_candidates.filter((card) => {
      if (card.kind === "claude" && hiddenKeys.has(comboKey(card.candidate))) {
        return false;
      }
      if (card.kind === "reading" && hiddenRecipeIds.has(card.recipe_id)) {
        return false;
      }
      return !rankedKeys.has(candidateRefKey(candidateRefForCard(card)));
    });
  }, [
    draftEntries,
    server.available_candidates,
    server.hidden_combos,
    hiddenRecipes,
  ]);

  const myIndex = sentencesInChapter.findIndex(
    (s) => s.sentence_id === sentenceId,
  );
  const prevSentenceId =
    myIndex > 0 ? sentencesInChapter[myIndex - 1].sentence_id : null;
  const nextSentenceId =
    myIndex >= 0 && myIndex < sentencesInChapter.length - 1
      ? sentencesInChapter[myIndex + 1].sentence_id
      : null;

  const performSave = useCallback(
    async (after: "stay" | "next" | "prev"): Promise<void> => {
      if (saveInFlightRef.current) return;
      if (!isDirty) {
        if (after === "next" && nextSentenceId) {
          navigate(`/sentence/${nextSentenceId}/rank`);
        } else if (after === "prev" && prevSentenceId) {
          navigate(`/sentence/${prevSentenceId}/rank`);
        }
        return;
      }
      saveInFlightRef.current = true;
      setIsSaving(true);
      setSaveError(null);
      try {
        const sentEntries = draftEntries;
        const sentNotes = draftNotes;
        const requestEntries = sentEntries.map((entry) => ({
          position: entry.position,
          rank: entry.rank,
          tied_with_above: entry.tied_with_above,
          candidate_ref: toRequestCandidateRef(entry.candidate_ref),
        }));
        const result = await saveMutation.mutateAsync({
          sentenceId,
          version: serverVersion,
          body: {
            entries: requestEntries,
            notes: sentNotes === "" ? null : sentNotes,
          },
        });
        const latest = latestDraftRef.current;
        const entriesUnchanged = entriesEqual(latest.entries, sentEntries);
        const notesUnchanged = latest.notes === sentNotes;
        setServerVersion(result.version);
        if (entriesUnchanged) {
          setDraftEntries(result.entries);
        }
        if (notesUnchanged) {
          setDraftNotes(result.notes ?? "");
        }
        setLastSavedAt(new Date().toISOString());
        setConflict(null);
        setSaveError(null);
        if (!entriesUnchanged || !notesUnchanged) {
          return;
        }
        if (after === "next" && nextSentenceId) {
          navigate(`/sentence/${nextSentenceId}/rank`);
        } else if (after === "prev" && prevSentenceId) {
          navigate(`/sentence/${prevSentenceId}/rank`);
        }
      } catch (err) {
        const payload = conflictFromError(err);
        if (payload) {
          setConflict(payload);
        } else if (err instanceof ApiError) {
          setSaveError({
            code: err.body?.code ?? `http_${err.status}`,
            message: err.body?.message ?? err.message,
          });
        } else {
          setSaveError({
            code: "save_failed",
            message: err instanceof Error ? err.message : "Ranking save failed",
          });
        }
      } finally {
        saveInFlightRef.current = false;
        setIsSaving(false);
      }
    },
    [
      sentenceId,
      saveMutation,
      isDirty,
      serverVersion,
      draftEntries,
      draftNotes,
      navigate,
      nextSentenceId,
      prevSentenceId,
    ],
  );

  const recordMutationError = useCallback((err: unknown): void => {
    const payload = conflictFromError(err);
    if (payload) {
      setConflict(payload);
      return;
    }
    if (err instanceof ApiError) {
      setSaveError({
        code: err.body?.code ?? `http_${err.status}`,
        message: err.body?.message ?? err.message,
      });
      return;
    }
    setSaveError({
      code: "mutation_failed",
      message: err instanceof Error ? err.message : "Request failed",
    });
  }, []);

  const onHide = useCallback(
    async (card: AvailableCandidate): Promise<void> => {
      if (card.kind === "translation") return;
      setSaveError(null);
      setIsHiding(true);
      try {
        if (card.kind === "reading") {
          const recipeId = card.recipe_id;
          const result = await hideRecipeMutation.mutateAsync({
            sentenceId,
            version: serverVersion,
            body: { recipe_id: recipeId },
          });
          setServerVersion(result.version);
          setDraftEntries((prev) =>
            normalizeEntries(
              prev.filter((e) => {
                if (e.candidate_ref.kind !== "reading") return true;
                const lookup = cardLookup.get(
                  candidateRefKey(e.candidate_ref),
                );
                if (lookup && lookup.kind === "reading") {
                  return lookup.recipe_id !== recipeId;
                }
                if (e.candidate_ref.kind === "reading") {
                  const entryRecipeId =
                    e.candidate_ref.recipe_id ?? e.candidate_ref.recipe?.id;
                  if (entryRecipeId) return entryRecipeId !== recipeId;
                }
                return true;
              }),
            ),
          );
          return;
        }
        const hiddenCombo = comboKey(card.candidate);
        const result = await hideMutation.mutateAsync({
          sentenceId,
          version: serverVersion,
          body: {
            style_prompt_version: card.candidate.style_prompt_version,
            source_set_id: card.candidate.source_set_id,
            model: card.candidate.model,
          },
        });
        setServerVersion(result.version);
        setDraftEntries((prev) =>
          normalizeEntries(
            prev.filter((e) => {
              if (e.candidate_ref.kind !== "claude") return true;
              const lookup = cardLookup.get(candidateRefKey(e.candidate_ref));
              if (!lookup || lookup.kind !== "claude") return true;
              return comboKey(lookup.candidate) !== hiddenCombo;
            }),
          ),
        );
      } catch (err) {
        recordMutationError(err);
      } finally {
        setIsHiding(false);
      }
    },
    [
      sentenceId,
      hideMutation,
      hideRecipeMutation,
      serverVersion,
      cardLookup,
      recordMutationError,
    ],
  );

  const onUnhideCombo = useCallback(
    async (combo: HiddenCombo): Promise<void> => {
      setSaveError(null);
      setIsHiding(true);
      try {
        const result = await unhideComboMutation.mutateAsync({
          sentenceId,
          version: serverVersion,
          comboId: comboIdFor(combo),
        });
        setServerVersion(result.version);
      } catch (err) {
        recordMutationError(err);
      } finally {
        setIsHiding(false);
      }
    },
    [sentenceId, unhideComboMutation, serverVersion, recordMutationError],
  );

  const onUnhideRecipe = useCallback(
    async (recipe: HiddenRecipe): Promise<void> => {
      setSaveError(null);
      setIsHiding(true);
      try {
        const result = await unhideRecipeMutation.mutateAsync({
          sentenceId,
          version: serverVersion,
          recipeId: recipe.recipe_id,
        });
        setServerVersion(result.version);
      } catch (err) {
        recordMutationError(err);
      } finally {
        setIsHiding(false);
      }
    },
    [sentenceId, unhideRecipeMutation, serverVersion, recordMutationError],
  );

  const onTieBreak = useCallback(
    async (winnerRef: CandidateResponseRef): Promise<void> => {
      if (!entriesEqual(server.entries, draftEntries)) return;
      const topEntries = server.entries.filter((e) => e.rank === 1);
      if (topEntries.length < 2) return;
      const winnerKey = candidateRefKey(winnerRef);
      const winnerEntry = topEntries.find(
        (e) => candidateRefKey(e.candidate_ref) === winnerKey,
      );
      if (!winnerEntry) return;
      const tiedAgainst = topEntries
        .filter((e) => e !== winnerEntry)
        .map((e) => toRequestCandidateRef(e.candidate_ref));
      setSaveError(null);
      setIsTieBreaking(true);
      try {
        const result = await tieBreakMutation.mutateAsync({
          sentenceId,
          version: serverVersion,
          body: {
            winner: toRequestCandidateRef(winnerEntry.candidate_ref),
            tied_against: tiedAgainst,
          },
        });
        setServerVersion(result.version);
        setTieBreakResult({
          winner: result.winner,
          tiedAgainst: result.tied_against,
          resolvedAt: result.resolved_at,
        });
      } catch (err) {
        recordMutationError(err);
      } finally {
        setIsTieBreaking(false);
      }
    },
    [
      server.entries,
      draftEntries,
      sentenceId,
      serverVersion,
      tieBreakMutation,
      recordMutationError,
    ],
  );

  const tieBreakOptions = useMemo<TieBreakOption[]>(() => {
    const topEntries = tieBreakSaved
      ? savedTopEntries
      : draftEntries.filter((e) => e.rank === 1);
    if (topEntries.length < 2) return [];
    return topEntries.map((entry) => {
      const key = candidateRefKey(entry.candidate_ref);
      const card = cardLookup.get(key);
      const baseLabel = candidateResponseRefLabel(entry.candidate_ref);
      const label =
        entry.candidate_ref.kind === "reading" &&
        entry.candidate_ref.english
          ? `${baseLabel} · ${entry.candidate_ref.english}`
          : baseLabel;
      const text = card
        ? cardText(card)
        : entry.candidate_ref.kind === "reading"
          ? entry.candidate_ref.english ?? ""
          : "";
      return { key, ref: entry.candidate_ref, label, text };
    });
  }, [tieBreakSaved, savedTopEntries, draftEntries, cardLookup]);

  const addCard = useCallback((card: AvailableCandidate): void => {
    const key = candidateRefKey(candidateRefForCard(card));
    setDraftEntries((prev) => {
      if (prev.some((e) => candidateRefKey(e.candidate_ref) === key)) {
        return prev;
      }
      return normalizeEntries([...prev, entryForCard(card, prev.length + 1)]);
    });
  }, []);

  const insertUnranked = useCallback(
    (refKey: string, index: number): void => {
      const card = cardLookup.get(refKey);
      if (!card) return;
      setDraftEntries((prev) => {
        if (prev.some((e) => candidateRefKey(e.candidate_ref) === refKey)) {
          return prev;
        }
        const at = Math.max(0, Math.min(index, prev.length));
        const next = [...prev];
        next.splice(at, 0, entryForCard(card, at + 1));
        return normalizeEntries(next);
      });
    },
    [cardLookup],
  );

  const onUnrankedDragStart = useCallback((card: AvailableCandidate): void => {
    unrankedDragRef.current = candidateRefKey(candidateRefForCard(card));
  }, []);
  const onUnrankedDragEnd = useCallback((): void => {
    unrankedDragRef.current = null;
  }, []);
  const getUnrankedDragKey = useCallback((): string | null => {
    return unrankedDragRef.current;
  }, []);

  // Keyboard shortcuts.
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (isEditableTarget(e.target)) return;
      if (helpOpen) {
        if (e.key === "Escape") {
          setHelpOpen(false);
          e.preventDefault();
        }
        return;
      }
      if (conflict !== null) return; // disabled while modal is up
      if (
        (e.key === " " || e.key === "Enter") &&
        isButtonLikeTarget(e.target)
      ) {
        return;
      }
      const count = draftEntries.length;
      switch (e.key) {
        case "?": {
          setHelpOpen(true);
          e.preventDefault();
          break;
        }
        case "ArrowUp":
        case "k": {
          e.preventDefault();
          if (count === 0) {
            setFocusedIndex(0);
            setLiftedIndex(null);
            break;
          }
          if (liftedIndex !== null && liftedIndex >= 0 && liftedIndex < count) {
            const target = Math.max(0, liftedIndex - 1);
            setDraftEntries((prev) => moveEntry(prev, liftedIndex, target));
            setLiftedIndex(target);
            setFocusedIndex(target);
          } else {
            if (liftedIndex !== null) setLiftedIndex(null);
            setFocusedIndex((i) => {
              const cur = Math.min(Math.max(i, 0), count - 1);
              return Math.max(0, cur - 1);
            });
          }
          break;
        }
        case "ArrowDown":
        case "j": {
          e.preventDefault();
          if (count === 0) {
            setFocusedIndex(0);
            setLiftedIndex(null);
            break;
          }
          if (liftedIndex !== null && liftedIndex >= 0 && liftedIndex < count) {
            const target = Math.min(count - 1, liftedIndex + 1);
            setDraftEntries((prev) => moveEntry(prev, liftedIndex, target));
            setLiftedIndex(target);
            setFocusedIndex(target);
          } else {
            if (liftedIndex !== null) setLiftedIndex(null);
            setFocusedIndex((i) => {
              const cur = Math.min(Math.max(i, 0), count - 1);
              return Math.min(count - 1, cur + 1);
            });
          }
          break;
        }
        case " ":
        case "Enter": {
          e.preventDefault();
          if (count === 0) {
            setFocusedIndex(0);
            setLiftedIndex(null);
            break;
          }
          const idx = Math.min(Math.max(focusedIndex, 0), count - 1);
          setFocusedIndex(idx);
          setLiftedIndex((cur) => (cur === null ? idx : null));
          break;
        }
        case "t": {
          if (focusedIndex > 0 && focusedIndex < count) {
            setDraftEntries((prev) =>
              normalizeEntries(
                prev.map((entry, i) =>
                  i === focusedIndex
                    ? { ...entry, tied_with_above: !entry.tied_with_above }
                    : entry,
                ),
              ),
            );
          }
          e.preventDefault();
          break;
        }
        case "h": {
          if (focusedIndex >= 0 && focusedIndex < count) {
            const entry = draftEntries[focusedIndex];
            if (
              entry.candidate_ref.kind === "claude" ||
              entry.candidate_ref.kind === "reading"
            ) {
              const card = cardLookup.get(candidateRefKey(entry.candidate_ref));
              if (card) {
                void onHide(card);
              }
            }
          }
          e.preventDefault();
          break;
        }
        case "s": {
          void performSave("stay");
          e.preventDefault();
          break;
        }
        case "n":
        case "ArrowRight": {
          void performSave("next");
          e.preventDefault();
          break;
        }
        case "p":
        case "ArrowLeft": {
          void performSave("prev");
          e.preventDefault();
          break;
        }
        default:
          break;
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [
    cardLookup,
    conflict,
    draftEntries,
    focusedIndex,
    helpOpen,
    liftedIndex,
    onHide,
    performSave,
  ]);

  const onDiscardConflict = (): void => {
    if (!conflict) return;
    setDraftEntries(conflict.current_entries);
    setDraftNotes(conflict.current_notes ?? "");
    setServerVersion(conflict.current_version);
    setConflict(null);
  };

  const onReapplyConflict = (): void => {
    if (!conflict) return;
    setServerVersion(conflict.current_version);
    setConflict(null);
  };

  return (
    <div className="rank-page" data-testid="rank-page">
      <ChapterNav chapter={chapter} />
      <ReferenceStrip parallel={parallel} />
      <div className="rank-page__body">
        <div className="rank-page__main">
          <TieBreakControl
            options={tieBreakOptions}
            result={activeTieBreakResult}
            busy={isTieBreaking}
            canChoose={tieBreakSaved}
            onChoose={(ref) => void onTieBreak(ref)}
          />
          <CandidateList
            entries={draftEntries}
            cardLookup={cardLookup}
            focusedIndex={focusedIndex}
            onFocusIndex={setFocusedIndex}
            onChange={setDraftEntries}
            onHide={(card) => void onHide(card)}
            onInsertUnranked={insertUnranked}
            getUnrankedDragKey={getUnrankedDragKey}
          />
          <UnrankedList
            cards={unrankedCards}
            onAdd={addCard}
            onHide={(card) => void onHide(card)}
            onDragStart={onUnrankedDragStart}
            onDragEnd={onUnrankedDragEnd}
          />
        </div>
        <div className="rank-page__sidebar">
          <NotesField value={draftNotes} onChange={setDraftNotes} />
          <HiddenList
            hiddenCombos={server.hidden_combos}
            hiddenRecipes={hiddenRecipes}
            busy={isHiding}
            onUnhideCombo={(combo) => void onUnhideCombo(combo)}
            onUnhideRecipe={(recipe) => void onUnhideRecipe(recipe)}
          />
          <button
            type="button"
            className="rank-help-btn"
            onClick={() => setHelpOpen(true)}
            data-testid="rank-help-btn"
            aria-label="Show keyboard shortcuts"
          >
            ? shortcuts
          </button>
          {liftedIndex !== null ? (
            <div className="rank-page__lifted-banner" role="status">
              Card lifted — use ↑/↓ to move; space to drop.
            </div>
          ) : null}
        </div>
      </div>
      {saveError ? (
        <div
          className="error-block"
          role="alert"
          data-testid="rank-save-error"
        >
          <span className="error-block__code">{saveError.code}</span>
          <strong>{saveError.message}</strong>
        </div>
      ) : null}
      <SaveBar
        isSaving={isSaving || saveMutation.isPending}
        isDirty={isDirty}
        lastSavedAt={lastSavedAt}
        hasPrev={prevSentenceId !== null}
        hasNext={nextSentenceId !== null}
        onSave={() => void performSave("stay")}
        onSaveAndNext={() => void performSave("next")}
        onPrev={() => void performSave("prev")}
      />
      {conflict ? (
        <ConflictModal
          payload={conflict}
          onDiscardMyChanges={onDiscardConflict}
          onReapplyOverServer={onReapplyConflict}
          onDismiss={() => setConflict(null)}
        />
      ) : null}
      {helpOpen ? <KeyboardHelp onClose={() => setHelpOpen(false)} /> : null}
    </div>
  );
}
