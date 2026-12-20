# The video primitive: one asset, many uses

Status: **PLANNED, nothing built.** Revised 2026-12-20 after a read-only investigation of what exists
(§2) and the author's direction the same day (§1). Replaces the 2026-11-15 proposal, whose decisions are
carried forward in §4 and marked where they changed. **Not authorized to build:** this is a separate
project after Webinar Sales P5/P6. No MediaConvert job has ever been submitted in this account.

## 1. Direction (author, 2026-12-20)

Video is a **centralized, feature-agnostic primitive**, not a webinar optimization. A single video asset
is reusable across features without a second upload, a second copy or a second transcode.

| Consumer | State today |
|---|---|
| Automated webinars (recording, replay) | built; plays the uploaded file |
| Landing pages (hero video) | built; plays the uploaded file |
| Product videos, Media Gallery (`MediaListField`) | built; plays the uploaded file |
| Media Poster (social composer, publishes through Outstand) | built; sends the uploaded file |
| AI Video Generator (`../ai-video-generator`, Higgsfield) | built; keeps its own private `Videos` bucket |
| Video courses | **future consumer. Not authorization to build.** |
| Video advertising | **future consumer. Not authorization to build.** |

**What stays outside the primitive.** Webinar synchronization (the session clock, the seek rules, the
drift correction of `WEBINAR_SALES.md` §26.35), course progress, advertising campaigns. The primitive
answers "what can be played or exported for this asset, and is it ready". It never knows why.

**Where it lives.** In the existing image service (`../image-processing`): it already presigns video
uploads, imports video from a link, keeps a private original, keeps a metadata record per upload and
fronts a CDN. No new service. `stripe-link` still stores and processes no media (`CLAUDE.md`,
`docs/EXTERNAL_SERVICES.md`).

## 2. What exists today (verified 2026-12-20, read-only)

Implemented, as opposed to what AWS could do:

- **No transcode of any kind.** `imageProcessorApp.js` copies a non-image upload unchanged to the delivery
  bucket as `original.<ext>`. MediaConvert: zero jobs, zero job templates, default queue only.
- **Every player is a plain `<video src>`** on that one file: the webinar player and replay
  (`runtime/html.py`, `runtime/webinar_room.py`), the landing hero video. No manifest, no quality switching.
- **One upload path for everyone:** `uploadVideo` / `importVideoFromUrl` in `dashboard/src/api/uploads.js`,
  through the upload proxy, into the image service. The webinar builder has no implementation of its own.
- **All 19 video objects in the delivery bucket are single MP4s**, 4.42 GB. No `.m3u8`, no segments.

  | DEV file | Size | Length | Frame | Bitrate | Index (`moov`) |
  |---|---|---|---|---|---|
  | webinar recording (the same file, uploaded 3 times) | 1,178 MB | 57.0 min | 521x1080 (portrait) | 2.76 Mbps | at the END |
  | webinar recording (uploaded twice) | 153 MB | 19.5 min | 1728x1080 | 1.05 Mbps | at the END |
  | offer clip | 95 MB | 0.9 min | 1920x1080 | 13.6 Mbps | at the END |
  | offer clip | 77 MB | 1.6 min | 608x1080 (portrait) | 6.6 Mbps | at the front |

  Three consequences: a browser must fetch the tail of a recording before it can start; nothing bounds
  bitrate (13.6 Mbps does not play on a weak mobile connection); and duplicates are stored in full (about
  7 of the 8.6 GB of video across the two buckets is one recording, three times, twice).
- **The original is kept twice.** Private in the upload bucket (public access fully blocked, no bucket
  policy) and byte-identical in the public delivery bucket. Neither bucket has a lifecycle rule.
- **The record of an upload has no owner.** The metadata table row (`PK = id`) carries id, base key,
  bucket, status and URLs. A tenant id is passed only by the import-from-a-link path. Keys carry no tenant.
  Isolation today is an unguessable id on a public path.
