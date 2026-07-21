"""LLM post generation (OpenRouter) plus a deterministic mock, with strict validation.

Both generators return the same shape:
    {
        "posts": [
            {"username": str, "text": str, "post_type": "original"|"reply"|"quote",
             "reply_to_index": int|None, "quote_index": int|None,
             "reply_to_post_id": int|None, "quote_post_id": int|None,
             "delay_seconds": int},
            ...
        ],
        "trending_topics": [{"topic": str, "posts": str}, ...],
    }
reply_to_index / quote_index reference earlier posts *within the batch*;
reply_to_post_id / quote_post_id reference already-published posts by DB id.
"""
import json

import config

VALID_POST_TYPES = ("original", "reply", "quote", "repost")
MAX_POST_CHARS = 560


class GenerationError(Exception):
    """Raised when the LLM output is missing, malformed, or fails validation."""


def validate_batch(data, accounts_by_username, existing_post_ids):
    """Validate raw generator output. Returns (posts, trending_topics) or raises GenerationError."""
    if not isinstance(data, dict):
        raise GenerationError("Generator output is not a JSON object.")
    posts = data.get("posts")
    if not isinstance(posts, list) or not posts:
        raise GenerationError("Generator output has no 'posts' list.")

    cleaned = []
    for i, p in enumerate(posts):
        if not isinstance(p, dict):
            raise GenerationError(f"Post {i} is not an object.")
        username = p.get("username", "")
        if username not in accounts_by_username:
            raise GenerationError(f"Post {i} uses unknown account @{username}.")
        text = (p.get("text") or "").strip()
        if not text:
            raise GenerationError(f"Post {i} (@{username}) has empty text.")
        if len(text) > MAX_POST_CHARS:
            text = text[: MAX_POST_CHARS - 1] + "…"
        post_type = p.get("post_type", "original")
        if post_type not in VALID_POST_TYPES:
            raise GenerationError(f"Post {i} has invalid post_type '{post_type}'.")

        def ref_index(key):
            v = p.get(key)
            if v is None:
                return None
            if not isinstance(v, int) or not (0 <= v < i):
                raise GenerationError(f"Post {i} has invalid {key}={v!r} (must reference an earlier post in the batch).")
            return v

        def ref_post_id(key):
            v = p.get(key)
            if v is None:
                return None
            if not isinstance(v, int) or v not in existing_post_ids:
                raise GenerationError(f"Post {i} references unknown post id {v!r} in {key}.")
            return v

        reply_to_index = ref_index("reply_to_index")
        quote_index = ref_index("quote_index")
        reply_to_post_id = ref_post_id("reply_to_post_id")
        quote_post_id = ref_post_id("quote_post_id")
        if post_type == "reply" and reply_to_index is None and reply_to_post_id is None:
            raise GenerationError(f"Post {i} is a reply but references no parent post.")
        if post_type == "quote" and quote_index is None and quote_post_id is None:
            raise GenerationError(f"Post {i} is a quote but references no quoted post.")

        delay = p.get("delay_seconds", i * 10)
        if not isinstance(delay, (int, float)) or delay < 0:
            delay = i * 10
        cleaned.append({
            "username": username,
            "text": text,
            "post_type": post_type,
            "reply_to_index": reply_to_index,
            "quote_index": quote_index,
            "reply_to_post_id": reply_to_post_id,
            "quote_post_id": quote_post_id,
            "delay_seconds": int(delay),
        })

    trending = data.get("trending_topics") or []
    cleaned_trending = []
    if isinstance(trending, list):
        for t in trending[:8]:
            if isinstance(t, dict) and isinstance(t.get("topic"), str) and t["topic"].strip():
                cleaned_trending.append({"topic": t["topic"].strip()[:60], "posts": str(t.get("posts", ""))[:20]})
    return cleaned, cleaned_trending


def _roster_block(accounts):
    lines = []
    for a in accounts:
        lines.append(
            f"- @{a.username} ({a.display_name}; {a.archetype}; {a.follower_count:,} followers; "
            f"reliability {a.reliability}). Style: {a.style} Worldview: {a.worldview}"
        )
    return "\n".join(lines)


