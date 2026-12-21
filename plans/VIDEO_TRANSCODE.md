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

### 3.7 Ownership and authorization (FOUNDATIONAL: author, 2026-12-20)

**An unguessable id is not authorization.** It is today's only protection, and for protected content such
as a paid course it is none: an id is in every URL, and a URL is one forward away from everyone.

Where things stand: no record names an owner (only import-from-a-link passes a tenant), no key carries a
tenant, and every object is on a public path. A review of how the media service identifies its callers was
reported to the author on 2026-12-20; its detail is deliberately not written here, and its correction is a
separate, earlier item than this project (`plans/TODO.md`).

Requirements. Each is enforced on the server; none depends on what a dashboard chooses to show.

| # | Requirement |
|---|---|
| O1 | **Authenticated upload ownership.** An asset is created only through the signed-in proxy, which states the tenant; the service accepts calls only from callers it can identify. `tenant_id` is written at creation and never changes. |
| O2 | **Tenant isolation.** Every read, derivative request, reference and delete names a tenant and is refused unless it is the asset's. Same-file reuse (§3.1) never crosses tenants. Listing is by tenant only. |
| O3 | **Derivative authorization.** A derivative inherits its asset's owner and visibility. Asking for an export of an asset you do not own is refused before any job exists. Where output is written is decided by the service, never supplied by the caller. |
| O4 | **Public playback** for landing pages, products and social: the CDN path, as today. |
| O5 | **Protected playback.** Stored under a path the CDN serves ONLY with a signed, short-lived grant. The CONSUMER decides who may watch (registrant, buyer, enrolled student) on its own server and asks the primitive for a grant for one asset; the primitive checks the asset belongs to the asking tenant and is `protected`, and never learns the rule. A protected asset's original and derivatives are never copied to a public path, and its manifest and segments are covered by the same grant. |
| O6 | **Visibility can be raised, not casually lowered.** Public to protected moves the objects and invalidates the CDN. Protected to public is an explicit owner action. |
| O7 | **Reference-aware deletion** (§3.8) is an owner-only action, and a delete names the tenant. |
| O8 | **Existing assets** (no owner on record) are adopted, not guessed: ownership is established from the documents that reference them, tenant by tenant, and an asset referenced by nobody stays public-as-today and unowned until §3.8's rules retire it. No existing URL stops working. |

Protected playback is a prerequisite for video courses and for any paid recording in production; it is
not optional hardening. Until T5 ships, a consumer must not describe a recording as private.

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

## 8. Decisions for the author

Each is yours to make. Recommendation first, then what the alternative costs.

### D1. One shared media stack, or a DEV instance first

- **A (recommended, and your stated preference): stand up an independent DEV instance of the media
  service first** (§9), from the same code and template, and build the video primitive there. Every later
  phase is then proven on DEV before production sees it, which is how the rest of Junior Bay works.
  Cost: a short project of its own before T1; negligible AWS cost (§9.5).
- **B: keep extending the single stack.** Nothing to set up, but every video change is a production
  deploy of the service that handles every image upload, and a mistake there is the outage of 2026-09-06.

### D2. Top rendition for webinars and courses

- **A (recommended): 720 on the short side.** Slides and a face are legible; delivery, the cost that
  scales, stays near 1 GB per viewer-hour at the ceiling.
- **B: 1080.** Sharper screen-shares with small text. Adds $0.015 per source minute to process and
  roughly doubles delivery for viewers on good connections.
- Either way landing and product video keep 1080, and the cap is a profile setting, not a rebuild.

### D3. What happens to originals over time

- **A (recommended): Standard-IA after 30 days.** $0.0125 against $0.023 per GB-month, still instantly
  readable for a re-process or an export. 30-day minimum charge.
- **B: also Glacier Instant Retrieval after 90 days.** $0.004 per GB-month, worthwhile for a large course
  library. Retrieval fees are not yet verified and there is a 90-day minimum; decide when there is a library.
- **C: leave everything in Standard.** Simplest; about twice the storage cost of A for originals.

### D4. Existing videos

- **A (recommended): adopt on demand, per asset.** An existing video gets a record and derivatives when a
  tenant next uses it (or asks). No bulk job, no surprise bill, nothing breaks meanwhile.
- **B: backfill everything once.** One clean state and no long tail of old-style files; costs a one-off
  processing run over every stored minute, including videos nobody will play again.

### D5. When protected playback is built

- **A (recommended): as T5, before any paid recording or course relies on it in production**, and tied to
  the Webinar Sales P7 security review. The public phases (T1-T4) are useful without it.
- **B: before anything else.** Right if courses are the first consumer to ship; it delays streaming for
  webinars and landing pages by one phase.
- Not an option: treating the unguessable id as protection for paid content (§3.7).

### D6. Uploads above 5 GiB

- **A (recommended): defer.** 5 GiB is about three hours at a sane bitrate; T1-T3 do not need more.
- **B: build multipart upload and multipart copy now.** Needed only for long course masters; it touches
  the upload path every feature uses, so it deserves its own phase and tests.

## 9. An independent DEV instance of the media service (investigated read-only, 2026-12-20)

**Answer: yes. A second instance can be created beside the existing stack without touching it.** Nothing
was created. What follows is what it takes.

