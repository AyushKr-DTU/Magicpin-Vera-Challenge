# Design decisions

## 2026-08-21 — Implement the HTTP harness, not only static artifacts

The testing brief supersedes the earlier static-only shape: evaluation pushes context updates, calls `/v1/tick`, and replays conversations. `bot.py` implements the five required endpoints and also exposes the requested top-level `compose` function.

## 2026-08-21 — Use a deterministic composer as the core

The bot must be reproducible and finish under 30 seconds. A context-only rule composer has near-zero latency, works with no API key, and cannot leak payload data to an external service. It is structured so an LLM copy-polishing layer can later be added behind the same `compose` interface.

## 2026-08-21 — Select facts before writing copy

Each trigger family resolves its relevant payload fields first; research and compliance triggers also resolve the referenced category digest item by ID. This avoids generic copy and prevents invented citations, offers, numbers, or competitors.

## 2026-08-21 — Prefer merchant-owned active offers

Copy uses a merchant’s active offer where available. It does not promote a category-catalog offer that the merchant has not activated, preserving factual accuracy and the brief’s service-plus-price preference.

## 2026-08-21 — Gate customer sends on consent

The tick endpoint skips customer triggers unless the supplied consent/preference permits the relevant type of contact. This is intentionally conservative for safety; it is better to skip an uncertain outbound than to message a customer without a supported consent basis.

## 2026-08-21 — One CTA and safe reply routing

Every outbound uses one next step. The reply handler ends on an opt-out/hostility, waits once for a likely WhatsApp Business auto-reply, ends after a repeat (even when a harness uses a new conversation ID), and changes directly to action mode after explicit acceptance.

## 2026-08-21 — Add teardown even though it is optional

The brief says test contexts must not persist after the test. `/v1/teardown` clears all in-memory context, conversation, and deduplication data.

## 2026-08-21 — Use a recursive JSON type instead of `Any`

Context injection permits new fields, so a rigid model for every context would reject valid future payloads. `JsonValue` explicitly permits only JSON primitives, lists, and string-keyed objects; endpoint payloads and composer inputs now use this alias instead of `Any`.

## 2026-08-21 — Default local test port to 8765

The local machine rejected a bind to port 8080 with Windows error 13. The bot has no port-specific code, so the documented Uvicorn command and the simulator's `BOT_URL` now both use the local-only port `127.0.0.1:8765`.

## 2026-08-23 — Add explicit appointment_tomorrow trigger branch

The `appointment_tomorrow` trigger kind was previously handled by the generic else-fallback in both `compose_merchant()` and `compose_customer()`. The generic branch produced copy such as "a new appointment tomorrow trigger needs attention", which scores low on specificity. An explicit branch was added to each composer:

- **compose_merchant**: tells the merchant they have a booking tomorrow, quotes the no-show reduction stat (up to 40%), and offers to draft a confirmation message. Uses `customer_aggregate.total_unique_ytd` for a concrete customer-count figure if available.
- **compose_customer**: sends a direct appointment reminder with the service name, slot, and active offer if present, with a binary YES/reschedule CTA.

The `dormant_with_vera` and `milestone_reached` kinds were deliberately left on the generic fallback after testing showed their existing scores (40/50 and 43/50) were not improved by more specific branches.

## 2026-08-23 — Deploy on Render; use $PORT for the start command

The challenge requires a public HTTPS URL for the live judging system. The service is deployed on Render's free-tier web-service using a `render.yaml` blueprint. The start command reads Render's injected `$PORT` environment variable (`uvicorn bot:app --host 0.0.0.0 --port $PORT`) so the bot binds to whichever port Render assigns. No bot logic changes are required for deployment; the bot is stateless beyond in-memory session data and has no external dependencies at runtime.
