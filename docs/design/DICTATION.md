# Dictation recordings and a transcription route (design, proposed)

Status: **proposed 2026-12-08 for issue #166; nothing is built.** This PR is not merged until
Cole accepts the design and its owner decisions (§10). Once accepted, a decision entry
(D-061) records it and the steps of §9 build it.

## 1. What this rests on

**Cole's request (#166, 2026-12-08)** is for the recordings he makes while dictating with
open-dictation on his MacBook Air to become part of voice-lab's corpus. His three decisions so far:

1. **Fold into voice-lab.** voice-lab gets a dictation recording type. open-dictation uploads
   each recording, with Cole's corrected transcript, through voice-lab. The ideas of the
   private prototype `dictation-pipeline` ("Voiceprint") move here:
   - the original audio bytes are kept, content-addressed;
   - the raw transcript, any automatic correction proposals and the final correction are
     separate, linked records.
2. **voice-lab transcribes.** A speech-to-text route runs on the PC's GPU, reached over the
   tailnet with Cole's sign-in. One request both transcribes and files the recording.
3. **Not used for training until Cole opts in.** Dictation audio comes from the laptop's
   microphone, below the UMIK-1 sessions' quality, so it stays out of fine-tuning datasets
   until he opts in.

**Read for this design:**
- **open-dictation's public repository** (`main` at `67670d3`, 2026-12-08):
  - its capture (`AudioRecorder.swift`) and its converter to WAV (`WAVAudio.swift`);
  - `HTTPTranscriptionAdapter.swift`, `SessionCoordinator.swift`, `KeychainTokenStore.swift`;
  - its README, and its issue #2, which waits on this design.
- **voice-lab's own:**
  - the speech API's GPU slot (docs/SPEECH_API.md, "The GPU slot");
  - the house panel's client and scope ([HOUSE-PANEL.md](HOUSE-PANEL.md) §3, D-056);
  - the corpus requests the publisher applies (docs/HOME_HOST_INTAKE.md);
  - the journey's whisper.cpp recognizer (`journey/stt.py`);
  - the vault's generations (docs/LIBRARY_VAULT.md).

**Not readable from here:** `dictation-pipeline` and scshafe-STT's May 2026 notes are private
repositories this project cannot reach. This design does not depend on them. Where their
specifics would change a choice (the model, mainly), §10 says so, and the owner session can
relay them.

**What open-dictation does today, as far as this design needs it:**
- **Recording.** It records with AVAudioEngine, then converts each recording to a WAV: RIFF,
  PCM 16-bit, mono, 16,000 Hz. A recording lasts at most about 13.6 minutes and 25 MB at its
  defaults.
- **Transcription.** It posts the WAV as `multipart/form-data` (part `file`, optional `model`
  and `language`) to one configured URL, OpenAI-style `/v1/audio/transcriptions`. It sends a
  bearer token kept in the Keychain and expects JSON with a `text` field.
- **What it keeps.** It keeps no audio after a successful transcription and writes no
  transcript to disk.
- **Editing.** Cole's edit overwrites the transcript in place, so the raw and corrected text
  are not kept apart.
- **Discarding.** It discards a session without telling any server.

It has no OIDC sign-in.

## 2. The whole path

```text
open-dictation (the Air)                      the PC
  record → WAV 16 kHz mono s16
  POST /api/v1/dictations ──── door ────► API container
       (Pocket ID token,                    checks token (scope dictation-client), size, format, SHA-256
        Idempotency-Key, sha256)            ─► transcription worker (host unit, GPU), over a Unix socket
                                            ◄─ text, segments, model pin
                                            stages audio + request + raw transcript in incoming/dictations/
  ◄──── 201 {dictation_id, text, …} ───────
  Cole accepts, edits or discards
  PUT /api/v1/dictations/{id}/correction ─► stages the correction in incoming/dictations/
                                          publisher (no network): validates again, files into the lab
```

One upload carries the audio: the transcribe-and-file request (decision 2). The correction is
a second, small request that carries only Cole's outcome and text. It is never a second
upload.

## 3. The data: a record family of its own

