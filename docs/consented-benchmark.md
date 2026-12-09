# Consented local regression fixtures

In the Mini App, open **Цели → Видео для проверки счётчика**. Access starts closed. An athlete can save permission for all of their past and future manually corrected recordings or select individual corrected sets by date, time, exercise and count. Choosing **Доступ закрыт** and saving revokes both global and individual access. A stale settings screen must reload before it can modify a newer decision.

Only direct submissions with a verified media hash, an athlete-authored change to the original count (including a previously uncredited set), and a latest correction matching the current exercise ledger qualify. Forwarded videos and entries without a correction audit are excluded. Deleting a set removes it from the feed. Agents read the full eligible manifest in latest-correction order; a full snapshot lets the runner detect withdrawals as well as additions. GET `/api/benchmark/manifest` returns the hash, exercise and count. GET `/api/benchmark/media/{sha256}` streams the original after a fresh eligibility check. Both accept the dedicated reader bearer only. The consent mutation requires the athlete’s authenticated Telegram Mini App session.

## Connect a private runner after deployment approval

1. On the runner, create a separate private credential outside Git. Generate its server-side digest without displaying the bearer:

   ```sh
   umask 077
   mkdir -p .local
   openssl rand -hex 32 > .local/benchmark-reader
   python3 -c 'import hashlib,pathlib; print(hashlib.sha256(pathlib.Path(".local/benchmark-reader").read_bytes().strip()).hexdigest())'
   ```

2. On the server, configure the printed digest as `BENCHMARK_READER_SHA256` in the private Compose environment. Deploy the approved version and recreate the bot container. Startup installs the consent tables and correction view. Publish the matching Mini App frontend from the same commit using the existing release workflow. The Mini App HTTP service must be enabled. Route the Mini App consent POST (`/api/benchmark-consent`) and the reader GET endpoints (`/api/benchmark/`) to that service over HTTPS, using the existing API origin. Keep the database private. Leave the digest empty to disable export. Rotate the dedicated credential by replacing its digest and recreating the container. Disabling the endpoint does not erase previously downloaded files.
3. On the runner, use an owner-only, encrypted filesystem outside backups and shared folders. The runner may be a physical computer or an isolated, access-controlled private cloud workspace. In either case, keep the corpus private and do not submit synced media to a remote analysis backend. From the project root, run the following under a single dedicated OS user. Set the origin to the HTTPS host serving the bot API. Run the sync before every regression pass and schedule the sync on the runner (for example, hourly) so withdrawals propagate even between tests.

   ```sh
   python -m bot.benchmark_sync https://reps.let45fc.com --token-file .local/benchmark-reader &&
     python -m benchmarks.exercises .local/consented-benchmark/manifest.json --backend offline
   ```

For an hourly refresh on the current Mac, a scheduler can run this command from the repository directory. Use the runner’s absolute paths when installing it on another machine.

```sh
.venv/bin/python -m bot.benchmark_sync https://reps.let45fc.com --token-file .local/benchmark-reader
```

The reader can list only eligible hashes, exercise types and latest counts and fetch only currently eligible media by hash. Each media request rechecks consent. The client refuses redirects, verifies file digests, updates labels without downloading matching files again, and prunes withdrawn files as soon as it receives a current index. It checks the index again before publishing the local manifest. A failed sync leaves the benchmark unavailable until a successful retry. The scorer uses temporary analysis storage for these cases and accepts only its offline backend. Keep the managed directory in place between runs and avoid concurrent scoring and synchronization. To retire a runner, remove its managed corpus and credential.

Revocation blocks subsequent server requests. An in-flight transfer can finish. Offline machines cannot erase previously received bytes until they reconnect or their operator removes the corpus. If a reader is retired while offline, erase its copy independently.

## Separately supplied, explicitly approved evaluation corpora

The `local_only` field controls analysis backend selection, not the physical location of the runner. A private cloud workspace may run `--backend offline`: the inference runs inside that workspace. The field is intentionally set to `true` on every fixture obtained through the Mini App consent synchronization flow. Do not remove or override it on synced fixtures.

A separately supplied static benchmark corpus can be used with the offline backend or the API backend when all relevant participants have explicitly authorized the selected processing and recipients (including remote model processing for the API backend). Such a corpus has its own independently maintained manifest, with `local_only` omitted for the API-authorized cases, and must remain separate from the managed synchronization directory. Keep its media, manifests, caches, and credentials outside Git and publicly accessible storage. Preserve media hashes and reference labels, document the scope of consent, and honor withdrawals. Use a private development provider account; an API run can incur charges.

For example, from a checkout on a private machine or private cloud runner with the dependencies installed:

```sh
python -m benchmarks.exercises /private/approved-corpus/manifest.json --backend offline
# Only for the separately supplied corpus with explicit API-processing permission:
python -m benchmarks.exercises /private/approved-corpus/manifest.json --backend api
```

A selected batch containing a `local_only: true` case is rejected before any API analysis occurs. This distinction does not broaden the permissions granted by the Mini App, share any production reader credential, or change the consent synchronization behavior.
