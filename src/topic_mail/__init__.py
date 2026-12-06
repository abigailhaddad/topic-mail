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

See send() for the modes and what is checked before anything goes out; posts, footer and checks for the rest.
"""

from . import checks, posts
from .core import HeldSend, TopicMailError, send
from .llm import ITEM_FAILURE_SHARE, LLMCheck
from .retry import anthropic_client, retry_waited
from .footer import footer, how_url

HELD_EXIT = 3   # a pipeline's exit code for a held send: the draft is saved and the run fails

__version__ = "0.4.0"
__all__ = ["send", "TopicMailError", "HeldSend", "LLMCheck", "ITEM_FAILURE_SHARE", "anthropic_client", "retry_waited", "footer", "how_url", "posts", "checks", "HELD_EXIT"]
