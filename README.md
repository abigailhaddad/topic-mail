# topic-mail

Sends one topic of a Buttondown newsletter. One newsletter (Federal Data Stories) carries several
topics; each topic is a tag that subscribers can turn on or off in their Buttondown portal. An email
sent with topic-mail goes only to subscribers with that topic's tag.

```bash
pip install "topic-mail @ git+https://github.com/abigailhaddad/topic-mail"
```

```python
from topic_mail import send

send("RFP Watch", "RFP Watch: week of Nov 30", markdown_body, edition="2026-11-30", mode="send")
```

The key comes from `BUTTONDOWN_API_KEY` (or `api_key=`) and is never printed.

## Modes

- `dry-run`: looks up the topic and checks for an earlier send. Writes nothing.
- `draft`: saves the email as a draft, filtered to the topic. `preview_to=["you@example.com"]` also
  emails a test copy to those addresses only.
- `send`: saves and checks the draft, then sends it. With `publish_date`, it's scheduled instead.

## What it checks

- The topic must match exactly one tag. An unknown topic is an error, because an email with no
  filter would go to the whole list.
- An edition is sent once. Every email carries `topic` and `edition` in its metadata, and a second
  call for the same pair does nothing if the first was sent or scheduled. If it's still a draft,
  the draft is updated instead of duplicated.
- The email is always created as a draft first, read back, and sent only if Buttondown stored
  exactly the topic filter and metadata.
- A create or send that fails with a network error or a 5xx isn't retried, since it may have gone
  through. Rerunning is safe, because the edition check finds it.

## Adding a topic

1. In Buttondown, under Subscribers → Tags, create a tag named for the topic. Turn on
   "Subscribers can edit" and write a public description; subscribers see both in their portal.
2. Call `send()` with that name.
3. On the topic's own site, add the sign-up form with a hidden tag:

```html
<form action="https://buttondown.com/api/emails/embed-subscribe/abigailhaddad" method="post">
  <input type="email" name="email" required placeholder="you@example.com">
  <input type="hidden" name="embed" value="1">
  <input type="hidden" name="tag" value="RFP Watch">
  <button type="submit">Subscribe</button>
</form>
```

Buttondown's own subscribe page signs people up with no topic. Point subscribe links at a form
like this one instead.

## Tests

```bash
pip install -e ".[test]" && pytest
```

The tests run against a fake Buttondown that checks each request against the API's rules: version
header, filter shape, and the live-send header. They never call the real API. The module was also
checked against the real API on 2026-11-27 by creating, reading back, updating, and deleting a
draft.
