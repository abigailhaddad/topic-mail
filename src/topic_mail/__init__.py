"""Send one topic of a Buttondown newsletter, plus the pieces every Federal Data Stories pipeline shares.

    from topic_mail import send
    send("RFP Watch", subject, markdown_body, edition="2026-11-30", mode="draft")

    from topic_mail import footer, how_url, posts, checks
    body += "\\n\\n" + footer(how_url("dod"), "https://github.com/abigailhaddad/dod", claude=False)
    posts.write_post(ROOT, "DoD contract announcements", "dod", "2026-11-16", subject, body)

    from topic_mail import LLMCheck, HeldSend, HELD_EXIT
    llm = LLMCheck()                 # any model call that fails after retries, or no key, holds the send
    try:
        send(topic, subject, body, edition, mode="send", llm=llm)
    except HeldSend:
        return HELD_EXIT

    from topic_mail import quiet_exit
    if not items:                    # a quiet week: run the data's freshness/coverage checks FIRST, then
        return quiet_exit(freshness_problems, "Jones Act")   # 0 only when the data was current and complete

See send() for the modes and what is checked before anything goes out; posts, footer and checks for the rest.
"""

from . import checks, posts
from .core import HeldSend, TopicMailError, send
from .llm import ITEM_FAILURE_SHARE, LLMCheck
from .retry import anthropic_client, retry_waited
from .footer import footer, how_url

HELD_EXIT = 3   # a pipeline's exit code for a held send: the draft is saved and the run fails


def quiet_exit(problems: list[str], label: str = "") -> int:
    """The exit code for a week with nothing to send. A quiet week looks exactly like a source that failed or
    went stale (an empty fetch, a mirror that stopped updating), so it only counts as quiet when the pipeline's
    own freshness and coverage checks ran first and found nothing wrong: returns 0. With any problem it prints
    them and returns HELD_EXIT, in every mode, so the run fails and the failure issue opens.
    The standard for every topic (2026-12-05): never return 0 from a quiet week before those checks."""
    import sys
    tag = f"{label}: " if label else ""
    if problems:
        print(f"HELD: {tag}the week looks quiet, but the data may not be complete: " + "; ".join(problems),
              file=sys.stderr)
        return HELD_EXIT
    print(f"{tag}quiet week: nothing to send (data checks passed)", file=sys.stderr)
    return 0


__version__ = "0.7.0"
__all__ = ["send", "TopicMailError", "HeldSend", "LLMCheck", "ITEM_FAILURE_SHARE", "anthropic_client", "retry_waited", "footer", "how_url", "posts", "checks", "HELD_EXIT", "quiet_exit"]