**Not a capture profile of `corpus-take/v2`.** A corpus take is one reading of one catalog
prompt. Its script is the prompt, and training selects the latest kept take per prompt (D-016,
D-052). A dictation has no prompt. What it says is known only through its transcript, which can
be wrong. As a take profile, every corpus reader would have to learn to skip it. As a family of
its own, nothing that reads the corpus can see it by mistake, and training excludes it by
construction (§3.3).

### 3.1 Where it lives (the lab, under the asset root)

| Path | What it is | Written |
| --- | --- | --- |
| `raw/dictation/<audio_sha256>.wav` | the uploaded bytes, exactly, content-addressed, `0400` | once, by the publisher |
| `provenance/dictations/<id>/dictation.json` | `voice-lab.dictation/v1`: id, audio digest, size, format, duration, `received_at`, `recorded_at` if the app sent it, the client and its version, the input device's name if sent, the idempotency key's SHA-256 | once |
| `provenance/dictations/<id>/transcripts/<n>.json` | `voice-lab.dictation-transcript/v1`: the model's output (text, language, segments), the model pin (id, revision, runtime lock digest, device), the prompt it was given, timings | one per transcription; a later model adds `n+1` and never replaces |
| `provenance/dictations/<id>/proposals/<n>.json` | `voice-lab.dictation-proposal/v1`: an automatic correction proposal against transcript `n` (spans and replacements, who proposed them) | none in v1 (decision 10); the place is fixed now |
| `provenance/dictations/<id>/corrections/<n>.json` | `voice-lab.dictation-correction/v1`: Cole's outcome (`accepted`, `edited` with the final text, `discarded`), the transcript it answers, `corrected_at` | one per answer; the newest stands, and the history stays |
| `provenance/dictations/tombstones/<id>.json` | after a deletion: the id, the audio digest, `deleted_at` and how it was deleted; no text and no audio | once |

- **Ids and immutability.** Ids are the server's: `dictation-<UTC yyyymmddThhmmssZ>-<12 hex>`.
  Records are write-once canonical JSON, each naming the audio digest and its predecessor's
  digest, so the family is a small chain.
- **The writer.** Only the publisher writes here; the API cannot (its lab mount is read-only
  except `incoming/`).
- **Classification.** `library_classification` gains rules for the three paths, under the
  vault class decision 5 chooses.
- **Text stays private.** Transcript text is Cole's private text, often about other people
  (mail, messages). It is never logged: the API's access log names route, status and time only,
  and the worker logs durations and sizes, never words. It never enters Git.

### 3.2 States

```text
staged ──publisher──► filed ──correction──► accepted | edited | discarded(→ deleted, decision 1)
   │                    │
   └─refused            └─DELETE──► deleted (tombstone)
```

- **Refused.** A dictation the publisher refuses keeps a refusal record, as intake does
  (`provenance/intake/refusals/`).
- **No answer.** A dictation Cole never answers stays `filed` with no correction (decision 2).

### 3.3 Out of training until Cole opts in

- **Out by construction.** The fine-tune corpus is selected from corpus takes by catalog
  prompt (D-016, D-052). Dictations live elsewhere, so no selection can reach them. A test holds
  this: a library with dictations builds the same dataset as one without.
- **The opt-in** is a standing owner record:
  - `provenance/dictations/training-opt-in.json`, `voice-lab.dictation-training-opt-in/v1`:
    who, when, Cole's statement, and which outcomes count;
  - written only on the PC with `voice-lab dictation training opt-in --statement "…"
    --i-opt-in`. No API route, and no client scope, can write it;
  - revoked with `… opt-out`, which writes a later record.
- **When opted in,** the dataset builder (B1's corpus selection on the PC) takes dictations only
  when asked (`--include-dictations`, refused without the record). It takes only dictations
  whose standing outcome is `accepted` or `edited`, with the final text as the transcript, and
  that pass the dataset's QC.
- **What a run records.** A run that used dictations records the opt-in record's digest and
  the dictation ids. A run already trained keeps what it used: revoking stops the next dataset,
  not the past.

## 4. The transcription route

### 4.1 The model, pinned

- **Proposed:** OpenAI's Whisper large-v3-turbo (`openai/whisper-large-v3-turbo` on Hugging Face,
  MIT, 809 M parameters). Weights are pinned by commit and each file's SHA-256, downloaded once
  with an explicit flag, as F5-TTS's are.
