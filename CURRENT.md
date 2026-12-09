# Current status

Updated 2026-12-07. This page says what runs where, what is in flight, and which of the
owner's steps are still open. It points into the record and does not replace it:
- [DECISIONS.md](DECISIONS.md);
- the phase logs (`docs/design/PHASE-*-LOG.md`);
- the plans' own pages ([RECORDING-V1.md](docs/design/RECORDING-V1.md),
  [RECORDING-LOOP.md](docs/design/RECORDING-LOOP.md),
  [INFO-TIPS.md](docs/design/INFO-TIPS.md)).

Earlier versions of this page (the September desktop app, the Mac mini's gates) are in Git
history. Where this page says "as far as the repository records", the answer is on a host's
disk and not in Git.

## What runs where

- **The PC** (Arch, RX 6900 XT): the home host (D-021).
  - **The `voice-lab` stack** behind the Pocket ID door: the API, the read-only `/view/`,
    the HTTPS intake, the corpus API and the speech API. The runner lane deploys it on every
    merge to `main` (`.github/workflows/deploy.yml`: verify, deploy, health).
  - **Host units:**
    - the intake publisher;
    - the journey job runner (inert until cutover F);
    - the JWKS fetcher (`deploy/host/`).
  - **Units installed by hand** (`deploy/host-manual/`): the vault copier to the laptop
    (nightly), the speech job runner and webhook delivery, and (once gate 14 is done) the
    alert handler and the vault's daily staleness check.
  - **The working library** is `/data/voice-lab/lab`, with infra's read-only btrfs snapshots
    (D-033). The speech API speaks with the base voice until a fine-tuned run is released
    (D-055). No fine-tune job runs on the PC yet (phase 5).
- **The laptop:**
  - the ciphertext-only vault, bound and copied to nightly since 2026-10-06
    ([PHASE-2-LOG.md](docs/design/PHASE-2-LOG.md));
  - voice-journey's stack and the Voice Memos drop, until cutover F moves the pipeline to
    the PC.
- **The MacBook Air:** since 2026-11-23 a different machine, an M1 with 8 GB of RAM. It has no
  Colima, Docker or Ollama, and is used for Safari, Mail and hostview only. No Mac fine-tune
  or Speak runtime exists any more. Every role the documents give the Air waits on the owner
  (gate 13).
- **The Mac mini:**
  - its intake is retired (D-021, D-024);
  - the Voice Memos mirror sender's move off it (PHASE-3-RUNBOOKS H.1) was under way on
    2026-11-19.
- **GitHub:** `scshafe/voice-lab` has been public since 2026-10-18 (D-060). Hosted CI runs on
  every push and pull request.

## In flight

- **The November review** ([#155](https://github.com/scshafe/voice-lab/pull/155), left open
  as the menu). On 2026-12-07 the owner said to proceed with all its recommendations. The
  agent works through:
  - Q1 (this page), Q2, Q3, Q5 (Q5b first), Q6, Q9 and Q11, one PR each;
  - then B1, a fine-tune job on the PC, written as a design PR first;
  - beside it, B2 parts 1 to 3, the evaluation bench.

  Each item is reported on #155 as it lands.
- **Phase 5** ([VOICE-PLATFORM.md](docs/design/VOICE-PLATFORM.md) §9):
  - built: the speech API, the voice release, the family ports, the benchmark and the ROCm
    lock;
  - not built: the PC fine-tune job, corpus selection on the PC, the jobs API, and the Models,
    Blind review and Voice release screens.
- **Drafts #31, #37 and #40** wait for gates 4 to 7.
- **filelock 4** (Dependabot #139, #164, #165, closed under Q11) cannot be installed:
  F5-TTS 1.1.22 needs cached-path, and every cached-path release caps filelock below 4. The lock
  holds filelock 3.32.6 ([FINETUNE.md](docs/FINETUNE.md)).

## The owner's gates

A gate is closed when its evidence is recorded where the "Where" column points. Until then it
is open, as far as the repository records.

| # | Gate | Unlocks | Where | State |
| --- | --- | --- | --- | --- |
| 1 | Store the library's recovery sheet offline, one copy away from the house, then shred the PC's copy | Recovery of the vault copies if the PC is lost | [PHASE-2-LOG.md](docs/design/PHASE-2-LOG.md), "Open items" 2 | Open |
| 2 | One restore drill of real data from the laptop's vault | A copy known to restore | [RUNBOOK.md](docs/RUNBOOK.md#9-library-vault) §9 | Open (one drill, synthetic, 2026-10-06) |
| 3 | Move the three transfer records into `provenance/host-transfers/` | Records the vault class covers | [PHASE-3-LOG.md](docs/design/PHASE-3-LOG.md), "Open items" 2 | Not recorded as done |
| 4 | One real UMIK-1 session accepted on the PC (runbook E) | Draft #31, then #37; one of #40's gates | [PHASE-3-RUNBOOKS.md](docs/design/PHASE-3-RUNBOOKS.md) E; [PHASE-4-LOG.md](docs/design/PHASE-4-LOG.md), owner step 1 | Open |
| 5 | Cutover F: `journey.env`, the laptop's job off, voice-journey#4 | The journey pipeline on the PC; #40 | [PHASE-3-RUNBOOKS.md](docs/design/PHASE-3-RUNBOOKS.md) F | Open |
| 6 | Phase 4 sign-off: [PHASE-4-CHECKLIST.md](docs/design/PHASE-4-CHECKLIST.md) (D-037, D-038), the screens against the real server, the phone check of `/view/` | #40 | [PHASE-4-LOG.md](docs/design/PHASE-4-LOG.md), owner steps 2, 4, 5 | Open |
| 7 | 4b: a real UMIK-1 measurement session from macOS and one from Linux, accepted on the PC | #40; retiring the standalone client | [PHASE-4-LOG.md](docs/design/PHASE-4-LOG.md), owner step 7 | Open |
| 8 | S-1 on Linux (the PC) | voice-lab.app's uploads from the PC (D-040) | [S-1.md](apps/desktop/docs/S-1.md) | Open; macOS passed on the old Air, 2026-10-13 |
| 9 | The Mac's checks: build #147's Swift change, [RECORDING-LOOP.md](docs/design/RECORDING-LOOP.md) "What the Mac must check", D-059's checks | The parity sign-off | [RECORDING-LOOP.md](docs/design/RECORDING-LOOP.md), [INFO-TIPS.md](docs/design/INFO-TIPS.md) | Open; no Mac for it since 2026-11-23 |
| 10 | The parity sign-off and the Swift app frozen with a tag (Recording v1 step 10; 4c acceptance) | Retiring the Swift recorder; under D-051, phase 5 | [RECORDING-V1.md](docs/design/RECORDING-V1.md) §7 step 4; [PHASE-4-LOG.md](docs/design/PHASE-4-LOG.md), owner step 12 | Open |
| 11 | The Swift app's takes to the PC (`corpus-import`, D-053) | Those takes in the PC's corpus | [RECORDING-V1.md](docs/design/RECORDING-V1.md) §7 step 3 | Not recorded as done; that library was on the old Air |
| 12 | Provision the PC's F5-TTS runtime again (the locks of #156, #158, #160) | The patched packages in the speech runtime | [deploy/speech/README.md](deploy/speech/README.md), step 1 | Open since 2026-11-12 |
| 13 | The Air's roles after 2026-11-23: the mirror sender (H.1), the offsite vault (H.2, D-036), the Mac agent (D-043), the macOS builds and the macOS half of `scripts/verify` | Each role, wherever the owner puts it | [PHASE-3-RUNBOOKS.md](docs/design/PHASE-3-RUNBOOKS.md) H; D-036; D-043 | The owner's decision |
| 14 | Install the alert units: the alerts directory, `voice-lab-alert.service`, the daily staleness check, and the copiers again (review Q2) | A failed or stale vault copy shown in `GET /api/v1/status` and the app's Status; the journey's verdicts and goals in the vault and the lab's snapshots | [deploy/host-manual/README.md](deploy/host-manual/README.md), "The alerts" | Open |
