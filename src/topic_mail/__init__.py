"""Send one topic of a Buttondown newsletter.

    from topic_mail import send
    send("RFP Watch", subject, markdown_body, edition="2026-11-30", mode="draft")

See send() for the modes and what is checked before anything goes out.
"""

from .core import TopicMailError, send

__all__ = ["send", "TopicMailError"]
