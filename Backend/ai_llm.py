"""
AI PREVENTION PROPOSER -- LLM call reliability wrapper (Part 5).

Uses Groq (GROQ_API_KEY in Backend/.env). The free tier limits both
requests and tokens per minute and per day, so every call is paced by
_wait_for_rate_limit_slot and a 429 is waited out, not hammered.

Every LLM call in this feature MUST go through this wrapper, not call
the Groq client directly -- callers only depend on call_llm_json's
return shape (a parsed dict) and its exceptions, never on Groq types.
"""
import json
import os
import threading
import time as _time

import groq

# Re-exported so main.py does not depend on which provider is used.
APIError = groq.APIError

_client = None

# Kept under Groq's free-tier 30 requests/minute. The tokens-per-minute
# limit is usually hit first; that 429 is handled in call_llm_json.
RATE_LIMIT_MAX_CALLS = int(os.environ.get("GROQ_MAX_CALLS_PER_MIN") or 25)
RATE_LIMIT_WINDOW_S = 60.0

# Timestamps (time.time()) of the last real generate_content calls made
# by ANY caller in this process -- module-level and shared on purpose.
# The Hazard Analyst, Proposer, and Strategist all draw from the SAME
# Groq account quota, so pacing only one of them isn't enough; every
# real request across all three has to share one clock.
_call_times = []
_call_times_lock = threading.Lock()


def _wait_for_rate_limit_slot(deadline=None):
    """Blocks until it is safe to make one more real Groq call without
    exceeding the free-tier requests-per-minute limit. Sleeps in a loop
    rather than a single computed delay, since another thread can claim
    a slot while this one is asleep.

    Respects `deadline` the same way call_llm_json already does for
    everything else: if waiting for a slot to free up would run past
    the caller's own time budget, raises TimeoutError instead of
    sleeping past it and returning an answer nobody has time left to use.
    """
    while True:
        now = _time.time()
        with _call_times_lock:
            while _call_times and _call_times[0] <= now - RATE_LIMIT_WINDOW_S:
                _call_times.pop(0)
            if len(_call_times) < RATE_LIMIT_MAX_CALLS:
                _call_times.append(now)
                return
            wait_until = _call_times[0] + RATE_LIMIT_WINDOW_S

        if deadline is not None and wait_until >= deadline:
            # Report the REAL numbers. This message used to hard-code
            # "5 requests/minute" while RATE_LIMIT_MAX_CALLS defaulted to
            # 8, so it told the user a limit the code was not using and
            # gave them no idea how long to wait.
            raise TimeoutError(
                "This run hit the per-minute AI rate limit "
                f"({RATE_LIMIT_MAX_CALLS} calls/{int(RATE_LIMIT_WINDOW_S)}s) with only "
                f"{max(0.0, deadline - now):.0f}s of its time budget left, so it stopped "
                f"instead of waiting {max(0.0, wait_until - now):.0f}s for a free slot. "
                "Wait about a minute and generate again."
            )
        _time.sleep(max(0.05, wait_until - _time.time()))

# Picked from the account's own model list (client.models.list()).
# Overridable with GROQ_MODEL in Backend/.env.
MODEL = os.environ.get("GROQ_MODEL") or "openai/gpt-oss-120b"


def get_client():
    global _client
    if _client is None:
        api_key = os.environ.get("GROQ_API_KEY")
        if not api_key:
            raise RuntimeError("GROQ_API_KEY is not set (Backend/.env) -- the AI Prevention Proposer needs it.")
        # Retries are done here, so the library's own are switched off.
        _client = groq.Groq(api_key=api_key, max_retries=0)
    return _client


def strip_markdown_fences(text):
    """JSON mode should not produce a
    markdown-fenced response, but this is cheap insurance against a
    model that decides to add one anyway -- carried over unchanged from
    earlier versions."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t
        if t.endswith("```"):
            t = t.rsplit("```", 1)[0]
    return t.strip()


# Reasoning tokens come out of the same budget as the answer, so keep
# reasoning low and leave room for the JSON.
REASONING_EFFORT = "low"
MAX_OUTPUT_TOKENS = 2048


def _retry_after_s(error):
    """Seconds Groq asks us to wait after a 429."""
    try:
        return float(error.response.headers.get("retry-after"))
    except (AttributeError, TypeError, ValueError):
        return 10.0


def call_llm_json(prompt, validate_fn=None, max_retries=2, timeout_s=45, temperature=0.3, deadline=None):
    """
    Calls MODEL in JSON mode, retrying (up to max_retries
    additional attempts) on:
      - groq.APIError -- covers rate limits/timeouts/
        connection errors/server errors.
      - json.JSONDecodeError -- a malformed JSON string survived
        strip_markdown_fences.
      - whatever validate_fn(parsed) raises, if given (e.g. a pydantic
        ValidationError for a response that parsed as JSON but doesn't
        match the expected shape).

    Returns the parsed dict on success. Re-raises the LAST error if
    every attempt fails -- the caller (Hazard Analyst / Proposer) is
    responsible for deciding whether a total failure there is fatal or
    just means "skip this one zone/candidate".

    `deadline` (an absolute time.time() cutoff) is checked before EVERY
    attempt, not just once per caller-level loop iteration -- without
    this, a single call's own up-to-(max_retries+1)*timeout_s retry
    budget can alone blow past /ai/prevention/suggest's entire request
    budget before any of the outer per-zone/per-action-type deadline
    checks in ai_hazard_analyst.py / ai_proposer.py ever get a chance to
    notice. 

    Before every real request this also waits on
    _wait_for_rate_limit_slot -- so a caller's own request can legitimately
    take longer wall-clock time now (spread across the free tier's
    per-minute limits) even though the actual number of API calls
    made is unchanged.
    """
    client = get_client()
    last_error = None

    for attempt in range(max_retries + 1):
        if deadline is not None and _time.time() >= deadline:
            if last_error is not None:
                raise last_error
            raise TimeoutError("call_llm_json: deadline reached before any attempt could complete")
        _wait_for_rate_limit_slot(deadline=deadline)
        try:
            extra = {"reasoning_effort": REASONING_EFFORT} if "gpt-oss" in MODEL else {}
            response = client.chat.completions.create(
                model=MODEL,
                messages=[
                    {"role": "system", "content": "Reply with a single JSON object only."},
                    {"role": "user", "content": prompt},
                ],
                response_format={"type": "json_object"},
                temperature=temperature,
                max_completion_tokens=MAX_OUTPUT_TOKENS,
                timeout=timeout_s,
                **extra,
            )
            raw = response.choices[0].message.content or ""
            cleaned = strip_markdown_fences(raw)
            parsed = json.loads(cleaned)
            if validate_fn is not None:
                validate_fn(parsed)
            return parsed
        except groq.APIError as e:
            last_error = e
            status = getattr(e, "status_code", None)
            if status in (401, 403):
                raise          # a bad key will not get better by retrying
            if status == 429:
                # Usually the tokens-per-minute limit: wait as long as Groq
                # says, unless that runs past the caller's time budget.
                wait = _retry_after_s(e)
                if deadline is not None and _time.time() + wait >= deadline:
                    raise
                _time.sleep(wait)
            continue
        except json.JSONDecodeError as e:
            last_error = e
            continue
        except Exception as e:
            # Anything validate_fn raised (e.g. pydantic ValidationError).
            last_error = e
            continue

    raise last_error
