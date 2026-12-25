# HTTP API

Use the API only for what `<asr>` does not cover: editing segment text or timing, counting hotword tokens, and (when the user asks) retuning, switching the hardware profile or updating. The full, machine-readable spec is `docs/openapi.yaml` in the install folder, which matches the running service, or <https://raw.githubusercontent.com/Scorpio-meow/ListenMiao/v0.7.32/docs/openapi.yaml> for the release this skill came with; it is long, so search it for the operation you need instead of reading it whole.

All paths except `/metrics` are under `/api` on the service URL. Errors come back as `{"detail": "<reason>"}` (422 validation errors: `detail` is a list).

## Authentication and host names

- When the service has an access token, every user signs in or sends a token of their own. Send `Authorization: Bearer <token>` on every request except `GET /api/health`, `POST /api/service-proof` and `GET /metrics`: `$ASR_AGENT_TOKEN` when it is set and not `off`, otherwise `$ASR_ACCESS_TOKEN` if the user already put it in your environment. If neither is set, ask the user to set `ASR_AGENT_TOKEN`; don't look for a token or open `.env`. Reference the environment variable; never paste the token into a command line you show the user, and send it only to the service named by `ASR_HOST` and `ASR_PORT`. Run `<asr> status` first: it makes a service on this computer prove that it knows the token before sending it. If it says `沒有送出權杖`, don't send the token with your own request either.
- The agent token (`ASR_AGENT_TOKEN`) may only make `GET` requests (except `GET /api/update`, `GET /api/account` and `GET /api/users`, which answer 403 too), `POST /api/jobs`, `POST /api/hotwords/count`, `PATCH /api/jobs/{id}/speakers/{speaker_id}` and `POST /api/jobs/{id}/renders`. Every other write, including cancelling a job or a burn-in and changing who can see a job, answers 403 `代理專用權杖不能做這件事，請在網頁操作`: stop and tell the user (see `setup.md`, Agent token) instead of switching tokens.
- `POST /api/session` and `DELETE /api/session` are the web app's login (`{"token": "..."}`, or `{"name": "...", "password": "..."}`) and logout. Login sets a cookie that is new on every login, lasts 30 days and survives service restarts; logout invalidates it on the server and clears it. `GET /api/sessions` counts the browsers logged in to the same account and `DELETE /api/sessions` logs out all the others. The agent token can't log in or log others out. Clients with a bearer token don't need either, nor the `X-ListenMiao-User` header the web app sends.
- 429 means too many wrong tokens or passwords from this address in the last minute: stop and wait a minute instead of retrying.
- The `Host` you connect with must be in `ASR_ALLOWED_HOSTS`, otherwise every request gets 400. Locally use `127.0.0.1` or `localhost`.

## Accounts and permissions

Whoever holds the service's own `ASR_ACCESS_TOKEN` is the one administrator (`id` `admin`, name 管理員). Other people get accounts from the administrator, each with a personal token and, if they create one in the web app, their own agent token; on their computer those go in `ASR_ACCESS_TOKEN` and `ASR_AGENT_TOKEN`. `GET /api/config` tells you whose token you are using in `user`. With `ASR_ACCESS_TOKEN=off` there are no accounts and every request acts as the administrator.

- A token sees the jobs its account submitted, plus jobs made public or shared with that account. A job it can't see answers 404, the same as one that doesn't exist. The administrator's access token sees every job; no agent token does, the administrator's included.
- Only the submitter can edit a transcript, rename speakers, remember voices or change sharing. Anyone else who can see the job gets 403 `只有送出這個工作的人能修改它`, the administrator included. Check `mine` before editing; when it is `false`, tell the user who submitted it (`owner.name`) instead of retrying. Viewers can still read, export and burn subtitles.
- Cancelling a job: its submitter or the administrator. A burn-in can only be seen, downloaded and cancelled by whoever started it, or the administrator.
- The glossary is per account. The voice library is shared by everyone; only the first person to remember a voice (`owner`) or the administrator can delete it.
- Updating, retuning, switching the hardware profile and managing users need the administrator's access token; others get 403 `只有管理員能做這件事`. `GET /api/performance` also works with the administrator's agent token.

