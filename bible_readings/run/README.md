# Making readings

Runs a model harness over sentences of Matthew and stores each answer as a
reading directory (`docs/plans/2026-12-17-many-readings.md` §6). Every run
happens in a sandbox of its own, and one model call reads one sentence.

## Commands

Run them from the top of this repo, with its Python environment.

```sh
# 1. Add the four listener prompts and eight recipes to a readings checkout.
python -m bible_readings.run seed --to <readings root>

# 2. See what a plan would do. Starts nothing, needs no key.
python -m bible_readings.run --plan <plan.json> --to <readings root> --db <app database> --dry-run

# 3. Run it. --limit must cover the runs still to start.
export READINGS_AUTH_FILE=<path to the harness's auth file>
python -m bible_readings.run --plan <plan.json> --to <readings root> --db <app database> --limit 72

# 4. Check the result.
python -m bible_readings check --from <readings root>
```

Other options: `--concurrency` (default 2) and `--timeout-seconds` (default
600 for each attempt). The exit code is 0 when every run finished, 1 when any
failed, 2 when nothing was started, and 130 after Ctrl-C.

## The plan file

```json
{
  "runs": [
    {"sentences": ["mat-6-33"], "recipes": ["disciple-opencode-1f06bb9c"], "repeats": 3}
  ]
}
```

Keep it outside the readings root, because the runner writes beside it.

**Sentence ids are not verse numbers.** `mat-5-3` is the third Greek sentence
of chapter 5, which is verse 5:2. Look the ids up in the app, and read the
`--dry-run` output before spending anything.

A recipe's prompt must ask for the `reading.json` fields. The app's own
prompts ask for a different shape, so their answers would be refused here.

## The key and the programs

| Variable | Meaning |
|---|---|
| `READINGS_AUTH_FILE` | path to the harness's auth file; the runner reads `"opencode-go"` → `"key"` from it |
| `READINGS_AUTH_ENV` | or, instead, the *name* of a variable that holds the key |
| `READINGS_OPENCODE_BIN`, `READINGS_CLAUDE_BIN` | the programs, when they aren't on the `PATH` |

Both harnesses use the opencode Go plan's DeepSeek, so both use that one key.
Neither uses a Claude account.

The key goes into the sandbox as an environment variable, because that is how
each harness takes it: `OPENCODE_API_KEY` for opencode and
`ANTHROPIC_AUTH_TOKEN` for Claude Code. It is never on a command line or in a
file the runner writes. An answer that holds it is refused, and logs and
reports are redacted. Both look for the key as it is written, so they catch an
accidental copy. They don't catch a harness that encodes the key on purpose.

## What it leaves behind

- **Readings**, added to the readings root through `ReadingStore`.
- **`<plan>.report.<id>.json`**, one per invocation: each run's outcome,
  attempts, duration and flags, the model asked for and the model reported,
  any extra files or refused hosts, and the version and SHA-256 of each
  harness program.
- **`<plan>.logs/`**: each attempt's output, redacted. Look here when a run
  failed.

Invalid output is tried once more. A timeout or a crash is not. Running the
same command again runs only what is missing: finished runs are found from
the readings themselves, and the reports only say which repeat each one was.

**Which model ran.** `model_reported_by` in `run.json` and in the report says
where `model_reported` came from. Claude Code's log carries the name the
provider sent back (`provider`). opencode's log names only the model it was
told to call (`harness_config`), so a silent swap by the provider would not
show. Files without the field were written before it existed.

## What the sandbox guarantees

Each of these has a probe in `api/tests/test_run_sandbox.py` that runs inside
the real sandbox:

- The home directory is empty. This repo, the host's home and the host's
  environment can't be seen.
- The only network route is a proxy that allows `CONNECT` to the provider's host
  on port 443, and then passes nothing on until the client has sent a TLS
  ClientHello whose only server name is that host. Another name, no name, an
  encrypted ClientHello (ECH) or anything that isn't TLS closes the connection
  and is listed in the report. Direct connections fail.
- AF_VSOCK sockets, which reach the machine's own host without a network, can't
  be opened. A seccomp filter blocks them, and also io_uring and 32-bit system
  calls, which would get round it.
- Only the output directory can be written on the host. One file is read from
  it, `answer.json`, without following links and up to 64 KB.
- Memory is capped at 4 GB. Everything is killed at the time limit, when the
  harness exits, and when the runner dies.

If the sandbox can't start, nothing runs. It needs `bwrap`, a systemd user
manager, the system Python and an x86-64 machine.

## What it doesn't

- **The harness program holds the key.** A compromised one could spend it, or
  send it anywhere on the one allowed host. The model can't read it: its only
  tool is the one that writes files.
- The proxy guarantees the TCP destination and the server name TLS starts with,
  and nothing after that, because the rest is encrypted. The provider's host
  shares its edge (Cloudflare) with other sites. A request whose inner `Host`
  header names another site, or a second ClientHello later on the same
  connection, gets whatever that edge decides.
- The system's own `/usr` and `/lib` are readable inside.
- The output directory has no total size cap, only 256 MB for each file.
- Each harness still adds its own built-in system prompt.

Parts are ported from the mini factory (`minifac-benchmarks`); each file says
which. `etc/opencode-go-models.json` is a copy of its `models/opencode-go.json`.
