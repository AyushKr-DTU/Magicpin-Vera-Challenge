# Vera contextual engagement bot

`bot.py` provides Magicpin’s five required HTTP endpoints plus the challenge-level `compose(...)` function. It is deterministic, fast, and uses only supplied context—no merchant or customer data leaves the test environment.

The composer dispatches by trigger family, resolves referenced digest items, honours category taboo vocabulary, uses live merchant performance/offers, and writes consent-aware customer reminders. It deliberately makes one low-friction CTA. The reply handler detects repeated WhatsApp auto-replies, immediately acts on explicit commitment, and exits on opt-out or hostility.

Run locally:

```bash
python -m pip install -r requirements.txt
python -m uvicorn bot:app --host 127.0.0.1 --port 8765
```

Then run `python judge_simulator.py` after configuring its local judge LLM. Generate the canonical static artifact with `python generate_submission.py` (the expanded dataset is created first if needed).

Trade-off: a deterministic composer is safer and faster than an LLM-only implementation, but it has less copy variation. An optional future LLM layer should be constrained to facts selected by this composer and retain the deterministic fallback.
