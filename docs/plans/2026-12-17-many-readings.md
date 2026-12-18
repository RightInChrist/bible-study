# Many readings: keep every reading as files, load them, compare them

**Status:** draft for spec review · **Base:** `slice/3a-7-baseline` · **Author date:** 2026-12-17

## 1. Why

Gavin, 17 Dec 2026: "part of the job to be done is to just explore the multiple translations that are possible off of the original language. … we could end up saving a bunch of translations from different harnesses and models and effort levels with different prompts and different contexts. … compare them in order to see, what are the many different ways you can interpret scripture, and you can interpret what Jesus had to say and maybe what he meant, especially if you could prompt these things to try and take on the perspective of someone who would have been listening to Jesus at that time."

And on storage, the same day: "we would make use of something like a directory per translation. And then we could have another script that could be used to bring all of that data into like a database of some kind, whether it be SQLite on a local computer or, you know, a Neon DB … the factory would be able to create many pull requests for every run, and … those pull requests would not have any merge conflicts."

Today the app can hold many candidates per sentence but has one way to make them (Claude Code on this box, one model setting per run, one prompt that matters), keeps them only in one SQLite file, and shows them as a list with no way to see where they agree or split.

A **reading** is one rendering of one sentence by one **recipe**: harness + model + effort + prompt + listener + source set.

## 2. Premises

| # | Claim | Evidence |
|---|---|---|
| R1 | Every existing candidate comes from one recipe | *Executed:* 365 rows, one distinct (prompt, source set, model): `first-century-jewish-v1`, `BOTH_GREEK`, `claude-opus-4-7+xhigh`. Two sentences have two. |
| R2 | A cheap model can read as a listener and return valid JSON | *Executed, 2 runs* on `mat-6-33` with DeepSeek v4.1 flash in opencode, 81 s and 93 s. Both files parsed. A day-labourer: "I owe my landlord and I break my back for him, but he is telling me that no owner, creditor, or pile of money can share the place that belongs to God." A Pharisee: "this saying asks me to test my own table, business, tithes, and household". Two runs show it is possible, not how often it works. |
| R3 | A model may read more than the marked sentence | *Executed:* in R2 the Pharisee run put the next two sentences into `english`. §6 checks for this. |
| R4 | `agent-run` isn't a clean room | *Read, not executed:* `ocsand-run` mounts `~/.claude/CLAUDE.md` and the skills into every run. Coding rules would be in every reading's context. The trial needs a bare sandbox. |
| R5 | A bare sandbox exists to copy from | *Read:* the mini factory's `src/sandbox.mjs`, `proxy.mjs`, `launch.mjs` (about 200 lines): empty home, one reachable host, 4 GB cap. It launches opencode and Claude Code on DeepSeek. It belongs to another session and its run allowance is Gavin's to raise, so we copy code with attribution and never run through it or its ledger. |
| R6 | Sentence IDs can move | *Executed in the data-integrity work:* a punctuation change re-keyed 77 sentences. So a reading must carry its own Greek, and the loader matches on Greek, not only on ID. |
| R7 | The hosted factory's result is a PR; a run with no commits is `no_changes` and is retried | *Read in `pagehub-io/factory`.* It suits files in a repo, not text answers. |
| R8 | Two PRs that each only add their own new directories don't conflict in git | *Executed:* 20 branches from one commit, each adding two readings under the same two sentences, merged one after another in two different orders. No conflicts, 121 files both times, identical trees. Slice 1 keeps it as a test. |

## 3. Where readings live

Files are the record. Any database is rebuilt from them. `<root>` is the top level of a checkout of `pagehub-io/readings`. Every command takes it as `--from <root>`.

```
<root>/
  recipes/<recipe id>.json                 what was asked, of what, how
  prompts/<prompt id>.md                   immutable; a change is a new id
  data/<chapter>/<sentence id>/<reading id>/
    reading.json                           what the model said
    source.json                            exactly what it was shown
    run.json                               what actually ran
```