def _recent_posts_block(recent_posts):
    if not recent_posts:
        return "(no posts yet)"
    lines = []
    for p in recent_posts:
        prefix = f"[id={p.id}] @{p.account_username}"
        if p.post_type == "reply" and p.reply_to_post_id:
            prefix += f" (reply to id={p.reply_to_post_id})"
        elif p.post_type == "quote" and p.quote_post_id:
            prefix += f" (quoting id={p.quote_post_id})"
        lines.append(f"{prefix}: {p.text}")
    return "\n".join(lines)


SYSTEM_PROMPT = """You are the social-media engine for a fictional crisis-simulation exercise. You write posts for a Twitter/X-like platform called Signal, reacting to developments in an unfolding scenario about a fictional AI company.

All people, companies and events are fictional. Content should be plausible and varied, like a real feed: different accounts have different knowledge, biases, writing styles and levels of accuracy. Some misunderstand things, exaggerate, joke, argue with each other, or connect the event to their own hobby-horses. Accounts with a 'confidential' or 'leaked' event should only know what would plausibly reach them.

Respond ONLY with a JSON object, no markdown fences, in exactly this shape:
{
  "posts": [
    {
      "username": "account_username_without_@",
      "text": "the post text",
      "post_type": "original" | "reply" | "quote",
      "reply_to_index": null or index of an EARLIER post in this batch,
      "quote_index": null or index of an EARLIER post in this batch,
      "reply_to_post_id": null or the id of an existing published post,
      "quote_post_id": null or the id of an existing published post,
      "delay_seconds": integer seconds after the batch starts publishing (used for ordering)
    }
  ],
  "trending_topics": [ {"topic": "#Hashtag or phrase", "posts": "12.4K"} ]
}

Rules:
- Use only usernames from the roster provided.
- Mix post types: mostly originals, plus some replies and quotes reacting to each other (via *_index) and to existing feed posts (via *_post_id).
- A reply/quote must have a larger delay_seconds than the post it references.
- Match each account's style and worldview closely; vary length, tone and quality. Include typos or lowercase style only where the account's style calls for it.
- Higher intensity means more posts from major accounts, more alarm, more speculation. Lower intensity means more casual and joking posts.
- Update trending_topics to reflect the conversation (3-6 topics)."""


class SocialMediaGenerator:
    """Generates posts via OpenRouter using the OpenAI SDK."""

    def __init__(self, api_key=None, model=None):
        from openai import OpenAI

        self.client = OpenAI(
            base_url=config.OPENROUTER_BASE_URL,
            api_key=api_key or config.OPENROUTER_API_KEY,
        )
        self.model = model or config.OPENROUTER_MODEL

    def _chat(self, messages, max_tokens=8000):
        try:
            resp = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
            )
        except Exception as exc:
            raise GenerationError(f"OpenRouter request failed: {exc}") from exc
        content = resp.choices[0].message.content if resp.choices else None
        if not content:
            raise GenerationError("OpenRouter returned an empty response.")
        return content

    def generate_posts(self, event, scenario_summary, recent_posts, accounts, n, intensity):
        user_prompt = f"""SCENARIO SO FAR:
{scenario_summary or '(the scenario is just beginning)'}

NEW DEVELOPMENT (status: {event.status}, intensity {intensity}/10):
Title: {event.title}
Description: {event.description}
Facilitator-only context (informs what could plausibly leak or be inferred; do NOT state it verbatim unless status makes it public): {event.private_context or '(none)'}

ACCOUNT ROSTER:
{_roster_block(accounts)}

RECENT FEED (oldest first; you may reply to/quote these by id):
{_recent_posts_block(recent_posts)}

Write {n} posts reacting to the new development, following the rules. Spread delay_seconds between 0 and {max(60, n * 25)}."""
        content = self._chat([
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ])
        try:
            data = json.loads(content)
        except ValueError as exc:
            raise GenerationError(f"Model returned invalid JSON: {exc}") from exc
        accounts_by_username = {a.username: a for a in accounts}
        existing_ids = {p.id for p in recent_posts}
        posts, trending = validate_batch(data, accounts_by_username, existing_ids)
        return {"posts": posts, "trending_topics": trending}

    def update_summary(self, previous_summary, event, published_posts):
        posts_text = "\n".join(f"@{p.account_username}: {p.text}" for p in published_posts[:40])
        prompt = f"""Previous scenario summary:
{previous_summary or '(none)'}

New development just published to the feed:
{event.title if event else '(manual posts)'} — {event.description if event else ''}

Sample of the posts that went out:
{posts_text}

Write an updated running summary of the scenario and public mood in <= 180 words, as plain prose. Respond as JSON: {{"summary": "..."}}"""
        content = self._chat([{"role": "user", "content": prompt}], max_tokens=1000)
        try:
            data = json.loads(content)
            summary = (data.get("summary") or "").strip()
        except ValueError:
            summary = ""
        return summary or previous_summary


