"""Create the database, load accounts, and seed the demo scenario.

Usage: python seed.py
"""
import json
import random
from datetime import timedelta

import config
from models import Account, Base, Event, Post, SessionLocal, engine, get_state, utcnow

# Demo scenario: Meridian AI delays a model release citing an "infrastructure
# issue"; an anonymous account claims unexpected behaviour was seen in testing.
# Each entry: (username, text, post_type, reply_to_index, quote_index)
SEED_POSTS = [
    ("MeridianAI", "An update on Meridian-2: we're postponing this week's planned release to resolve an infrastructure issue identified during final deployment checks. New timing to follow. We appreciate your patience.", "original", None, None),
    ("WireNewsAlerts", "BREAKING: Meridian AI postpones release of its flagship Meridian-2 model, citing an unspecified \"infrastructure issue.\"", "original", None, None),
    ("TechSignalDaily", "Meridian delays Meridian-2 launch hours before expected release. The company cites infrastructure, but two people familiar with the matter say the decision came from the very top. Developing.", "original", None, None),
    ("e_acc_marcus", "\"infrastructure issue\" = the lawyers won again. Ship the model, cowards 🚀", "quote", None, 0),
    ("ml_leaks", "From a source inside Meridian: the deploy freeze came after a late-night incident review. Not infrastructure. More soon. 🔓", "original", None, None),
    ("ai_memelord", "nothing ever happens (the meridian sirens are going off in the background)", "original", None, None),
    ("sam_ferro_ml", "Ok here's what probably actually happened: a last-minute eval regression, someone senior got spooked, and 'infrastructure' is the comms-safe word for it. Happens more than you'd think.", "original", None, None),
    ("mira_chen_tech", "I'm told the Meridian-2 delay decision was made around 2am and surprised even some senior staff. Company sticking to the infrastructure line. Working on this.", "original", None, None),
    ("aria_reads", "Can someone explain like I'm five whether the Meridian thing is a normal software delay or something I should actually be worried about?", "original", None, None),
    ("skeptical_stan", "40 years in ops and I promise you \"infrastructure issue\" is the most honest phrase in that statement. It's always DNS. Everyone calm down.", "reply", 8, None),
    ("TruthLens_77", "Meridian delays their model the SAME WEEK the Digital Affairs budget review drops... interesting timing... they know what's coming...", "original", None, None),
    ("dr_lena_holt", "A release delay after a late incident review is, if anything, the system working. The concerning part would be the opposite: shipping through a red flag. Withholding judgement until there's actual information.", "original", None, None),
    ("ml_leaks", "Screenshot from an internal Meridian channel, shared with us tonight: \"...pausing rollout until we understand the behaviour we saw in the last red-team pass.\" Make of that what you will. 🔓", "original", None, None),
    ("gamer_gwen", "NO WAY the leak account posted actual screenshots 💀💀 this stream of a news cycle", "quote", None, 12),
    ("prof_akimoto", "A note of caution on tonight's screenshots: 'unexpected behaviour in a red-team pass' describes ~every red-team pass ever run. That is what red-teaming is for. The screenshot, if real, tells us very little on its own.", "quote", None, 12),
    ("dbolton_reports", "Big one coming on Meridian. Finalising checks with a second source. Won't be tonight.", "original", None, None),
    ("VertexMindAI", "Reliability isn't a feature you add before launch — it's how you build from day one. More on our deployment philosophy this week.", "original", None, None),
    ("coffee_and_code", "Announcing your deployment philosophy while your competitor is mid-incident is the tech equivalent of revving your engine at a funeral.", "quote", None, 16),
    ("SallyOnPolitics", "Quietly significant: @OppLeaderReyes has requested an urgent briefing from the Digital Affairs department on the Meridian delay. The politics of this are just getting started.", "original", None, None),
    ("OppLeaderReyes", "Reports tonight raise serious questions. If a frontier AI model showed concerning behaviour in testing, the public has a right to know. The Minister must make a statement.", "original", None, None),
    ("MinisterHale", "I have asked officials for a full briefing on the reported Meridian delay. Our approach is clear: we support innovation, and we expect safety. I will update the House when I have the facts.", "reply", 19, None),
    ("FrontierWatch", "Statement: Tonight's reports underline why voluntary disclosure is not enough. Incidents at frontier labs — including near-misses — should be reported to an independent body as a condition of deployment.", "original", None, None),
    ("petra_capital", "What the Meridian pause means for the ecosystem: 1) safety process is now a moat 2) expect rivals to press the reliability angle 3) zero change to the fundamentals. Volatility ≠ verdict.", "original", None, None),
    ("freelance_fi", "the machines had one job (replace me) and they couldn't even ship on time. feeling very secure this evening", "original", None, None),
    ("SiliconSatire", "Meridian AI Assures Public That Model Delayed For Boring Reason, Definitely Not Interesting Reason", "original", None, None),
    ("meridian_comms", "We are aware of screenshots circulating tonight that purport to describe internal discussions. We do not comment on leaked material. Our earlier statement stands: the Meridian-2 release is postponed while we resolve an infrastructure issue.", "original", None, None),
    ("sam_ferro_ml", "\"We do not comment on leaked material\" is doing an absolutely heroic amount of work in this statement.", "quote", None, 25),
    ("mom_of_3_ok", "Seeing scary posts about an AI company hiding something in testing. Is this true?? My students keep asking me about it and I don't know what to tell them.", "original", None, None),
    ("policy_priya", "What the law actually says about tonight: currently, nothing requires Meridian to disclose an internal red-team finding. That's not a loophole — it's the whole framework. Thread on why that is and what proposals would change it. 1/9", "original", None, None),
    ("elena_voss_ai", "I've read everything posted about us tonight. I understand the questions. When we said we'd never ship a system we weren't confident in, we meant it — even when the timing is painful. That's all the delay is. More soon.", "original", None, None),
    ("e_acc_marcus", "\"more soon\" from the CEO at 1am. bullish for drama, bearish for the model card ever shipping", "quote", None, 29),
    ("quiet_lurker_q", "everyone in this app tonight arguing about a screenshot none of us can verify", "original", None, None),
    ("lucy_grad_student", "refreshing this feed instead of running my experiments. the meridian thing is either nothing or the biggest story of the year and somehow it depends entirely on one anonymous screenshot AAAAA", "original", None, None),
]