- **Useful things already in place:** the metadata table has string `PK`/`SK` and three spare-capable
  indexes, so asset, derivative and reference rows fit without a new table; the CDN
  (`images.juniorbay.com`, price class 100, HTTP/2) honours range requests and **already writes access
  logs**; the id of an upload is the folder name in every URL the service hands out (verified against the
  service's status answer for images, §26.34; `events/<id>/original.mp4` follows the same rule).
- **One stack serves every environment.** `image-processing-stack` has no dev/prod split. A change there is
  a production change. That shapes the phases (§7): additive, and off until switched on.

## 3. The primitive

### 3.1 Identity and metadata

A **video asset** is one record in the image service's metadata table, keyed by the id the upload already
gets. It is the only thing consumers hold. A document stores the asset id (and, for compatibility, may keep
the URL it has today); it never stores a derivative's address.

| Field | Meaning |
|---|---|
| `id`, `tenant_id`, `created_at`, `created_by` (feature name, informational) | identity and owner |
| `source` | key, bytes, checksum, container, codec, width, height, rotation, duration, frame rate, bitrate, audio |
| `state` | `uploaded` -> `probed` -> `processing` -> `ready`, or `failed` (with a reason a tenant can act on) |
| `derivatives{}` | keyed by `profile@version`: state, job id, output keys, bytes, output minutes |
| `visibility` | `public` or `protected` (§3.7) |
| `references` | rows naming who uses the asset (§3.8) |
| `usage` | processing minutes and stored bytes, for attribution (§3.9) |

**One upload, one asset, however many times the file arrives.** The checksum S3 computes at upload is
compared within the tenant: the same file from the same tenant resolves to the asset that already exists.
Never across tenants: that would let one tenant learn another holds a file.

### 3.2 The original is preserved, privately

The upload bucket is already private and already holds the original. Once an asset has its derivatives,
the original is **not** copied to the public bucket and is never served. It is kept for re-processing and
exports, and moved by lifecycle rule to cheaper storage (Standard-IA after 30 days; Glacier Instant
Retrieval after 90 is the option for long-lived course libraries, §6). It is deleted only by §3.8.

### 3.3 Source-aware HLS

The ladder is **computed from the probe**, not fixed:

- Rungs are defined on the **short side** of the frame, so a portrait recording gets a portrait ladder. Only
  one dimension is set; the other follows the source's aspect ratio, rounded to even pixels. Nothing is
  stretched, padded or cropped by a streaming profile.
- **No rung larger than the source**, in pixels or in bitrate. A 521x1080 recording gets 521-wide and
  smaller, never a "1080p" 1920 frame. A 480p upload gets one or two rungs, not four.
- Candidate rungs: 1080, 720, 480, 360 on the short side. The **profile** caps the top (webinars and
  courses: 720, the 2026-11-15 finding that 1080 doubles delivery for a face and a slide deck; landing and
  product video: 1080).
- Quality-defined variable bitrate with a ceiling per rung, 2-second keyframes aligned across rungs,
  6-second segments, H.264 + AAC, one master playlist.

### 3.4 Fast-start MP4

Each streaming profile also produces **one** MP4 at its top rung with the index at the front. It is the
fallback when HLS cannot play, the file a short loop uses instead of a manifest (a hero video should not
need a library), and the input for exports. It replaces serving the original.

### 3.5 Export profiles, on demand

Named, versioned profiles produced **only when a consumer asks**: vertical, square and landscape social
formats for Media Poster; advertising formats when that consumer exists. Each profile owns its platform's
limits (frame, length, bitrate, container), taken from the platform's current specification when the
profile is written, so no consumer hardcodes them. A profile that has to change the frame says how
(fit with bars, or crop to a stated region); a streaming profile never does.

### 3.6 Idempotent processing and reuse

- A derivative is identified by `(asset id, profile, profile version, parameters)`. Its output path is
  derived from that, and the job is submitted with that identity as MediaConvert's client request token.
- Asking for a derivative that exists returns it. Asking for one in progress returns the job. Two consumers
  asking at once produce one job: the claim is a conditional write on the asset record.
- Changing a profile is a new **version**; old derivatives stay valid until nothing refers to them.

### 3.7 Tenant isolation, public and protected playback

- Every asset carries `tenant_id` from creation (the upload proxy already knows the caller's tenant and
  passes it only for imports today). Every primitive call is checked against it.
- `public`: served from the CDN as today. Right for landing pages, products, social.
- `protected`: a separate path the CDN serves only with a signed, expiring grant. **The consumer decides
  who may watch** (a registrant, a buyer, an enrolled student) and asks the primitive for a grant; the
  primitive never learns the rule. Today a paid webinar's recording is on a public path.

### 3.8 Reference-aware deletion and lifecycle

- A consumer **adds a reference** when a document starts using an asset and **releases** it when it stops
  (`{feature, tenant, document id}`). Deleting a product, page or event releases; it does not delete media.
- An asset with no references enters a grace period (30 days), then its derivatives are deleted, then its
  original. A tenant-wide deletion (test-data reset, account closure) releases everything the tenant holds.
- A failed read is never a delete. An asset whose references cannot be counted is kept.

### 3.9 Cost attribution per tenant

| Cost | Source of truth |
|---|---|
| Processing | output minutes per job, from the job-completion event, written to the asset record |
| Storage | bytes per original and derivative, written when each is created |
| Delivery | the CDN access logs that already exist, aggregated by path -> asset -> tenant, monthly |

Attribution is recorded from T1; **billing on it is a pricing decision, not part of this plan**
(`project_webinar_pricing`).

### 3.10 Existing videos keep working

- Every URL handed out so far stays valid. Nothing is moved or rewritten.
- A document that holds a URL and no asset id is resolved by the id in the URL. If an asset record with
  ready derivatives exists, the player gets them; otherwise it plays the file as today.
- Adoption is on demand and per asset: create the record from the existing object, process it, and the
  same document plays the stream at its next render. No bulk migration is required to ship.
- The five legacy files under `video/` and `videos/` with free-form names are left exactly as they are.

### 3.11 Integration contract

Reached through `stripe-link`'s existing upload proxy; consumers never call the image service directly.

| Call | Purpose | Exists |
|---|---|---|
| create upload / import from a link | make an asset | yes (asset record is new) |
| get status | `state`, `source`, `playback {hls, mp4, poster}`, per-derivative state | yes, extended |
| ensure derivative `{profile}` | request a profile; idempotent | new |
| add / release reference | §3.8 | new |
| playback grant | §3.7, protected assets only | new |
| event `video.asset.ready` / `.failed` | asynchronous notice on the event bus | new |

No synchronous Lambda-to-Lambda chain across stacks: status is polled as today, or the event is consumed.

| Consumer | Uses | Stays in the consumer |
|---|---|---|
| Automated webinars | `stream` capped 720; later `protected` | session clock, seek rules, drift correction, readiness gate |
| Landing pages, product video, Media Gallery | `stream` capped 1080, or the MP4 for loops | placement, poster choice |
| Media Poster | export profiles | which networks, scheduling |
| AI Video Generator | registers its output as an asset | prompts, spend, approval queue |
| Video courses (future) | `stream`, `protected` | enrolment, progress |
| Video advertising (future) | export profiles | campaigns, spend |

### 3.12 Status, retries, failure

- Processing is asynchronous. A job runs for a time comparable to the recording's length (unmeasured here;
  T0 measures it). The dashboard shows the asset's state wherever a video is chosen.
