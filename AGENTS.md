# Working on Push-up Counter Bot

Read the README for setup and commands. The accepted behavior lives in `openspec/specs/`. Keep repository prose, specifications and code comments in English. Keep the bot's Telegram replies in Russian.

## Where to make changes

- `bot/handlers.py` validates group updates, attributes forwards and handles commands.
- `bot/ledger.py` and `bot/schema.sql` own PostgreSQL persistence, idempotency, goal accounting and the reply queue. Apply changes to both new and existing databases and preserve rollback compatibility with the last deployed app.
- `bot/__main__.py` polls Telegram and runs the pinned recognition engine in a background thread. Keep the engine in the app process. The engine revision is pinned in `requirements.txt`.
- `deploy/` and `.github/workflows/ci.yml` implement the production release. The PR job uses synthetic inputs and a disposable database.

## Changing behavior

Read the relevant capability under `openspec/specs/`. For a new feature or changed contract, start with `openspec new change <kebab-case-name>`. Run `openspec status --change <name>` and use `openspec instructions <artifact> --change <name>` to prepare the proposal, capability deltas, design and tasks. Include a concrete WHEN/THEN example for each affected requirement. Implement the change, add regression coverage, then use `openspec archive <name>` to integrate the completed deltas. A bug fix that restores existing behavior can reference its current scenario.

## Checking a pull request

Install the hooks as described in the README. Run `pre-commit run --all-files`, `openspec validate --all --strict` and `./dev test`. For changes to Telegram interaction, use your own bot in a dedicated local group. Exercise the affected command or submit a short clip and verify the reply and ledger outcome. Keep private media, tokens, chat IDs, local caches and database dumps outside Git.