- **Reading id** is `<UTC yyyymmddThhmmssZ>-<8 random hex>`. No counters, no index file, no shared manifest: nothing two PRs would both edit.
- **Adding only.** A reading is never edited or deleted by a factory PR. A bad one is hidden in the app (§5).
- **`source.json`** is exactly the bundle the model was shown: today's canonical bundle from `resolve_source_bundle`, so `sources_seen` still works. What it holds depends on the source set; a `BYZ_ONLY` or `ENGLISH_ONLY_BSB` bundle has no SBLGNT text, so `source.json` is never the match key.
- **`run.json`** holds harness and version, the model **the provider reported**, the model requested, effort, start and end, token counts where given, the prompt and source hashes, and the **match key**: the sentence id, its verse range (start and end chapter:verse), the NFC-normalised SBLGNT text of that sentence and the fixture version, all taken from the database at generation time whatever the source set. The model never sees the match key unless its source set already shows it. §4's matching compares it with `sentences.text_sblgnt`, ignoring punctuation. If the two models differ, the reading is kept and labelled with the one that ran. The reported value is taken from the harness's own event log by the runner, never from the model's answer. opencode's log carries only the model it was configured with, so an optional `model_reported_by` says which kind of value it is: `provider` (Claude Code) or `harness_config` (opencode). Absent means unknown.
- **`recipe`** is immutable. Its id is a short name plus the first 8 hex of its content hash, checked on load.

### `reading.json`

One schema for all recipes, versioned (`"schema": 1`):

| Field | Meaning |
|---|---|
| `english` | the marked sentence only, in plain modern English. Required. |
| `heard_as` | listener recipes only: what this listener took him to mean, in their voice |
| `notes` | labelled sections for everything else. The existing hypothesis, cultural notes, audience, act and confidence map here. |
| `intertexts` | as today |
| `grounds` | the Greek words and first-century facts it rests on, out of character. Required for listener recipes. |
| `unsure` | what is guesswork. Required for listener recipes. |

The app labels every listener reading **"Imagined listener"** wherever it appears. It is informed imagination, not evidence, and never appears in the GSV without its provenance.

### Which repo

`pagehub-io/readings`, private (§9.1). It holds only the files above and its workflow. All code, this package included, stays in bible-study.

## 4. The interface in front of the data

A small Python package, `bible_readings/`, in the bible-study repo, is the only code that touches the files.

- `ReadingStore.add(reading) -> id`, `.get(id)`, `.list(sentence_id=None, recipe=None)`.
- `validate(path) -> list[Problem]`: schema, hashes, id and path agreement, sizes (64 KB a file), UTF-8, no extra files, no symlinks.
- Two commands: `python -m bible_readings check --from <root> [--base <ref>]` and `python -m bible_readings load --from <root> --to <url>`.
- The readings repo holds no code: its CI and the loader run `bible_readings` from bible-study at a commit pinned in the readings repo's workflow (§8), and the loader is pointed at a readings checkout with `--from`.

**The loader** writes to a database through one interface with two implementations: SQLite now, Postgres (Neon) when there is a deployed app. Only SQLite is built here. SQL stays in the portable subset, and IDs are text, so the second one is a port and not a redesign.