- **A failure never takes a video offline.** Until an asset is `ready`, the original file is what plays.
- A job that errors is retried twice with a delay; then the asset is `failed` with a reason. A job that
  never reports back is found by a periodic sweep. Messages that cannot be handled go to a dead-letter queue.
- A consumer that needs readiness (a webinar about to start) asks; the primitive does not block uploads.

### 3.13 The player (in `stripe-link`)

One shared player module in the runtime, used by every published surface: native HLS where the browser has
it (Safari, iOS), a streaming library elsewhere, the MP4 when neither works. The library is loaded only on
a page that has a player; published pages carry no external script today, so it is served from Junior Bay's
own asset CDN. Feature behaviour (the webinar's clock) sits on top of the module, not inside it.

## 4. Decisions

| Decision | Status |
|---|---|
| Accept MP4, MOV, WebM; deliver H.264/AAC | carried from 2026-11-15 |
| The original is private and never served once derivatives exist | carried |
| Playback stays a broadcast for webinars; streaming changes quality, never position | carried |
| The tenant pays delivery; price by attendees | carried (`project_webinar_pricing`) |
| Fixed 1080/720/480 ladder | **replaced** by the source-aware ladder with a per-profile cap (§3.3) |
| Webinar-only scope | **replaced** by a shared primitive (§1) |
| Signed playback | was an open question; now `protected` visibility, phase T5 |
| Landing video shares the pipeline | was an open question; now yes, by design |

## 5. Costs (list prices read 2026-12-20; US West (Oregon))

| Item | Price | Source |
|---|---|---|
| MediaConvert Basic, H.264, up to 30 fps, per output minute | SD $0.0075, HD $0.015, 4K $0.03 | AWS Pricing API |
| ... 30-60 fps | x1.25 | AWS pricing page |
| ... minimum billed per output | 10 seconds | AWS pricing page |
| CloudFront to viewers, US/Canada/Europe | first 1 TB per month free, then $0.085/GB | AWS pricing page |
| CloudFront HTTPS requests | first 10M per month free, then $0.01 per 10,000 | AWS pricing page |
| S3 Standard / Standard-IA / Glacier Instant Retrieval, per GB-month | $0.023 / $0.0125 / $0.004 | AWS Pricing API |
| S3 to CloudFront | free | AWS pricing page |
| Retrieval fees for IA and Glacier IR | **not verified** | - |
| Whether a portrait 521x1080 output is billed SD or HD | **not verified**; T0 answers it with one job | - |

**Per source minute, `stream` capped at 720** (720 + 480 + 360 + one 720 MP4): $0.015 + $0.0075 +
$0.0075 + $0.015 = **$0.045**. Capped at 1080 adds $0.015 for the rung and makes the MP4 a 1080 one:
$0.06. Each export profile: $0.0075 or $0.015 per minute, only when asked for.

| Worked example | Today | With the primitive |
|---|---|---|
| Process a 57-minute webinar, once | $0 | about $2.57 |
| Store it, per month (ladder ceilings: about 4.4 Mbps of HLS + 2.4 Mbps MP4) | $0.05 (two copies of the original) | about $0.07, plus the original at $0.015 in IA |
| Deliver one full viewing | 1.18 GB, about $0.10 | about 1.0 GB at the 720 ceiling, 0.5 GB at 480; less in practice |
| ... 100 attendees | about $10 | about $4-9 |

Read the last two rows carefully: for a recording that is already efficiently encoded, **adaptive
streaming buys continuity on weak connections, not a large saving**. The saving is real for bloated
uploads (the 13.6 Mbps clip becomes about 5) and for viewers who end up on a smaller rung. The first
terabyte each month is free, about 850 full viewings of that recording. Per-request cost is negligible
(about 600 segment requests per hour-long viewing). Delivery remains the cost that scales.

## 6. CloudFormation capacity

| Stack | Measured now | Change | After |
|---|---|---|---|
| `image-processing-stack` | 41 resources, about 42 KB processed (limits 500 / 1,000,000) | T1-T2: about +10 to +14 resources (MediaConvert role; submit and completion functions with roles; job-state rule and permission; sweep schedule; dead-letter queue; alarms). T5: about +3 (key group, public key, origin access). | about 55-58 resources; far inside Normal |
| `jb-stripe-link-stack-dev` | 645,168 B, 325 resources, Normal | **+0 resources expected**: player script and proxy actions are code in existing functions, on existing routes | unchanged |
| `jb-stripe-link-data-dev` | untouched since 8 Dec | +0 | unchanged |

These are estimates until each phase is written; each phase states its measured impact before deploy
(`scripts/capacity_report.py --local`, and the image stack's own count). No new stack and no new table are
needed: the asset record lives in the metadata table that exists.

## 7. Phases

Each phase is separately authorized. Because the image stack serves production (§2), every phase there is
additive and switched off by a stack parameter until its own acceptance.

| Phase | What | Where |
|---|---|---|
| **T0** | Decisions (§8) and one measured job on a DEV recording: real output sizes, job duration, the portrait billing class, the streaming library's size. Cost under $5. | image service, manual |
| **T1** | The asset record for every new video upload: tenant, probe, checksum, same-file reuse. No processing. | image service; proxy passes the tenant |
| **T2** | The `stream` profile: source-aware HLS + fast-start MP4, status, retries, failure, events. Off by default. | image service |
| **T3** | The shared player with fallback. First consumer the webinar (with a readiness line on the Events screen), then landing, product and gallery video. | stripe-link |
| **T4** | References, deletion, lifecycle rules; adoption of existing videos on demand. | both |
| **T5** | Protected playback and grants. | image service; webinar consumer |
| **T6** | Export profiles on demand; AI Video Generator registers its outputs as assets. | image service; consumers |
| **T7** | Per-tenant cost report from the records and the CDN logs. | image service; admin site |

## 8. Open decisions before T1

1. **Stack risk.** Keep extending the single shared image stack (recommended: no duplication, huge
   headroom), or first give it a dev/prod split. The second is safer and is its own project.
2. **Top rung for webinars:** 720 (recommended, carried from 2026-11-15) or 1080.
3. **Lifecycle of originals:** Standard-IA at 30 days (recommended); Glacier Instant Retrieval at 90 days
   only once retrieval fees are verified.
4. **Adoption:** on demand per asset (recommended), or backfill everything once.
5. **Protected playback before or after courses:** recommended as T5, before any paid webinar relies on it
   in production. Related: `WEBINAR_SALES.md` P7 security review.
6. **Uploads above 5 GiB:** both S3 single-request limits sit there (`docs/EXTERNAL_SERVICES.md`). Needed
   for long course video; not needed for T1-T3.
