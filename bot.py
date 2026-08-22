"""Submission-ready deterministic Vera bot.

Run locally with: uvicorn bot:app --host 0.0.0.0 --port 8080
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import TypeAlias, TypedDict
from typing_extensions import TypeAliasType

try:  # Keeps offline artifact generation usable before runtime dependencies are installed.
    from fastapi import FastAPI
    from pydantic import BaseModel
except ModuleNotFoundError:  # pragma: no cover - deployment must install requirements.txt
    class FastAPI:  # type: ignore[no-redef]
        def __init__(self, *_: object, **__: object) -> None:
            pass

        def get(self, *_: object, **__: object):
            return lambda fn: fn

        post = get

    class BaseModel:  # type: ignore[no-redef]
        pass

app = FastAPI(title="Vera Contextual Engagement Bot")
START = time.time()
COMPOSER_VERSION = "deterministic-contextual-v1"
JsonScalar: TypeAlias = str | int | float | bool | None
# A named recursive alias is supported by Pydantic while retaining the exact
# set of JSON values accepted in context payloads.
JsonValue = TypeAliasType("JsonValue", JsonScalar | list["JsonValue"] | dict[str, "JsonValue"])
JsonObject: TypeAlias = dict[str, JsonValue]


class StoredContext(TypedDict):
    version: int
    payload: JsonObject


contexts: dict[tuple[str, str], StoredContext] = {}
conversations: dict[str, list[dict[str, str]]] = {}
sent_suppressions: set[str] = set()
auto_reply_counts: dict[str, int] = {}


def value(obj: JsonObject | None, *keys: str, default: JsonValue = None) -> JsonValue:
    """Safely read a nested field; context injections may omit optional fields."""
    current: JsonValue = obj or {}
    for key in keys:
        if not isinstance(current, dict):
            return default
        current = current.get(key)
    return default if current is None else current


def pct(raw: JsonValue) -> str:
    try:
        number = float(raw) * 100
        return f"{number:+.0f}%"
    except (TypeError, ValueError):
        return ""


def active_offer(merchant: JsonObject) -> str | None:
    return next((o.get("title") for o in merchant.get("offers", []) if o.get("status") == "active" and o.get("title")), None)


def digest_item(category: JsonObject, item_id: str | None) -> JsonObject | None:
    items = category.get("digest", [])
    if item_id:
        return next((item for item in items if item.get("id") == item_id), None)
    return items[0] if items else None


def salutation(merchant: JsonObject, category: JsonObject) -> str:
    identity = merchant.get("identity", {})
    first = identity.get("owner_first_name")
    name = identity.get("name", "there")
    if category.get("slug") == "dentists" and first:
        return f"Dr. {first}"
    return first or name


def has_hindi(context: JsonObject) -> bool:
    languages = value(context, "identity", "languages", default=[]) or []
    return "hi" in languages or value(context, "identity", "language_pref", default="") in {"hi", "hi-en mix"}


def customer_allowed(customer: JsonObject | None, kind: str) -> bool:
    if not customer:
        return False
    consent = value(customer, "consent", "scope", default=[]) or []
    # Appointment and recall reminders are only sent when explicitly consented.
    if kind in {"recall_due", "appointment_tomorrow"}:
        return bool(set(consent) & {"recall_reminders", "appointment_reminders"})
    return bool(consent) or value(customer, "preferences", "reminder_opt_in", default=False)


def clean_body(body: str, category: JsonObject) -> str:
    """Remove prohibited claims even when new context supplies awkward wording."""
    for taboo in value(category, "voice", "vocab_taboo", default=[]) or []:
        body = re.sub(re.escape(taboo), "", body, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", body).strip()


def compose_customer(category: JsonObject, merchant: JsonObject, trigger: JsonObject, customer: JsonObject) -> JsonObject:
    payload, kind = trigger.get("payload", {}), trigger.get("kind", "")
    name = value(customer, "identity", "name", default="there")
    business = value(merchant, "identity", "name", default="our clinic")
    offer = active_offer(merchant)
    hindi = has_hindi(customer)
    slots = payload.get("available_slots") or payload.get("next_session_options") or []
    slot_text = " or ".join(str(s.get("label")) for s in slots[:2] if s.get("label"))
    if kind == "recall_due":
        due = payload.get("due_date", "")
        service = str(payload.get("service_due", "recall")).replace("_", " ")
        intro = f"Hi {name}, {business} here. Your {service} is due"
        if due:
            intro += f" on {due}"
        if hindi:
            intro += ". Aapke liye"
        if slot_text:
            body = f"{intro}. Available slot: {slot_text}. Reply 1 or 2 to book"
        else:
            body = f"{intro}. Reply YES and we’ll help schedule a suitable time"
        if offer:
            body += f". Current clinic offer: {offer}"
    elif kind in {"chronic_refill_due", "supply_alert"}:
        molecules = ", ".join(payload.get("molecule_list", [])[:3]) or payload.get("molecule", "your regular medicines")
        runout = payload.get("stock_runs_out_iso", "")
        body = f"Hi {name}, {business} here. Your refill for {molecules} is due"
        if runout:
            body += f" before {runout[:10]}"
        body += ". Please reply YES to check availability; we’ll confirm before preparing anything."
    elif kind == "trial_followup":
        body = f"Hi {name}, {business} here. Thanks for joining the trial on {payload.get('trial_date', 'your recent visit')}."
        body += f" Next session: {slot_text}. Reply YES to reserve it." if slot_text else " Reply YES if you’d like to continue."
    elif kind in {"customer_lapsed_soft", "customer_lapsed_hard", "wedding_package_followup"}:
        focus = payload.get("previous_focus") or payload.get("next_step_window_open") or "your next visit"
        body = f"Hi {name}, {business} here. We’re checking in about {focus}."
        body += f" {offer}." if offer else ""
        body += " Reply YES if you’d like a suitable slot or details."
    elif kind == "appointment_tomorrow":
        service = str(payload.get("service") or payload.get("service_name") or "your appointment").replace("_", " ")
        body = f"Hi {name}, {business} here. Reminder: {service} is tomorrow."
        if slot_text:
            body += f" Confirmed slot: {slot_text}."
        if offer:
            body += f" {offer} available."
        body += " Reply YES to confirm or let us know if you need to reschedule."
    else:
        body = f"Hi {name}, {business} here. We have an update related to your visit. Reply YES if you’d like the details."
    return message(clean_body(body, category), "binary_yes_stop", "merchant_on_behalf", trigger, "Customer message uses consented relationship data, trigger facts, and one booking/confirmation CTA.")


def compose_merchant(category: JsonObject, merchant: JsonObject, trigger: JsonObject) -> JsonObject:
    payload, kind = trigger.get("payload", {}), trigger.get("kind", "")
    who, local = salutation(merchant, category), value(merchant, "identity", "locality", default="your area")
    perf, peer = merchant.get("performance", {}), category.get("peer_stats", {})
    offer = active_offer(merchant)
    item = digest_item(category, payload.get("top_item_id") or payload.get("digest_item_id"))
    if kind in {"research_digest", "regulation_change", "cde_opportunity"} and item:
        source = item.get("source", "the category digest")
        body = f"{who}, {item.get('title', 'a new category update')} — {source}."
        if item.get("trial_n"):
            body += f" It covers {item['trial_n']:,} participants."
        if item.get("actionable"):
            body += f" Practical next step: {item['actionable']}."
        body += " Want the 2-minute summary?"
    elif kind in {"perf_dip", "seasonal_perf_dip"}:
        metric = payload.get("metric", "calls")
        body = f"{who}, your {metric} are {pct(payload.get('delta_pct'))} over {payload.get('window', 'the latest period')}"
        if payload.get("vs_baseline") is not None:
            body += f" (baseline {payload['vs_baseline']})"
        body += f". {local} visibility is worth checking now"
        if offer:
            body += f"; your active hook is {offer}"
        body += ". Want me to draft the one profile change most likely to help?"
    elif kind == "perf_spike":
        body = f"{who}, {payload.get('metric', 'calls')} rose {pct(payload.get('delta_pct'))} in {payload.get('window', '7d')}"
        if payload.get("likely_driver"):
            body += f", likely after {payload['likely_driver']}"
        body += ". Want a follow-up post drafted while this demand is warm?"
    elif kind in {"renewal_due", "winback_eligible"}:
        days = payload.get("days_remaining", payload.get("days_since_expiry"))
        status = "renewal is due in" if kind == "renewal_due" else "subscription expired"
        body = f"{who}, your {status} {days} days" if kind == "renewal_due" else f"{who}, your subscription expired {days} days ago"
        if payload.get("lapsed_customers_added_since_expiry"):
            body += f"; {payload['lapsed_customers_added_since_expiry']} customers lapsed since then"
        body += ". Reply YES and I’ll lay out the exact renewal/restart steps."
    elif kind in {"active_planning_intent", "curious_ask_due"}:
        topic = payload.get("intent_topic")
        if topic:
            body = f"{who}, picking up your {topic.replace('_', ' ')} idea. I can draft a ready-to-review offer, Google post and WhatsApp copy from your existing context. Reply YES and I’ll send the first draft."
        else:
            body = f"{who}, quick market check for {local}: which service are customers asking for most this week? Reply with one service and I’ll turn it into a profile-ready offer."
    elif kind == "competitor_opened":
        body = f"{who}, {payload.get('competitor_name', 'a new competitor')} opened {payload.get('distance_km', '?')} km away with {payload.get('their_offer', 'a new offer')}"
        body += f". Your listing currently has {perf.get('views', 0):,} views in 30 days. Want a differentiated post using your real services?"
    elif kind in {"gbp_unverified", "stale_posts"}:
        uplift = pct(payload.get("estimated_uplift_pct"))
        body = f"{who}, your Google Business Profile is still unverified. The available path is {payload.get('verification_path', 'Google verification')}"
        if uplift:
            body += f"; the supplied estimate is {uplift} visibility uplift"
        body += ". Reply YES and I’ll give you the shortest checklist."
    elif kind == "review_theme_emerged":
        body = f"{who}, {payload.get('occurrences_30d', '?')} recent reviews mention {payload.get('theme', 'the same issue')}"
        if payload.get("common_quote"):
            body += f": “{payload['common_quote']}”"
        body += ". Want a customer-safe response and one operational fix drafted?"
    elif kind in {"festival_upcoming", "ipl_match_today", "category_seasonal"}:
        fact = payload.get("festival") or payload.get("match") or payload.get("season")
        body = f"{who}, {fact} is the live demand cue for {local}."
        if offer:
            body += f" You already have {offer}."
        body += " Want a concise, category-fit Google post for today?"
    elif kind == "supply_alert":
        batches = ", ".join(payload.get("affected_batches", []))
        body = f"{who}, supply alert: {payload.get('molecule')} batches {batches} from {payload.get('manufacturer')} need checking. Reply YES and I’ll prepare a customer-safe verification note; don’t dispense affected stock until verified."
    elif kind == "appointment_tomorrow":
        service = str(payload.get("service") or payload.get("service_name") or "an appointment").replace("_", " ")
        customer_agg = merchant.get("customer_aggregate", {})
        total = customer_agg.get("total_unique_ytd") or customer_agg.get("total_active_members", 0)
        body = f"{who}, you have {service} booked for tomorrow."
        if offer:
            body += f" Your active offer {offer} can be mentioned in the confirmation."
        if total:
            body += f" Sending a quick confirmation to your {int(total):,} customers reduces no-shows by up to 40%."
        else:
            body += " A quick confirmation message reduces no-shows by up to 40%."
        body += " Want me to draft it?"
    else:
        ctr = perf.get("ctr")
        body = f"{who}, a new {kind.replace('_', ' ')} trigger needs attention for {local}."
        if ctr is not None and peer.get("avg_ctr") is not None:
            body += f" Your CTR is {float(ctr)*100:.1f}% vs {float(peer['avg_ctr'])*100:.1f}% peer average."
        body += " Want the most practical next step drafted?"
    return message(clean_body(body, category), "open_ended", "vera", trigger, f"{kind} is anchored to the trigger payload and merchant/category context; the CTA asks for one low-effort next step.")


def message(body: str, cta: str, send_as: str, trigger: JsonObject, rationale: str) -> JsonObject:
    return {"body": body, "cta": cta, "send_as": send_as, "suppression_key": trigger.get("suppression_key") or f"trigger:{trigger.get('id', 'unknown')}", "rationale": rationale}


def compose(category: JsonObject, merchant: JsonObject, trigger: JsonObject, customer: JsonObject | None = None) -> JsonObject:
    """Public challenge API: deterministic four-context composition."""
    if trigger.get("scope") == "customer" and customer and customer_allowed(customer, trigger.get("kind", "")):
        return compose_customer(category, merchant, trigger, customer)
    return compose_merchant(category, merchant, trigger)


class CtxBody(BaseModel):
    scope: str
    context_id: str
    version: int
    payload: JsonObject
    delivered_at: str | None = None


@app.get("/v1/healthz")
def healthz() -> JsonObject:
    counts = {scope: sum(1 for key in contexts if key[0] == scope) for scope in ("category", "merchant", "customer", "trigger")}
    return {"status": "ok", "uptime_seconds": int(time.time() - START), "contexts_loaded": counts}


@app.get("/v1/metadata")
def metadata() -> JsonObject:
    return {"team_name": "Replace with your team name", "team_members": ["Replace with your name"], "model": "deterministic rule composer (no external data transmission)", "approach": COMPOSER_VERSION, "contact_email": "replace-before-submission@example.com", "version": "1.0.0", "submitted_at": datetime.now(timezone.utc).isoformat()}


@app.post("/v1/context")
def push_context(body: CtxBody) -> JsonObject:
    key, current = (body.scope, body.context_id), contexts.get((body.scope, body.context_id))
    if current and current["version"] >= body.version:
        return {"accepted": False, "reason": "stale_version", "current_version": current["version"]}
    contexts[key] = {"version": body.version, "payload": body.payload}
    return {"accepted": True, "ack_id": f"ack_{body.context_id}_v{body.version}", "stored_at": datetime.now(timezone.utc).isoformat()}


class TickBody(BaseModel):
    now: str
    available_triggers: list[str] = []


@app.post("/v1/tick")
def tick(body: TickBody) -> JsonObject:
    actions = []
    for trigger_id in body.available_triggers[:20]:
        trigger = value(contexts.get(("trigger", trigger_id)), "payload")
        if not trigger or trigger.get("suppression_key") in sent_suppressions:
            continue
        merchant = value(contexts.get(("merchant", trigger.get("merchant_id", ""))), "payload")
        if not merchant:
            continue
        category = value(contexts.get(("category", merchant.get("category_slug", ""))), "payload")
        customer = value(contexts.get(("customer", trigger.get("customer_id", ""))), "payload") if trigger.get("customer_id") else None
        if not category or (trigger.get("scope") == "customer" and not customer_allowed(customer, trigger.get("kind", ""))):
            continue
        output = compose(category, merchant, trigger, customer)
        sent_suppressions.add(output["suppression_key"])
        actions.append({"conversation_id": f"conv_{merchant['merchant_id']}_{trigger_id}", "merchant_id": merchant["merchant_id"], "customer_id": trigger.get("customer_id"), "send_as": output["send_as"], "trigger_id": trigger_id, "template_name": "vera_contextual_v1", "template_params": [value(merchant, "identity", "name", default="Merchant"), trigger.get("kind", "update"), output["body"]], **output})
    return {"actions": actions}


class ReplyBody(BaseModel):
    conversation_id: str
    merchant_id: str | None = None
    customer_id: str | None = None
    from_role: str
    message: str
    received_at: str
    turn_number: int


def respond(state: list[dict[str, str]], merchant_message: str) -> JsonObject:
    text = merchant_message.lower().strip()
    auto = ("thank you for contacting" in text or "automated assistant" in text or "team will respond" in text)
    auto_count = sum(1 for turn in state if turn.get("auto_reply") == "1") + int(auto)
    if any(word in text for word in ("stop", "not interested", "unsubscribe", "useless spam", "don't message", "dont message")):
        return {"action": "end", "rationale": "Merchant opted out or rejected outreach; ending immediately."}
    if auto and auto_count >= 2:
        return {"action": "end", "rationale": "Repeated WhatsApp Business auto-reply detected; avoid wasting turns."}
    if auto:
        return {"action": "wait", "wait_seconds": 1800, "rationale": "Likely WhatsApp Business auto-reply; wait for an owner/manager response."}
    if any(word in text for word in ("yes", "ok", "let's do", "lets do", "proceed", "send me", "join")):
        return {"action": "send", "body": "Done — I’m moving this into action now. I’ll prepare the requested draft/checklist from the current business context; reply with any must-have detail and I’ll incorporate it.", "cta": "open_ended", "rationale": "Explicit commitment detected, so the bot switches from qualification to action."}
    if any(word in text for word in ("gst", "abuse", "idiot", "fraud")):
        return {"action": "end", "rationale": "Off-topic or hostile message; Vera stays on merchant engagement and exits politely."}
    return {"action": "send", "body": "Thanks — I can help with your Google profile, offers, customer follow-ups, or the update I sent. Which one should we handle first?", "cta": "open_ended", "rationale": "Keeps the conversation on Vera’s supported merchant-engagement scope."}


@app.post("/v1/reply")
def reply(body: ReplyBody) -> JsonObject:
    history = conversations.setdefault(body.conversation_id, [])
    is_auto = "thank you for contacting" in body.message.lower() or "team will respond" in body.message.lower() or "automated assistant" in body.message.lower()
    history.append({"from": body.from_role, "message": body.message, "auto_reply": "1" if is_auto else "0"})
    if is_auto:
        key = body.merchant_id or body.customer_id or body.conversation_id
        auto_reply_counts[key] = auto_reply_counts.get(key, 0) + 1
        if auto_reply_counts[key] >= 2:
            return {"action": "end", "rationale": "Repeated WhatsApp Business auto-reply detected for this contact; avoid wasting turns."}
        return {"action": "wait", "wait_seconds": 1800, "rationale": "Likely WhatsApp Business auto-reply; wait for an owner/manager response."}
    return respond(history[:-1], body.message)


@app.post("/v1/teardown")
def teardown() -> JsonObject:
    contexts.clear(); conversations.clear(); sent_suppressions.clear(); auto_reply_counts.clear()
    return {"status": "cleared"}