- New tables: `readings` (text primary key, nullable `sentence_id`, recipe, english, body JSON, model ran, generated at, source hash, match key text, `match_state`), `recipes`, and `hidden_recipes` (§5). `match_state` is `matched` (its Greek put it there), `placed` (Gavin's re-import choice put it there) or `unmatched` (no sentence). `readings.sentence_id` and `hidden_recipes.sentence_id` reference `sentences` with **no `ON DELETE` action**, like `rankings` and `claude_candidates`: the importer deletes and re-inserts every sentence on each re-import, and an action would null or delete every reading at that moment. The deferred foreign-key check at the end is what holds them.
- **Idempotent:** loading twice changes nothing. Loading adds; a reading missing from the files is reported, never deleted, since rankings may point at it.
- **Matching at load (R6).** This places a reading that isn't in the database yet, and retries one that is there as `unmatched`; a reading that has a sentence keeps it, and loading again never moves it. Texts are compared with `normalize_text` from `api/admin/alignment.py` (NFC, punctuation dropped, spaces collapsed), the comparison re-import uses, so a comma never detaches a reading. Greek alone doesn't name a sentence: 41 normalised texts repeat in Matthew, some within one chapter (`mat-5-39`, `mat-5-56` and `mat-5-63`, in different verses) and two within one verse (`mat-6-49` and `mat-6-51`, both 6:31). So, in order:
  1. the key's own sentence id, if the key's fixture version is the database's current one and that sentence's text equals the key's. With an older key the id may have shifted onto another copy, so this rule is skipped;
  2. else the one sentence with that text whose verse range overlaps the key's verse range;
  3. else the one sentence with that text, if there is only one in the book;
  4. else `unmatched`: listed on the admin page, shown nowhere else. Two copies in one verse, keyed to an older fixture, end here. So does a reading whose Greek really changed. Both are accepted for now: the admin page lists them with their key, and placing one by hand is a later step, not built here.
- One transaction, holding the import lock (`api/db/import_lock.py`'s `acquire_import_lock`), so a load and a re-import never run at once; a load while the lock is held exits with the existing "import in progress" error. A bad reading is skipped with a message, the rest load.

**Re-import (the fixture changes under loaded readings).** Readings reload from files, so they aren't saved work. Gavin's choices about them are: a ranking, a tie-break or a `hidden_recipes` row makes its sentence saved work, in both places that is computed (`orphans._read_dependents` and `backup.has_dependent_work`, which also decides whether the backup is taken and whether the plain importer refuses). So a changed sentence that has one always gets his remap or delete. A re-import never matches by text. A reading **follows the sentence it is on**, through the same alignment the re-import already computes. Inside the existing transaction:

1. **His choices.** `readings` and `hidden_recipes` join `_TRUE_SENTENCE_TABLES` in `api/admin/remap.py`. A remap carries a sentence's readings with it, along with its rankings; one whose key text differs from the new sentence's becomes `placed`. `hidden_recipes` is de-duplicated as `hidden_combos` is. A delete removes the sentence's rankings, tie-breaks and hidden rows as today, and its readings become `unmatched`, never deleted. That is intended even when the Greek survives elsewhere: he threw that sentence's work away. Step 3 of a later re-import, or a later load, can place them again.
2. **Every other reading** follows its current sentence's aligned target (`_aligned_target` in `api/admin/text_changes.py`, as `plan_unattached_text_changes` does for text-change rows), planned per reading id before step 1 runs, leaving out every reading on a sentence that got a disposition, so a reading remapped onto a new id isn't moved again by that id's own target. The moves are applied after the new sentences are in. Same id or new id, it keeps its state if the target's text equals the old sentence's (compared as above), and otherwise becomes `unmatched`; no target, `unmatched`. Two copies of one saying each follow their own sentence, so they can't swap.
3. **Readings that were already `unmatched` before this re-import** are tried once with the load rule.
4. All of it runs before `PRAGMA foreign_key_check`, so a sentence that has only readings and disappears can't fail it.

A ranked reading can't be moved or unmatched by step 2: its sentence is saved work, so either it is unchanged (step 2 keeps it) or it went through step 1. Before committing, the re-import checks that every ranking entry and tie-break naming a reading is on that reading's own sentence, and rolls back with an error naming it if not.

**The plain importer** (`make import`, `scripts.import_fixtures`) has none of these steps. It refuses when `readings` has any row, with a message pointing at re-import: a check of its own, beside the saved-work one, so the backup and orphan rules above don't change.

`bible-study-admin-reimport-and-build` gains these cases, each with readings loaded: a punctuation-only change under a ranked reading changes nothing; a shifted sentence's reading follows it; **two copies of one saying in a chapter, both shifted, each keep their own readings**; a remap onto changed Greek keeps the ranking and marks the reading `placed`; a deleted sentence's reading is listed as unmatched; a readings-only sentence that disappears doesn't stop the re-import.

**Existing candidates.** The 365 are exported to files once, and loaded back as readings with a `legacy_candidate_id`. All 365 are `BOTH_GREEK` (R1), so each match key takes its SBLGNT text from the candidate's own source snapshot. `claude_candidates` stays as it is and keeps working. The Rank page and GSV read both through one query that drops a reading whose legacy candidate is present, so nothing shows twice. Moving the app's own Generate button to write files is a later step.

## 5. Ranking and the GSV

`ranking_entries` gains a third kind, `reading`, with the text id. `tie_break_decisions.winner_kind` gains `reading` too, with a `winner_reading_id`, in the same migration, so a tie at rank 1 that includes a reading can be broken and the GSV resolves it. SQLite can't alter a CHECK, so both tables are rebuilt; the migration copies every row unchanged. Hiding works per recipe on one sentence, like `hidden_combos` does per combo: a row in `hidden_recipes (sentence_id, recipe_id, hidden_at)` hides every reading of that recipe on that sentence. The `readings` row itself carries no hidden flag. The GSV prints a reading's `english`, with recipe, model and date as its provenance. Rankings stay in the app's database and are backed up there; they are Gavin's choices, not the factory's output.

## 6. Making readings

A runner, separate from the app: `python -m bible_readings.run --plan <file> --limit <n>`.

- A **plan file** lists sentences × recipes × repeats. The runner prints the number of runs and stops unless `--limit` covers it.
- Each run starts in a bare sandbox (R5): empty home, the model's host only, no repo, no `CLAUDE.md`, no tools but writing one file. Two at a time.
- The bundle comes from the existing `resolve_source_bundle`, so the app and the runner show models the same thing.
- **Checks on each answer:** valid schema; `english` not empty; and a **marked-sentence check** (R3). A heuristic can't settle that, so the runner flags an `english` longer than 2.5 times the focal Greek's word count plus 8 as `maybe_more_than_the_sentence`. It is kept and flagged in the app. Invalid output is retried once, then recorded as failed in the run's report, never as a reading.
- Resumable: a finished sentence × recipe × repeat is skipped.

**Order matters.** One model call reads one sentence. Batching several sayings in a call would be cheaper, but an earlier answer could colour a later one, which would spoil the comparison.

### The trial

Five sayings, four listeners (a disciple, a Galilean villager, a Pharisee there to judge him, the person or group he is speaking to), two harnesses (opencode and Claude Code, both on DeepSeek): **40 runs**, at about 90 seconds each and two at a time, about 30 minutes. It uses the opencode Go plan and none of Gavin's Claude subscription.

What the trial must answer before anything bigger:
1. How many of 40 are valid on the first try? Under 36, fix the prompt first.
2. How many stay on the marked sentence?
3. **Do listeners differ more than repeats do?** Two of the five sayings get two extra repeats of every recipe (32 more runs, 72 in all, about an hour). If two runs of the same recipe differ as much as two listeners do, the perspectives aren't adding anything and the prompts need work.
4. Does Gavin find the comparison worth reading?

### Other models

Opus, GPT and Gemini go through `pagehub-io/factory` afterwards: one task is one recipe on one sentence or a few independent ones, the output is a PR adding reading directories, and `python -m bible_readings check` is the test it must pass. That needs changes to the factory's repo allowlist and Gavin's approval of the usage, and gets its own plan. Slice 1's check is written so that plan needs no format change. That plan also carries an owner question: may a factory PR merge on a green `check` alone, as an exception to the fresh-review gate, or does each one get a review? Until Gavin answers it, no factory PR merges without the normal gate.

## 7. Comparing

A **Compare** tab on the sentence page, fed by `GET /api/v1/sentences/{id}/readings` (Pydantic response model):

- One column per listener or lens, rows grouped by model. Filter by recipe, model and listener.
- The focal Greek on top, then each `english`, with `heard_as` under it and `grounds` and `unsure` folded.
- Differing words are marked against whichever reading Gavin picks as the base.
- "Rank these" adds a reading to the Rank page's Unranked group.

**Where they split and why** is a model's summary of the readings, so it is a later slice, stored with its own provenance like chapter summaries. The columns come first because Gavin can judge them himself.

## 8. Failure and safety

| If | Then |
|---|---|
| A reading file is malformed or tampered with | `check` fails the PR; the loader skips it and says so |
| A factory PR edits or deletes an existing reading, or touches any path outside `<root>/data/` | `check --base` fails it. A new recipe or prompt goes through normal review. |
| Reading text contains HTML or script | It is rendered as text only; no Markdown or HTML rendering. A test proves it. |
| Reading text contains instructions | Nothing executes or follows it. The later summary step must treat readings as data; its plan says how. |
| The fixture changes under a reading | Greek matching (§4); unmatched readings are listed, not lost |
| The database is lost | Restore the backup, then load: rankings, hidden rows and `placed` readings come from the backup, anything newer from the files. |
| A provider serves another model | `run.json` records the one that ran, and the app shows it. opencode's log carries only the configured model, so a swap can't be seen there: its readings record `model_reported_by: harness_config`. Showing which kind it is in the app is a follow-up. |

**What does an attacker who controls a factory run get?** They can write bad text into a new reading directory, which Gavin sees labelled with its recipe and can hide. They can't change another reading, a prompt, code or a ranking, **provided** the check that judges their PR is not code they control. A plain `pull_request` workflow runs the PR's own copy of the workflow and the checker, so that is not enough. The requirement, which the factory plan (§6) must deliver before any factory PR can merge on `check`:

- The check runs from a `pull_request_target` workflow, which GitHub takes from the base branch. It checks out `bible_readings` from bible-study at a pinned commit, and the PR head into a separate directory as data only: it never installs, imports or runs anything from the PR, uses `persist-credentials: false` and has no secrets.
- A ruleset makes that check required, and changes to `.github/` and the pin go through the normal review gate.

Slice 1 delivers `check --base`, which is correct given a trusted copy; it does not deliver the workflow. Until the factory plan does, a factory PR goes through normal review, so the claim above is a requirement, not yet a property.

No accounts, payments or user data are involved.

## 9. Decisions for Gavin

1. **Where the files live.** *Decided 17 Dec 2026* (ask #1751): "a) New private repo; you create it". `pagehub-io/readings` exists, private. The other option was a folder in this public repo, which would have published every imagined-listener reading as it landed.

Everything else here is the lead's call and cheap to change.

## 10. Slices

| # | Slice | Builder | Proof |
|---|---|---|---|
| 1 | Format, `ReadingStore`, `check`, export of the 365 into `pagehub-io/readings` by its own PR | DeepSeek | Round trip of all 365 is equal field by field. R8's 20-branch merge. Each bad case in §8 fails `check`. |
| 2 | Migration, loader, matching | DeepSeek | Load twice, no change. A shifted fixture attaches by Greek. An ambiguous one is `unmatched`; a repeated saying lands on the copy its verse range names, including a reading keyed to an older fixture after a shift equal to the gap between two copies; a same-verse pair keyed that way is `unmatched`. With readings loaded and no saved work, the plain importer refuses. A remapped reading's `sentence_id` survives the importer's `DELETE FROM sentences`. Every re-import case in §4 that needs no ranked reading; slice 3 adds the two that do. Saved-work tables are byte-identical before and after on a copy of the real database. |
| 3 | `reading` in rankings, tie-breaks, hide and GSV | DeepSeek | Rank a reading, see it in the GSV with its provenance. A reading tied at rank 1 with a translation, the tie broken for the reading, and the GSV prints the reading. Saved-work tables are byte-identical before and after the table rebuilds on a copy of the real database, as in slice 2. Existing rankings and evals unchanged. |
| 4 | Compare tab | DeepSeek | Browser check on the real 365 plus fixtures. Script text renders inert. |
| 5 | Bare sandbox, runner, listener prompts | Opus 5.5 high: it handles a provider key and a sandbox, so it is security-relevant | A fake model drives every outcome. A probe inside the sandbox can't read the home directory or reach any other host. |
| 6 | The trial, 72 runs | lead | The four answers in §6, reported to Gavin with the comparison open |

1 → 2 → 3 and 4; 5 needs only 1. Evals, written by the eval writer: load then read back through the API; rank a reading and find it in the GSV; an unmatched reading appears only on the admin page; the re-import case in §4, in `bible-study-admin-reimport-and-build`.

`CLAUDE.md` gets a seventh job: *explore many readings of the same saying, across harnesses, models, efforts, prompts and listeners, and compare them*. It changes in slice 1, together with an amendment to its "Generation mechanism" section: the app's own Generate button still runs Claude Code only, and the readings runner (§6) is a separate route that may run other harnesses and models in a bare sandbox, with its provider key held by the sandbox and never by the app.

## 11. Not in this plan

The hosted factory's side, a Neon implementation, an app-store app, the "where they split" summary, books other than Matthew, and changing how the Generate button stores its work.
