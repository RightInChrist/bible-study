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

Files are the record. Any database is rebuilt from them.

```
readings/
  recipes/<recipe id>.json                 what was asked, of what, how
  prompts/<prompt id>.md                   immutable; a change is a new id
  data/<chapter>/<sentence id>/<reading id>/
    reading.json                           what the model said
    source.json                            exactly what it was shown
    run.json                               what actually ran
```

- **Reading id** is `<UTC yyyymmddThhmmssZ>-<8 random hex>`. No counters, no index file, no shared manifest: nothing two PRs would both edit.
- **Adding only.** A reading is never edited or deleted by a factory PR. A bad one is hidden in the app, as now.
- **`source.json`** holds the focal Greek (both editions), the neighbours and any English, plus the fixture version. It is today's canonical bundle, so `sources_seen` still works.
- **`run.json`** holds harness and version, the model **the provider reported**, the model requested, effort, start and end, token counts where given, and the prompt and source hashes. If the two models differ, the reading is kept and labelled with the one that ran. The reported value is taken from the harness's own event log by the runner, never from the model's answer.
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

Decision for Gavin, see §9.1. The plan works with either; the directory is the same.

## 4. The interface in front of the data

A small Python package, `readings/`, is the only code that touches the files:

- `ReadingStore.add(reading) -> id`, `.get(id)`, `.list(sentence_id=None, recipe=None)`.
- `validate(path) -> list[Problem]`: schema, hashes, id and path agreement, sizes (64 KB a file), UTF-8, no extra files, no symlinks.
- Two commands: `python -m readings check [--base <ref>]` and `python -m readings load --to <url>`.

**The loader** writes to a database through one interface with two implementations: SQLite now, Postgres (Neon) when there is a deployed app. Only SQLite is built here. SQL stays in the portable subset, and IDs are text, so the second one is a port and not a redesign.

- New tables: `readings` (text primary key, sentence, recipe, english, body JSON, model ran, generated at, source hash, match state) and `recipes`.
- **Idempotent:** loading twice changes nothing. Loading adds; a reading missing from the files is reported, never deleted, since rankings may point at it.
- **Matching to a sentence (R6):** the source's Greek must equal the sentence's Greek in the database. If the ID's Greek differs but exactly one sentence has the reading's Greek, it attaches there. Otherwise it loads as `unmatched`, is listed on the admin page, and shows nowhere else.
- One transaction; a bad reading is skipped with a message, the rest load.

**Existing candidates.** The 365 are exported to files once, and loaded back as readings with a `legacy_candidate_id`. `claude_candidates` stays as it is and keeps working. The Rank page and GSV read both through one query that drops a reading whose legacy candidate is present, so nothing shows twice. Moving the app's own Generate button to write files is a later step.

## 5. Ranking and the GSV

`ranking_entries` gains a third kind, `reading`, with the text id. Hiding works per recipe. The GSV prints a reading's `english`, with recipe, model and date as its provenance. Rankings stay in the app's database and are backed up there; they are Gavin's choices, not the factory's output.

## 6. Making readings

A runner, separate from the app: `python -m readings.run --plan <file> --limit <n>`.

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

Opus, GPT and Gemini go through `pagehub-io/factory` afterwards: one task is one recipe on one sentence or a few independent ones, the output is a PR adding reading directories, and `python -m readings check` is the test that lets it merge. That needs changes to the factory's repo allowlist and Gavin's approval of the usage, and gets its own plan. Slice 1's check is written so that plan needs no format change.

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
| A factory PR edits or deletes an existing reading, or touches any path outside `readings/data/` | `check --base` fails it. A new recipe or prompt goes through normal review. |
| Reading text contains HTML or script | It is rendered as text only; no Markdown or HTML rendering. A test proves it. |
| Reading text contains instructions | Nothing executes or follows it. The later summary step must treat readings as data; its plan says how. |
| The fixture changes under a reading | Greek matching (§4); unmatched readings are listed, not lost |
| The database is lost | Readings reload from files. Rankings come from backups, as today. |
| A provider serves another model | `run.json` records the one that ran, and the app shows it |

**What does an attacker who controls a factory run get?** They can write bad text into a new reading directory, which Gavin sees labelled with its recipe and can hide. They can't change another reading, a prompt, code or a ranking: the check refuses any other path, and the check that runs is the base branch's copy, not the PR's.

No accounts, payments or user data are involved.

## 9. Decisions for Gavin

1. **Where the files live.** (a) ★ A new private repo, `pagehub-io/readings`: the factory's app is already in that organisation, hundreds of factory PRs stay out of the app's history, and nothing is public until he chooses. (b) A `readings/` folder in the bible-study repo, which is public: one place, but every imagined listener reading is published as it lands.

Everything else here is the lead's call and cheap to change.

## 10. Slices

| # | Slice | Builder | Proof |
|---|---|---|---|
| 1 | Format, `ReadingStore`, `check`, export of the 365 | DeepSeek | Round trip of all 365 is equal field by field. R8's 20-branch merge. Each bad case in §8 fails `check`. |
| 2 | Migration, loader, matching | DeepSeek | Load twice, no change. A shifted fixture attaches by Greek. An ambiguous one is `unmatched`. Saved-work tables are byte-identical before and after on a copy of the real database. |
| 3 | `reading` in rankings, hide and GSV | DeepSeek | Rank a reading, see it in the GSV with its provenance. Existing rankings and evals unchanged. |
| 4 | Compare tab | DeepSeek | Browser check on the real 365 plus fixtures. Script text renders inert. |
| 5 | Bare sandbox, runner, listener prompts | Opus 5.5 high: it handles a provider key and a sandbox, so it is security-relevant | A fake model drives every outcome. A probe inside the sandbox can't read the home directory or reach any other host. |
| 6 | The trial, 72 runs | lead | The four answers in §6, reported to Gavin with the comparison open |

1 → 2 → 3 and 4; 5 needs only 1. Evals, written by the eval writer: load then read back through the API; rank a reading and find it in the GSV; an unmatched reading appears only on the admin page.

`CLAUDE.md` gets a seventh job: *explore many readings of the same saying, across harnesses, models, efforts, prompts and listeners, and compare them*. It changes in slice 1.

## 11. Not in this plan

The hosted factory's side, a Neon implementation, an app-store app, the "where they split" summary, books other than Matthew, and changing how the Generate button stores its work.