### 9.1 What the existing stack owns, and what it only borrows

| Thing | Owner | Consequence for a second instance |
|---|---|---|
| Upload (source) bucket | the stack; named `<base>-<account>-<stack name>` | unique automatically |
| Queues, rule, roles, HTTP API, 11 functions | the stack; generated names | unique automatically |
| Metadata table `image_processing_metadata` | the stack; **fixed name via a parameter** | give the DEV instance its own name |
| `ImageProcessorFunction`, `image-processing-video-import` | the stack; **fixed function names** | must take an environment suffix (a template change; the production names stay as they are) |
| Delivery bucket `images.juniorbay.net` | **outside the stack**, pre-existing | DEV needs its own bucket |
| The media CDN (`images.juniorbay.com` / `.net`), its certificate and origin access | **outside the stack** | DEV needs its own distribution and hostname |
| Allowed-origin lists (functions and bucket CORS) | literal lists in the template | already include the DEV dashboard; become a parameter |

The stack has no environment parameter at all. Production's stack is left exactly as deployed; the
template gains an `Environment` parameter whose production values equal today's literals, so a production
redeploy is a no-op by construction (to be proven by an empty changeset, §9.7).

### 9.2 Who points at the service

| Consumer | How | Change for DEV |
|---|---|---|
| `stripe-link` app, dev and prod | `IMAGE_UPLOAD_API_BASE` and `VIDEO_IMPORT_FUNCTION`, **the same literal for both environments** (`template-env.yaml`), plus the IAM grant to invoke the import function | resolve both per environment |
| `stripe-link` dashboard | passes `targetBucket: "images.juniorbay.net"` as a literal default (`api/uploads.js`); the asset host already comes from per-environment config (`public_asset_base_url`) | stop sending the bucket (the service should decide, §3.7 O3) or take it from config; set the DEV asset host |
| `stripe-link` domain | `recording_check.PLATFORM_HOSTS`, `uploadedImageId` hosts, a few platform logo URLs on the production CDN | add the DEV media host where a host list means "ours" |
| `ai-image-generator`, dev and prod stacks | `ImageProcessingApiBase`, same literal for both | point its DEV stack at the DEV instance |
| `stripe-cart`, `automize-pro` | reference the production endpoint | none; they stay on production |

### 9.3 Existing DEV assets

Everything DEV has uploaded so far lives in the production instance: its files in the production delivery
bucket, its records in the production table. After the split:

- **Every stored URL keeps working.** The files and the production CDN are not touched.
- **Operations on an old asset from DEV would miss:** status, re-crop, delete and the URL-to-id recovery
  ask the DEV instance, which has no record of it. The image cropper would then say the original is not
  available for a pre-split image.
- Options: **(a, recommended)** the DEV proxy falls back to the production instance **read-only** (status
  only) for an id the DEV instance does not know, so old images still resolve but are re-uploaded to be
  re-cropped; **(b)** copy the records and objects that DEV documents reference into the DEV instance once
  (a scripted, verifiable migration, about 9 GB including video); **(c)** accept the miss on DEV, where the
  content is test data. The acceptance fixtures (Masterclass, Disposable Webinar, the author's draft) use
  old assets, so (c) alone would change what those fixtures can do.

### 9.4 Migration requirements

None for production. For DEV: the choice in §9.3; a DEV media hostname and certificate; the per-environment
values in §9.2; a one-time upload smoke test (image, crop, video, import from a link, delete) on DEV.

### 9.5 Incremental monthly cost

Effectively usage only. Lambda, SQS, DynamoDB on demand and the HTTP API cost nothing idle. A CloudFront
distribution has no fixed fee, the certificate is free, a DNS record in the existing zone is free. Storage
at $0.023 per GB-month: a few gigabytes of DEV test media is cents; option (b) of §9.3 adds about $0.20.
Expect **under $1 a month** at DEV volumes. (CDN logs, tracing and log retention add cents.)

### 9.6 CloudFormation capacity

A DEV instance is a second stack of the same shape: **41 resources, about 42 KB** (limits 500 and
1,000,000), plus about 4 if its delivery bucket, bucket policy, origin access control and distribution are
declared in the template (recommended for DEV, so the instance is reproducible; production's stay outside
until a reason moves them). `stripe-link`: +0 resources; two values become per-environment.

### 9.7 Deployment and rollback

1. Template: add the environment parameter and suffix the two fixed function names and the table name by
   it, production values unchanged. **Prove it: a production changeset created and NOT executed must be
   empty** (`feedback_audit_prod_changesets`). Build only with the stack's own script (never plain
   `sam build`: `feedback_never_sam_build_image_processing`).
2. Create the DEV stack under a new name with its own samconfig section. Production is not deployed.
3. DEV hostname, certificate, distribution; smoke test against the DEV instance directly.
4. Point `stripe-link` DEV and the DEV image generator at it; redeploy those DEV stacks; run the upload
   smoke test through the dashboard.
5. **Rollback** at any step is to point the DEV values back at the shared endpoint and redeploy DEV (the
   state of today), then delete the DEV stack. Its buckets hold only test uploads made since the switch.
   Production is never part of the rollback because it is never part of the change.

Each step needs its own authorization. None has been taken.