Passwords, tokens, users and sharing are for the user to manage in the web app (the account name in the toolbar; 分享 beside an open job). Don't call `/api/account`, `/api/users` or `PUT /api/jobs/{id}/sharing` for them unless they ask, and never print a token those endpoints return.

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
| `POST /api/service-proof` | How `<asr>` checks the service before it sends a token; you never need to call it |
| `GET /metrics` | Prometheus text-format metrics for monitoring systems: queued and running jobs and burn-ins, finished counts, audio and recognition seconds, model state, inference process system memory (not GPU memory). No token needed; the scraper's host name must be in `ASR_ALLOWED_HOSTS` |
| `GET /api/config` | Models and their state, hardware profile, diarization and punctuation availability, export formats, limits, `user` (`id`, `name`, `admin`: whose token this is), `sharing` (whether there are other users to share with) and `version` (`current`, `released` date) |
| `GET /api/update` | Asks GitHub for the latest release: `current`, `latest`, `newer`, `published`, `url`, and `how`, the instructions to follow when this install can't update from the web app (`null` when it can). 502 when GitHub is unreachable. Administrator only, and 403 with the agent token: ask the user to check in the web app. |
| `POST /api/update` | 202 `{"restarting": true}`: the service shuts down and its start script installs the latest release and restarts it. Administrator only. 409 with the reason while uploads, jobs or burn-ins are running, or when `how` isn't `null`. Only on the user's request; prefer letting them click 立即更新 in the web app. |
| `POST /api/hotwords/count` | `{"model": "<id>", "text": "<hotwords>"}` → `{"tokens": 15, "limit": 223}`; check long hotwords before submitting |
| `GET /api/jobs` / `GET /api/jobs/{id}` | The jobs you can see / one job with `status`, `stage`, `progress`, `estimated_seconds` and, when done, `result`. Both have `owner` (`id`, `name`) and `mine`. One job also has `hotwords` and `sharing` (`public`, `users`), which are `null` unless you submitted it or are the administrator |
| `POST /api/jobs` | multipart: `model`, `speakers` (`off`/`auto`/count), `punctuation` (`on`/`off`), optional `hotwords`, `file` → 202 with the job |
| `DELETE /api/jobs/{id}` | Cancel a queued or running job (its submitter or the administrator) |
| `PUT /api/jobs/{id}/sharing` | `{"public": false, "users": ["<user id>"]}`: replaces who else can see the job, read-only; submitter only. `public` means every signed-in user of this service. 422 for an unknown user id. Only on the user's request. |
| `GET /api/jobs/{id}/export/{fmt}` | `txt`, `srt`, `vtt`, `ass`, `md`, `docx`, `json`. In `json`, each entry of `speakers` has `id`, `name`, `seconds`, `voice_match` (`true` when the name was filled in automatically from the voice library: a guess to confirm with the user) and `similarity` (0–1 for such a match, otherwise `null`) |
| `PATCH /api/jobs/{id}/segments/{index}` | `{"text": "..."}`: replace the text of one segment (0-based); timing unchanged; 1–500 characters |
| `PUT /api/jobs/{id}/transcript` | Replace all segments and speakers; see below |
| `PATCH /api/jobs/{id}/speakers/{speaker_id}` | `{"name": "..."}` (≤ 40 characters) |
| `POST /api/jobs/{id}/renders`, `GET /api/renders/{id}`, `GET /api/renders/{id}/file`, `DELETE /api/renders/{id}` | Burn-in: upload the original video as multipart `file`, poll, download, cancel |
| `GET`/`PUT /api/glossary` | `{"hotwords": "...", "replacements": [{"find": "...", "replace": "..."}]}`; `PUT` replaces the whole glossary. Each account has its own |
| `GET`/`POST /api/voices`, `DELETE /api/voices/{id}` | Voice library, shared by all users; each voice has `owner` and `removable` (whether you may delete it). `POST` body `{"job_id": "...", "speaker_id": "S1"}`. `POST` answers 409 without saving when the voice sounds more like another person in the library, or when another user recorded this name and the voices don't match (likely a different person with the same name: use another name). Only when the 409 has `"confirmable": true` can you send it again with `"confirm": true`, after the user confirms it is the same person |
| `GET /api/performance` | `memory` (inference process, available and total bytes right now) and `runs`: the last 200 successful transcriptions, newest first, each with `finished_at`, `model`, `settings`, `audio_seconds`, `processing_seconds` (recognition only), memory at the end and `on_battery`. 403 for accounts other than the administrator's |
| `POST /api/hardware/retune` | Re-detect hardware and re-tune (7–35 min, no transcription meanwhile). Administrator only, and only on the user's request. |
| `POST /api/hardware/settings` | `{"label": "<hardware.tuning.candidates[].label from /api/config>"}`: switch to another measured profile. Administrator only, and only on the user's request. |
| `GET /api/account`, `PUT /api/account/password`, `POST /api/account/token`, `POST`/`DELETE /api/account/agent-token` | The caller's own account: read it, set a password, renew the personal token, create or revoke the agent token. The writes except `DELETE` need `current`, the current password or token; the administrator gets 409 because those tokens live in `.env`, and so does a request whose password or token was changed while it was being processed |
| `GET`/`POST /api/users`, `POST /api/users/{id}/reset`, `DELETE /api/users/{id}` | List users (`id` and `name`; more for the administrator) / add, reset, delete one (administrator only). Deleting also deletes that person's jobs, transcripts, burned videos and glossary and can't be undone |

## Editing a whole transcript

`PUT /api/jobs/{id}/transcript` carries the full result back, guarded by a revision number so it can't overwrite edits made elsewhere. Only the job's submitter can do this (`mine` is `true`):

1. `GET /api/jobs/{id}` and read `result.revision`, `result.segments` (`start`, `end`, `text`, `speaker`) and `result.speakers` (`id`, `name`, `voice_id`, `similarity`). A speaker with both `voice_id` and `similarity` was named automatically from the voice library; with `voice_id` alone, the user remembered that voice.
2. Change what you need: fix text, move a segment to another speaker, merge or split segments (times in seconds, two decimals, within the audio length, sorted by `start`).
3. Send `{"revision": <same number>, "segments": [...], "speakers": [...]}`. 409 means someone edited it meanwhile: fetch again and redo the change.

Speakers with no remaining segments are removed. A new speaker id (`S5`) has no voiceprint, so it can't be remembered in the voice library; don't reuse ids from `result.voiceprint_speakers`. For transcripts without diarization, `speakers` and every `speaker` are `null`; to label speakers by hand, send a `speakers` list and give every segment one of its ids.

Only edit a transcript when the user asked for that change; the web editor is the better tool for proofreading by hand.