- **Why:** near large-v3's accuracy at several times its speed; small enough (about 1.6 GB of
  fp16 weights) to stay loaded beside the speech worker.
- **Two runtimes compete in spike S-9 (§9),** and the winner is pinned:
  - Hugging Face `transformers` on the PC's ROCm torch, in its own hash-locked runtime
    (`whisper-turbo-rocm7.2`, apart from F5-TTS's lock, under the separate-environments
    invariant);
  - whisper.cpp at a pinned source commit, built with its HIP or Vulkan backend, with the same
    model's ggml file pinned by SHA-256.
- **Measured on public audio only,** never Cole's: S-9 uses a slice of LibriSpeech test-clean
  for word error rate, and synthetic lengths for latency.
- **Language:** English, fixed by the deployment (`en`), unless decision 4 says otherwise.
  Fixing the language is faster and avoids misdetection on short clips.
- **Other candidates,** if S-9 or the private notes say turbo is the wrong choice:
  `distil-whisper/distil-large-v3.5` (English only, faster), or large-v3 itself (slower, a
  little more accurate). §10, decision 4.

### 4.2 Latency

- **Targets, warm,** measured from the last byte received to the response sent:
  - **p95 ≤ 1.5 s** for a 10-second dictation;
  - **≤ 3 s** for 60 seconds;
  - longer recordings scale with their length (13 minutes in well under a minute).
- **No cold start.** The worker keeps the model loaded, so the first dictation of the day pays
  no load (about 10 s). A loaded turbo model holds about 2 GB of the card's 16 GB.
- **If S-9 misses the targets,** the design comes back to Cole before step 2.

### 4.3 Sharing the GPU with speech and long jobs

