"""The last line of every Federal Data Stories email:

    Written with Claude. [How this is made](<how_url>) · [Code](<repo_url>)

claude=False drops "Written with Claude. " (a code-only topic, or an email with no Claude text that week).
The words are in text.yaml. The line goes alone at the end of the body.
"""
from __future__ import annotations

from .text import TEXT

T = TEXT["footer"]
HUB_URL = TEXT["hub_url"]


def footer(how_url: str, repo_url: str, claude: bool = True, slug: str = "") -> str:
    """The footer line. data-story-template's local-run fallbacks: with no how_url it says where the methods file is
    (text footer.how_no_link, needs slug); with no repo_url the Code link is left off. Every topic that sends has
    both."""
    c = T["claude"] if claude else ""
    if not how_url:
        how = T["how_no_link"].format(how=T["how"], slug=slug)
        return c + how + (T["code_part"].format(code=T["code"], repo_url=repo_url) if repo_url else "")
    if not repo_url:
        return c + T["how_part"].format(how=T["how"], how_url=how_url)
    return T["line"].format(claude=c, how=T["how"], how_url=how_url, code=T["code"], repo_url=repo_url)


def how_url(slug: str) -> str:
    """The topic's methods on the hub: https://data-stories.abigailhaddad.com/<slug>/#how."""
    return f"{HUB_URL}/{slug}/#how"