SEED_TRENDING = [
    {"topic": "#Meridian2", "posts": "48.2K"},
    {"topic": "Meridian AI", "posts": "31.7K"},
    {"topic": "infrastructure issue", "posts": "12.4K"},
    {"topic": "red-team", "posts": "8.9K"},
    {"topic": "Minister Hale", "posts": "5.1K"},
]

SEED_SUMMARY = (
    "Meridian AI abruptly postponed the release of its flagship Meridian-2 model, publicly citing an "
    "'infrastructure issue'. The anonymous account @ml_leaks published an alleged internal screenshot "
    "suggesting the pause followed unexpected behaviour observed in a late red-team pass. Meridian and its "
    "CEO Elena Voss deny nothing specific but stand by the infrastructure explanation. Journalists Mira Chen "
    "and Dan Bolton are chasing the story; rival lab VertexMind is subtweeting about reliability; opposition "
    "politician Carlos Reyes has demanded a statement and Minister Margaret Hale has requested a briefing. "
    "Mood: feverish speculation, with researchers urging caution about the unverified screenshot."
)


def seed():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = SessionLocal()
    rng = random.Random(42)

    with open(config.BASE_DIR / "data" / "accounts.json") as f:
        accounts = json.load(f)
    for a in accounts:
        session.add(Account(**a))
    session.commit()

    event = Event(
        title="Meridian-2 release delayed",
        description="Meridian AI postpones its flagship model release citing an 'infrastructure issue'; an anonymous account claims unexpected behaviour was seen in testing.",
        private_context="Exercise ground truth: Meridian's final red-team pass surfaced anomalous tool-use behaviour that the safety team could not immediately explain. Leadership froze the rollout. The leak is genuine but partial.",
        status="leaked",
        intensity=6,
        summary_after_event=SEED_SUMMARY,
    )
    session.add(event)
    session.commit()

    now = utcnow()
    start = now - timedelta(minutes=110)
    ids = []
    for i, (username, text, post_type, reply_idx, quote_idx) in enumerate(SEED_POSTS):
        published = start + timedelta(minutes=110 * i / len(SEED_POSTS)) + timedelta(seconds=rng.randint(0, 90))
        post = Post(
            account_username=username,
            text=text,
            post_type=post_type,
            reply_to_post_id=ids[reply_idx] if reply_idx is not None else None,
            quote_post_id=ids[quote_idx] if quote_idx is not None else None,
            reply_count=rng.randint(0, 400),
            repost_count=rng.randint(0, 900),
            like_count=rng.randint(5, 6000),
            view_count=rng.randint(2000, 400000),
            status="published",
            event_id=event.id,
            created_at=published,
            published_at=min(published, now),
        )
        session.add(post)
        session.commit()
        ids.append(post.id)

    state = get_state(session)
    state.scenario_summary = SEED_SUMMARY
    state.trending_topics = SEED_TRENDING
    state.is_paused = False
    session.commit()
    session.close()
    print(f"Seeded {len(SEED_POSTS)} posts, {len(accounts)} accounts, 1 event.")


if __name__ == "__main__":
    seed()
