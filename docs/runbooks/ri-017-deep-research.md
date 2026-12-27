# RI-017: from public surveillance to autonomous external research

**RI-017A/B deployed for internal investigation, not a deployed browser.** Measure coverage of the
scientific question, not the number of URLs opened. A useful result explains
what was checked, what would disprove it, and what remains unknown.

## Operational checks

- RI-017A: orchestrator GET /v1/research/surveillance/funnel?days=7&offset=0&limit=50
  returns public systematic-research versions grouped by current disposition
  and per-source fetch counts. Compare versions by ingestion time with new
  counts by fetch time; investigate differences at window boundaries. Duplicate
  and rejected feed entries are counts, not individually attributable records.
  The Mission Control surveillance inspector uses the publication replay's
  daily_trace. A nomination is not a selection. Unselected nominations are
  not retrospectively classified as duplicate/low-ranked without a decision.
- RI-017B: on a fresh two-hour, single-cycle, explicit-founder mandate set
  external_seed.kind to public_topic, or nomination with publication_id and
  approval_digest matching the current founder event. The objective must
  match the nominated question. No founder-idea substitution. Keep the
  adaptive default. The cycle and task input contracts checkpoint the seed,
  inventory, corpus, queries, window bindings and previous findings. Follow
  intelligence_task_id, discovery_investigation_advanced and the final
  investigation_handoff. Three intelligence steps, two follow-up searches;
  ordinary failure retries remain bounded separately. A committed task
  result is distinct from a provider response lost before publication.
  Task retries are not an exactly-once provider guarantee.
- Verify both swarm-api and invariance-swarm-alpha-discovery-director-runtime
  image IDs. Restarting the API does not refresh the separate Compose worker.
  Confirm alpha_discovery_reconciliation_complete and the running Mission
  Control UID's access to the static bundle, not just container health.
- 2026-12-26 deployment check: 846 versions, 846 new feed entries, ten
  sources, 835 awaiting founder review and 11 expired. No nomination created.
  Public-topic pilot registered awaiting approval. Still to prove: live
  interruption recovery, independent model output quality, cross-mandate
  syndicated copy detection and the acquisition steps below.

## Current boundary

SurveillanceScheduler and HttpSyndicationConnector poll registered feeds.
In backend/app/services/surveillance.py, poll_source records publications,
assess_entry screens metadata and _route proposes an evaluation based on
title and domain. dispose_candidate retains the approval boundary. The
Alpha director's _recent_external_surveillance is a bounded metadata view,
not full-text reading. Neither a feed hit nor a generated summary is proof.
Do not interpret a high feed count as a healthy proposal pipeline.

Adaptive Alpha discovery uses internal Research Intelligence (RI) search.
It does not browse the internet. Add the following producer upstream of it;
do not give the Alpha model shell access, browser credentials or arbitrary
network tools. VM2 owns the authoritative ledger, API and Mission Control.
VM1 owns bounded reasoning and isolated collection. No venue access.

## Delivery sequence

1. **Trace the funnel before expanding it.** Join source, publication version,
   assessment, disposition, nomination and daily selection by explicit ID.
   Give every omission a reason (duplicate, retracted, unavailable, permission,
   awaiting review, expired, no relevant passage). Show age and accountable
   queue in Mission Control. Reconcile a full week to source counts, including
   zero eligible days. Never turn an empty queue into static rotation.
2. **Start one durable investigation per distinct question.** Extend the
   surveillance route with a research objective, data inventory snapshot,
   time cutoff, permissions, source policy, budget and parent receipt. A feed
   or authorized public topic may seed it. Deduplicate syndicated versions by
   canonical identifier and content hash. Checkpoint the frontier, evidence,
   attempts and spend after each action. Test restart after a completed read:
   no duplicate inference or request, including concurrent scheduler ticks.
3. **Separate planning from acquisition.** The reasoning worker selects a
   typed action: reformulate, search, read section, follow citation, compare
   versions, seek replication, challenge, propose or abstain. A controller
   validates the action and reserves budget before dispatch. Start with
   registered sources, then authorized scholarly search, issuer/exchange
   publications and public web search. Use public queries only; never send
   internal passages, unpublished strategies or portfolio details to search.
   Reject requests outside source policy. A campaign with no provider
   authorization may replay saved public fixtures only.
4. **Read the original.** Fetch through a restricted, credential-free egress
   service. Check protocol, hostname and public destination on every redirect
   and connection; block private, metadata and local destinations. Respect
   access, licensing, robots, rate limits and withdrawal. Limit bytes, time,
   MIME types, decompression and parser resources. No script execution. Treat
   page instructions as untrusted data. Test redirects, hostile documents,
   access denial and rate limiting. Search snippets are navigation only.
5. **Publish admissible versions.** Reuse scientific ingestion, quarantine
   and canonical RI access controls. Bind URL, author, publication and
   first-available time, retrieval time, version, hash, permissions and exact
   paragraph/table coordinates. Read surrounding definitions, sample, method,
   results, limitations and supplementary material as applicable. Track unread
   sections and unresolved dependencies. Separate inaccessible text from
   contrary evidence. Test OCR failure, correction, retraction, same-paper
   mirrors and revoked access before dispatch. Never edit earlier snapshots.
6. **Reason until supported or explicitly bounded.** Track each claim and
   rival with supporting, conflicting and missing passages, independence of
   sources, applicable market/sample, uncertainty and a discriminating
   observation. Let the agent select the largest unresolved gap after each
   observation. Require a counter-search and primary evidence for material
   claims; contradictory findings cannot simply be outvoted. Stop on
   sufficiency, repeated non-progress, authority expiry or budget exhaustion.
   Distinguish incomplete investigation from scientific rejection.
7. **Hand off once.** After indexing, bind a fresh corpus snapshot and
   pass approved references into Alpha's external program. No mid-cycle
   corpus replacement. Require a causal timestamp, available predictor,
   horizon, target, null, proxy caveats and feasible falsifier. Reject
   unavailable fields before paid drafting. Keep hypothesis generation,
   independent scientific review, admission and execution authority separate.
   Expose the evidence trail and abstention reason, not private reasoning.

## Commissioning gate

Start offline with a primary paper, its syndicated copy, a conflicting
replication, a retraction and an inaccessible supplement. Verify distinct
source counts and no unsupported claims. Then request a separate read-only
pilot: one topic, 30 minutes, six searches, twelve documents, two citation
hops, 30 MiB total, eight model calls and an explicit token ceiling. These
are proposed bounds, not authority. Require complete receipts on interruption.

Freeze unseen topics and as-of dates before comparing feed-only, fixed and
adaptive reading on identical accessible snapshots and matched budgets.
Pool and mask outputs. Have independent reviewers judge citation entailment,
missed counterevidence, leakage, novelty versus prior work, testability and
appropriate abstention. Report disagreements, interventions, latency and cost
per independently accepted hypothesis. Require no access violations or
unsupported critical claims and replicated improvement before broad rollout.
Backtest returns are not a retrieval metric.
