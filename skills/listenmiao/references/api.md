# HTTP API

Use the API only for what `<asr>` does not cover: editing segment text or timing, counting hotword tokens, and (when the user asks) retuning, switching the hardware profile or updating. The full, machine-readable spec is `docs/openapi.yaml` in the install folder, which matches the running service, or <https://raw.githubusercontent.com/Scorpio-meow/ListenMiao/v0.7.30/docs/openapi.yaml> for the release this skill came with; it is long, so search it for the operation you need instead of reading it whole.

All paths except `/metrics` are under `/api` on the service URL. Errors come back as `{"detail": "<reason>"}` (422 validation errors: `detail` is a list).

## Authentication and host names

- When the service has an access token, send `Authorization: Bearer <token>` on every request except `GET /api/health` and `GET /metrics`: `$ASR_AGENT_TOKEN` when it is set and not `off`, otherwise `$ASR_ACCESS_TOKEN` if the user already put it in your environment. If neither is set, ask the user to set `ASR_AGENT_TOKEN`; don't look for a token or open `.env`. Reference the environment variable; never paste the token into a command line you show the user, and send it only to the service named by `ASR_HOST` and `ASR_PORT`.
- The agent token (`ASR_AGENT_TOKEN`) may only make `GET` requests (except `GET /api/update`, which answers 403 too), `POST /api/jobs`, `POST /api/hotwords/count`, `PATCH /api/jobs/{id}/speakers/{speaker_id}` and `POST /api/jobs/{id}/renders`. Every other write, including cancelling a job or a burn-in, answers 403 `代理專用權杖不能做這件事，請在網頁操作`: stop and tell the user (see `setup.md`, Agent token) instead of switching tokens.
- `POST /api/session` and `DELETE /api/session` are the web app's login and logout. Login sets a cookie that is new on every login, lasts 30 days and survives service restarts; logout invalidates it on the server and clears it. `GET /api/sessions` counts the logged-in browsers and `DELETE /api/sessions` logs out all the others. The agent token can't log in or log others out. Clients with a bearer token don't need either.
- The `Host` you connect with must be in `ASR_ALLOWED_HOSTS`, otherwise every request gets 400. Locally use `127.0.0.1` or `localhost`.

## Non-ASCII request bodies on Windows

Windows PowerShell 5.1 passes arguments to `curl.exe` in the ANSI code page, so Chinese text inside `-d '{...}'` reaches the service garbled. Write the JSON to a UTF-8 file and send the file:

```
curl -X PATCH -H "Content-Type: application/json; charset=utf-8" --data-binary @body.json http://127.0.0.1:7860/api/jobs/<id>/segments/3
```

Git Bash, Linux and macOS shells send UTF-8 and are fine. Prefer `<asr>` whenever it has a command for the job; it handles encoding itself.

## Endpoints

| Method and path | Use |
| --- | --- |
| `GET /api/health` | `{"status": "ok"}` when the service is up |
| `GET /metrics` | Prometheus text-format metrics for monitoring systems: queued and running jobs and burn-ins, finished counts, audio and recognition seconds, model state, inference process system memory (not GPU memory). No token needed; the scraper's host name must be in `ASR_ALLOWED_HOSTS` |
| `GET /api/config` | Models and their state, hardware profile, diarization and punctuation availability, export formats, limits, and `version` (`current`, `released` date) |
| `GET /api/update` | Asks GitHub for the latest release: `current`, `latest`, `newer`, `published`, `url`, and `how`, the instructions to follow when this install can't update from the web app (`null` when it can). 502 when GitHub is unreachable. 403 with the agent token: ask the user to check in the web app. |
| `POST /api/update` | 202 `{"restarting": true}`: the service shuts down and its start script installs the latest release and restarts it. 409 with the reason while jobs or burn-ins are running, or when `how` isn't `null`. Only on the user's request; prefer letting them click 立即更新 in the web app. |
| `POST /api/hotwords/count` | `{"model": "<id>", "text": "<hotwords>"}` → `{"tokens": 15, "limit": 223}`; check long hotwords before submitting |
| `GET /api/jobs` / `GET /api/jobs/{id}` | Job list / one job with `status`, `stage`, `progress`, `estimated_seconds` and, when done, `result` |
| `POST /api/jobs` | multipart: `model`, `speakers` (`off`/`auto`/count), `punctuation` (`on`/`off`), optional `hotwords`, `file` → 202 with the job |
| `DELETE /api/jobs/{id}` | Cancel a queued or running job |
| `GET /api/jobs/{id}/export/{fmt}` | `txt`, `srt`, `vtt`, `ass`, `md`, `docx`, `json`. In `json`, each entry of `speakers` has `id`, `name`, `seconds`, `voice_match` (`true` when the name was filled in automatically from the voice library: a guess to confirm with the user) and `similarity` (0–1 for such a match, otherwise `null`) |
| `PATCH /api/jobs/{id}/segments/{index}` | `{"text": "..."}`: replace the text of one segment (0-based); timing unchanged; 1–500 characters |
| `PUT /api/jobs/{id}/transcript` | Replace all segments and speakers; see below |
| `PATCH /api/jobs/{id}/speakers/{speaker_id}` | `{"name": "..."}` (≤ 40 characters) |
| `POST /api/jobs/{id}/renders`, `GET /api/renders/{id}`, `GET /api/renders/{id}/file`, `DELETE /api/renders/{id}` | Burn-in: upload the original video as multipart `file`, poll, download, cancel |
| `GET`/`PUT /api/glossary` | `{"hotwords": "...", "replacements": [{"find": "...", "replace": "..."}]}`; `PUT` replaces the whole glossary |
| `GET`/`POST /api/voices`, `DELETE /api/voices/{id}` | Voice library; `POST` body `{"job_id": "...", "speaker_id": "S1"}`. `POST` answers 409 without saving when the voice sounds more like another person in the library; send it again with `"confirm": true` only after the user confirms it is the same person |
| `GET /api/performance` | `memory` (inference process, available and total bytes right now) and `runs`: the last 200 successful transcriptions, newest first, each with `finished_at`, `model`, `settings`, `audio_seconds`, `processing_seconds` (recognition only), memory at the end and `on_battery` |
| `POST /api/hardware/retune` | Re-detect hardware and re-tune (7–35 min, no transcription meanwhile). Only on the user's request. |
| `POST /api/hardware/settings` | `{"label": "<hardware.tuning.candidates[].label from /api/config>"}`: switch to another measured profile. Only on the user's request. |

## Editing a whole transcript

`PUT /api/jobs/{id}/transcript` carries the full result back, guarded by a revision number so it can't overwrite edits made elsewhere:

1. `GET /api/jobs/{id}` and read `result.revision`, `result.segments` (`start`, `end`, `text`, `speaker`) and `result.speakers` (`id`, `name`, `voice_id`, `similarity`). A speaker with both `voice_id` and `similarity` was named automatically from the voice library; with `voice_id` alone, the user remembered that voice.
2. Change what you need: fix text, move a segment to another speaker, merge or split segments (times in seconds, two decimals, within the audio length, sorted by `start`).
3. Send `{"revision": <same number>, "segments": [...], "speakers": [...]}`. 409 means someone edited it meanwhile: fetch again and redo the change.

Speakers with no remaining segments are removed. A new speaker id (`S5`) has no voiceprint, so it can't be remembered in the voice library; don't reuse ids from `result.voiceprint_speakers`. For transcripts without diarization, `speakers` and every `speaker` are `null`; to label speakers by hand, send a `speakers` list and give every segment one of its ids.

Only edit a transcript when the user asked for that change; the web editor is the better tool for proofreading by hand.