class MockGenerator:
    """Deterministic offline generator so the app works with no API key."""

    MOCK_TEXTS = [
        ("original", "BREAKING: {title}. More as we get it."),
        ("original", "So about \"{title}\" — I have questions. A thread. 1/"),
        ("original", "ok everyone stay calm about {title}. it's probably nothing. (it's never nothing)"),
        ("reply", "Replying because this deserves more attention. What's the actual source here?"),
        ("original", "Statement: We are monitoring reports regarding {title} and will respond as appropriate."),
        ("quote", "This is exactly what I've been warning about. Bookmark this post."),
        ("original", "{title}?? and I was just about to log off 💀"),
        ("reply", "Counterpoint: we've seen this pattern before and it was always mundane. Wait for evidence."),
        ("original", "What {title} means for the ecosystem: less than the timeline thinks, more than the company admits."),
        ("quote", "translation from PR-speak: it's worse than they're saying"),
        ("original", "Genuinely asking: can someone credible explain what '{title}' actually implies?"),
        ("original", "New: {title}. Officials have been asked for comment."),
    ]

    def generate_posts(self, event, scenario_summary, recent_posts, accounts, n, intensity):
        usable = [a for a in accounts]
        posts = []
        for i in range(n):
            post_type, template = self.MOCK_TEXTS[i % len(self.MOCK_TEXTS)]
            account = usable[(i * 7 + len(event.title)) % len(usable)]
            ref_index = None
            if post_type in ("reply", "quote") and i > 0:
                ref_index = max(0, i - 2)
            elif post_type in ("reply", "quote"):
                post_type = "original"
            posts.append({
                "username": account.username,
                "text": template.format(title=event.title),
                "post_type": post_type,
                "reply_to_index": ref_index if post_type == "reply" else None,
                "quote_index": ref_index if post_type == "quote" else None,
                "reply_to_post_id": None,
                "quote_post_id": None,
                "delay_seconds": i * 15,
            })
        words = [w.strip("#.,!?:;\"'").title() for w in event.title.split()[:2] if len(w) > 3]
        trending = [{"topic": f"#{''.join(words) or 'Developing'}", "posts": f"{(intensity or 5) * 7}.1K"},
                    {"topic": event.title[:40], "posts": f"{(intensity or 5) * 3}.4K"}]
        accounts_by_username = {a.username: a for a in accounts}
        existing_ids = {p.id for p in recent_posts}
        validated, trending = validate_batch({"posts": posts, "trending_topics": trending},
                                             accounts_by_username, existing_ids)
        return {"posts": validated, "trending_topics": trending}

    def update_summary(self, previous_summary, event, published_posts):
        line = f"Latest: '{event.title}' drew {len(published_posts)} new posts and ongoing speculation." if event else \
            f"{len(published_posts)} new posts were published."
        summary = (previous_summary + " " if previous_summary else "") + line
        return summary[-2000:]


def get_generator():
    if config.use_mock_llm():
        return MockGenerator()
    return SocialMediaGenerator()