Today one exclusive GPU slot serves speech and every long job (docs/SPEECH_API.md, "The GPU
slot"). Nothing preempts a holder, and while a long job holds it, speech answers `503 gpu_busy`.
A dictation cannot wait behind a 2,000-character synthesis, still less behind a fine-tune
(B1) that holds the card for hours.

**Proposed: transcription is not a slot holder.**
- **A co-tenant.** A resident worker (`voice-lab-transcribe.service`, a host unit with the
  speech runner's GPU fences and no network) keeps the model in a fixed memory budget. It
  transcribes each request at once, beside whatever holds the slot.
- **The slot gains one rule:** every holder leaves the transcription budget free. The budget is
  measured in S-9, about 2.5 GiB:
  - the speech worker peaks between about 1.6 GiB (D-046's sequential renders) and 2.1 GB
    (measured on the GPU on 2026-10-20);
  - a fine-tune job sizes its batch to the card minus the budget.
- **The cost.** Two kernels in flight slow each other a little. A dictation is seconds long
  and rare; a synthesis sentence may take a few percent longer while one runs.
- **One at a time.** The worker transcribes one dictation at a time. A second waits up to 30
  seconds, then gets `503 transcriber_busy` with `Retry-After`. Cole is one person, so this is
  for a retry storm, not for load.
- **When the GPU cannot serve** (the worker is down, the runtime is missing, the budget is not
  free): the worker falls back to whisper.cpp on the CPU with the same model's ggml file. That
  is slower. S-9 measures how much; an estimate is a third of real time, so 20 s for a minute
  of dictation. The response
  says `"device": "cpu"`, so the app can tell Cole why it was slow. Decision 3 can choose `503`
  instead.

### 4.4 How the API reaches the worker

- The API container has no GPU, and its lab mount is read-only. It sends the request to the
  worker over a Unix socket in `/data/voice-lab/state/transcribe/`, which the API already
  mounts. Over that socket it sends the validated WAV and gets back the transcript and its pin.
- The worker reads only that socket and its runtime, and writes nothing in the lab. The API
  stages what is to be filed (§5.1).
- This is voice-lab's versioned JSON worker contract (`voice-lab.transcribe-worker/v1`), as the
  speech worker's is.

## 5. The API contract (for open-dictation)

Every route is under `/api/v1` and every refusal is `ApiRefusal`: `{"error": "<code>",
"detail": "<text>"}`. Responses are canonical JSON with `Cache-Control: no-store`.

### 5.1 Transcribe and file: `POST /api/v1/dictations`

**The request.**
- **Headers:**
  - `Authorization: Bearer <access token>`: Pocket ID, audience `open-dictation` (or the
    desktop's);
  - `Idempotency-Key: <UUID v4>`, required, one per dictation, kept by the app until the
    dictation is filed.
- **Body,** `multipart/form-data`, in the names open-dictation's adapter already sends, plus
  voice-lab's:

| Part | Required | What |
| --- | --- | --- |
| `file` | yes | `recording.wav`, `audio/wav`: RIFF/WAVE, PCM s16le, mono, 16,000 Hz; 0.3 s to 15 min; at most 32 MiB |
| `sha256` | yes | lowercase hex SHA-256 of `file`'s bytes; the server hashes again and refuses a mismatch |
| `language` | no | `en` (the default), or a value the deployment allows |
| `prompt` | no | at most 1,000 characters of context (names, terms): Whisper's initial prompt. It is stored with the transcript it shaped |
| `model` | no | accepted only when it names the served model id; another is `422 model_not_served` |
| `response_format` | no | `json` (default) or `verbose_json`; both return the shape below |
| `recorded_at` | no | RFC 3339, when the recording started |
| `client` | no | `open-dictation/<version>` |
| `input_device` | no | the input device's name, at most 200 characters |

**The answer: `201 Created`** (or `200 OK` when an idempotent replay finds an existing
dictation), body `voice-lab.api.dictation-transcription/v1`:

```json
{
  "schema_version": "voice-lab.api.dictation-transcription/v1",
  "dictation_id": "dictation-20261208T221710Z-0123456789ab",
  "text": "Let's move the review to Thursday at three.",
  "language": "en",
  "duration_seconds": 3.84,
  "segments": [{"start_seconds": 0.0, "end_seconds": 3.6, "text": "Let's move the review to Thursday at three."}],
  "model": {"id": "openai/whisper-large-v3-turbo", "revision": "<40 hex>", "runtime": "<lock id>", "device": "gpu"},
  "audio_sha256": "<64 hex>",
  "transcript": 1,
  "filing": "staged",
  "timings_ms": {"waited": 2, "transcribed": 610, "total": 655}
}
```

**Compatibility.** `text` at the top level is what the app's generic adapter already reads.
Everything else is additive.

**Refusals:**

| Status | Code | When |
| --- | --- | --- |
| 400 | `invalid_request` | a malformed part, field or header |
| 401 | `unauthorized` | the token is missing or invalid |
| 403 | `client_scope` | the token may not call this route |
| 409 | `idempotency_conflict` | the key was used with other audio |
| 413 | `body_too_large` | the body is over the size limit |
| 415 | `unsupported_format` | not RIFF PCM s16le mono 16 kHz, or out of the duration bounds |
| 422 | `checksum_mismatch` | the bytes do not match `sha256` |
| 422 | `model_not_served` | `model` names another model |
| 503 | `transcriber_busy` | another dictation is being transcribed (with `Retry-After`) |
| 503 | `transcriber_unavailable` | no device can transcribe |
| 507 | `insufficient_storage` | the PC cannot stage the dictation |

**What is filed:**
- **Only a transcribed dictation is filed.** When transcription fails, nothing is staged, and the
  app keeps its WAV and retries with the same key, as it does today for a failed session.
- **Idempotency.** A replay with the same key and the same audio returns the existing dictation
  and transcribes nothing again. The key is kept for 30 days.

### 5.2 Cole's answer: `PUT /api/v1/dictations/{id}/correction`

The body is JSON, `voice-lab.api.dictation-correction/v1`:

```json
{"request_id": "<UUID v4>", "outcome": "edited", "text": "Let's move the review to Thursday at 3 pm.", "corrected_at": "2026-12-08T22:18:02Z", "transcript": 1}
```

- **`outcome`:**
  - `accepted`: the raw text was used as it was; no `text`;
  - `edited`: `text` is required, at most 100,000 characters;
  - `discarded`: Cole threw it away (decision 1).
- **The answer is `202 Accepted`** with the request's status, as corpus requests do (queued,
  then applied or refused by the publisher). It is idempotent by `request_id`.
- **A later correction stands.** It adds a record and keeps the history.
- **When the app sends it:** when the text is inserted or pasted (`accepted`, or `edited` when
  Cole changed it first), and when he discards the dictation.
- **What the app must change:** keep the provider's raw text apart from Cole's edit. Today
  `updateTranscript` overwrites it.

### 5.3 Reading and deleting

- **`GET /api/v1/dictations/{id}`** returns `voice-lab.api.dictation-status/v1`:
  - the filing state (`staged`, `filed`, `refused`, `deleted`);
  - the standing outcome;
  - each transcript's number and model pin;
  - the audio's digest and duration.

  It returns no audio.
- **`DELETE /api/v1/dictations/{id}`** answers `202 Accepted`. The publisher then removes the
  audio and every record of the dictation from the lab, and writes the tombstone (§6).
- **`GET /api/v1/dictations`** (desktop scope only) lists dictations, newest first, for a later
  screen and the CLI.

## 6. Retention and deletion

- **Kept until deleted** (decision 6): dictations are corpus, like takes.
- **Deleting one he regrets.** From the app (`DELETE`), or on the PC with `voice-lab dictation
  delete <id> --i-delete-this`. Both remove the audio and every record of it from the lab at the
  publisher's next pass, and leave a tombstone with no text and no audio. The tombstone keeps
  the digest so that the same bytes are not filed again.
- **Two places keep a deleted dictation for a while** (decision 7):
  - **The lab's read-only btrfs snapshots** (D-033) keep it until they age out: 14 days.
  - **The vault keeps every generation,** and nothing prunes them (docs/LIBRARY_VAULT.md,
    "Generations"). A dictation that was pushed stays, sealed, in the laptop vault's older
    generations. The next generation no longer carries it, but the older ones keep it until a
    vault prune exists. It is ciphertext, and only the PC's key (and the recovery sheet) opens
    it.
- **Never answered.** A dictation without a correction stays `filed` (decision 2). Its raw
  transcript is kept and it never trains.

## 7. The client

- **A Pocket ID client for open-dictation,** created by the owner (the agent cannot):
  - a public client, custom id `open-dictation`, no secret;
  - PKCE on, the authorization-code flow with a loopback redirect `http://127.0.0.1:*/callback`
    (as `voice-lab-desktop`'s; decision 8);
  - the consent screen on, allowed for the group `cole_default` only;
  - access tokens 15 minutes, refresh tokens 30 days, kept in the Air's Keychain by the app.
- **The door** gains `${OIDC_ISSUER}=open-dictation` in `EXTRA_JWT_ISSUERS` (in this
  repository, as the panel's).
- **The API** gains `--client-audience open-dictation`, mapped to a new scope,
  `dictation-client`. The token's `sub` is Cole's user id, as the allowed subject requires.
- **The scope's allow-list, fail-closed** (as `api.client_scope` is for the panel):

| Route | `dictation-client` |
| --- | --- |
| `GET /api/v1/meta` | yes |
| `POST /api/v1/dictations` | yes |
| `GET /api/v1/dictations/{id}` | yes |
| `PUT /api/v1/dictations/{id}/correction` | yes |
| `DELETE /api/v1/dictations/{id}` | yes |
| `GET /api/v1/dictations`, the corpus, intake, journey, `/view/`, speech, `/api/v1/status` | `403 client_scope` |

- **The desktop's full scope** reaches every dictation route. Speech and the panel's scope
  reach none.
- **The tailnet.** The Air reaches the PC's `voice-lab` node as Cole's devices do today. If
  infra's policy needs a change for the Air, that is the owner session's.
- **The Air's role.** The Air has been a thin client since 2026-11-23. open-dictation adds a
  recording app to it, which Cole chose. Nothing else of voice-lab's runs there.

## 8. The invariants, unchanged

- **Own hardware, nothing hosted** (D-028):
  - the model runs on the PC;
  - its weights come from Hugging Face once, at a pinned revision, with an explicit download
    flag;
  - no audio or text goes to a hosted service.
- **Audio, transcripts and records never enter Git** (`scripts/guard-private-assets`).
  Test fixtures are synthetic.
- **The strict validator:**
  - the declared SHA-256, size and audio format are checked twice: by the API, and by the
    publisher before filing;
  - a link, an undeclared file or a mismatch fails closed;
  - raw audio is content-addressed and write-protected, and only the publisher writes the lab.
- **Model revisions are immutable.** The model is pinned by revision and file digest, and its
  runtime is hash-locked, in its own environment, behind a versioned JSON worker contract.
- **Only Cole's voice:** the allowed subject (`cole-self`) is checked as for every route.
  Dictation is recording and transcription, not synthesis: D-046's synthesis rules (queued,
  asynchronous) do not apply, and no dictation is ever spoken.
- **Not trained on** until the opt-in record exists (§3.3).

## 9. Steps, once accepted

1. **Spike S-9 on the PC's card** (`gfx1030`, ROCm), on public audio only. It compares
   transformers-on-ROCm with whisper.cpp HIP/Vulkan, and measures for each:
   - latency at 3, 10, 60 and 600 s;
   - peak memory, which sets the budget;
   - word error rate on LibriSpeech test-clean;
   - the CPU fallback's speed.

   The result is recorded in D-061 and pins the model.
2. **The runtime and the worker.** The hash-locked runtime and its provisioning,
   `voice-lab.transcribe-worker/v1`, and `voice-lab-transcribe.service` in `deploy/host-manual/`,
   installed by the owner session. The GPU slot's budget rule goes into docs/SPEECH_API.md.
3. **Filing.** The contracts, classification rules, the publisher's dictation queue and its
   refusals, and the vault class (decision 5).
4. **The routes:** `POST`, `PUT …/correction`, `GET`, `DELETE`, the `dictation-client` scope
   and the door's issuer line, with a contract bundle `contracts/dictation-client.v1/` (as
   `corpus-client.v1`). open-dictation's agent builds its provider from that bundle once this
   step lands.
5. **The CLI:** `voice-lab dictation list|show|delete` and `training opt-in|opt-out`.
6. **The training opt-in in dataset building,** with B1's corpus selection on the PC.

Each step is a PR with tests and the usual verify and CI.

## 10. Owner decisions

Each lists the options; the first is recommended.

1. **A discarded dictation**
   - **Deleted at once, with a tombstone** (as `DELETE`). A discard is usually a misfire or
     something not meant to be kept.
   - Filed and marked `discarded`: kept and never trained, so it could be recovered.
2. **A dictation never answered** (the app crashed, or Cole closed it)
   - **Stays `filed` with its raw transcript, never trained.**
   - Counted as `accepted` after N days.
3. **The GPU while a long job holds it**
   - **Transcription as a co-tenant with a reserved memory budget, and a CPU fallback**
     (§4.3). This adds one rule to the GPU slot.
   - CPU only, always: no GPU, an estimated 20 s for a minute of dictation (S-9 measures it).
   - The GPU, and `503 transcriber_unavailable` while a long job holds it.
4. **The model and the language**
   - **Whisper large-v3-turbo, pinned after S-9, English only.**
   - The same, with language detection.
   - distil-large-v3.5 (English only, faster).
   - Another, for example from scshafe-STT's notes, which the owner session can relay.
5. **Dictations in the vault**
   - **Their own opt-in class, `dictation`,** added to the laptop's approval and binding once.
     They are backed up, and the approval names them because their text is more private than
     read prompts.
   - Inside `recordings` and `records`: no new approval.
   - Not copied: no backup, but a deletion is complete within 14 days.
6. **Retention**
   - **Kept until deleted.**
   - Deleted after N days unless the training opt-in covers them.
7. **A regretted deletion and the vault's older generations**
   - **Delete from the PC at once.** The snapshots keep it 14 days, and the vault's older
     sealed generations keep it until a vault prune exists (a separate design, if wanted).
   - Do not copy dictations to the vault until a vault prune exists (decision 5's last option).
8. **open-dictation's sign-in**
   - **Authorization code with PKCE and a loopback redirect,** as the desktop app does.
   - The device code flow, as the house panel does.
9. **The training opt-in**
   - **A standing owner record written on the PC by CLI,** revocable, and per dataset
     `--include-dictations`, taking only `accepted` and `edited` dictations (§3.3).
   - Per dictation, from the app.
10. **Automatic correction proposals**
    - **The record is defined now; nothing writes it in v1.**
    - A proposer now, for example a vocabulary list of names Cole confirms.
