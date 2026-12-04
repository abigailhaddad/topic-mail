"""topic_mail.checks: each rule passes a good repo and catches the faults the per-repo copies caught.
(They were also run against every pipeline repo's main on 2026-11-29; see the README for the options each needs.)"""
from pathlib import Path

from topic_mail import checks, footer, how_url, posts

HF = "https://huggingface.co/datasets/abigailhaddad/x"
HUB = "https://data-stories.abigailhaddad.com/x/"
GOOD_README = f"""# X

The [dataset]({HF}), the [hub page]({HUB}) and [how it's made]({HUB}#how). See [the config](config.yaml).

```bash
pip install -e . && run --week 2026-11-16
```

1. Step one uses `--limit 50`.
    indented code 2026

## License

MIT, Copyright 2026
"""


def _repo(tmp_path, readme):
    (tmp_path / "README.md").write_text(readme, encoding="utf-8")
    (tmp_path / "config.yaml").write_text("x: 1\n")
    return tmp_path / "README.md"


def test_readme_good(tmp_path):
    assert checks.readme_problems(_repo(tmp_path, GOOD_README), must_link=[HF, HUB, HUB + "#how"]) == []


def test_readme_faults(tmp_path):
    bad = GOOD_README.replace("The [dataset]", "Uses claude-sonnet-5-5 for $3 a week across 120 agencies. The [dataset]")
    bad = bad.replace("(config.yaml)", "(missing.yaml)")
    probs = checks.readme_problems(_repo(tmp_path, bad), must_link=[HF, "https://example.com/nope"])
    joined = "\n".join(probs)
    for want in ("model id", "dollar", "'120'", "does not link https://example.com/nope", "missing.yaml"):
        assert want in joined, want


def test_readme_allowed_numbers(tmp_path):
    md = GOOD_README.replace("# X", "# X\n\nMeetings under Executive Order 12866.")
    assert checks.readme_problems(_repo(tmp_path, md)) != []
    assert checks.readme_problems(_repo(tmp_path, md), allowed_numbers={"12866"}) == []


def test_methods(tmp_path):
    good = "Each week's new items, picked by code.\n\n- The rules: [select.py](https://github.com/x/y/blob/main/select.py#L10)\n"
    assert checks.methods_problems(good) == []
    p = tmp_path / "m.md"
    p.write_text(good + "- Keeps the top 5 items, $2 cap, claude-haiku-5-5; matches not awarded yet\n")
    probs = checks.methods_problems(p, forbidden={"not awarded yet", "unrelated phrase"})
    assert any("'5'" in x for x in probs) and any("dollar" in x for x in probs) and any("model id" in x for x in probs)
    assert any("not awarded yet" in x for x in probs) and not any("unrelated phrase" in x for x in probs)


def test_rule_strings(tmp_path):
    f = tmp_path / "rules.py"
    f.write_text('import re\nTERMS = ["sole source award", "short", "https://x.example/long/url"]\n'
                 'def f(s):\n    return re.search(r"not (?:been )?awarded|withdrawn notice", s)\n')
    got = checks.rule_strings([f])
    assert "sole source award" in got and "withdrawn notice" in got and "short" not in got
    assert not any(s.startswith("http") for s in got)


def test_text_in_code_and_unused_keys(tmp_path):
    code = tmp_path / "render.py"
    code.write_text('"""Docstrings may quote: Most comments posted this week."""\n'
                    'T = TEXT\n'
                    'def f():\n    # comments may too: Most comments posted this week\n'
                    '    return T["heading"] + t("intro") + "Also moving up the list"\n')
    text = {"heading": "Most comments posted this week", "intro": "Also moving up the list",
            "unused": "Never read anywhere", "maps": {"AR": "Arbitration review"}}
    assert checks.text_in_code_problems(text, [code]) == ["render.py repeats text intro: 'Also moving up the list'"]
    assert len(checks.text_in_code_problems(text, [code], literals=False)) == 2   # the heading in comments counts too
    assert checks.text_in_code_problems(text, [code], ignore=["intro"]) == []
    unused = checks.unused_text_keys(text, [code], skip=["maps"])
    assert unused == ["text key unused is not used in the code", "text key maps is not used in the code"]
    assert "text key maps.AR is not used in the code" in checks.unused_text_keys(text, [code])
    assert checks.unused_text_keys(text, [code], ignore=["unused", "maps"]) == []


def test_text_in_code_short_phrases(tmp_path):
    code = tmp_path / "a.py"
    code.write_text('X = "items from this week only"\nY = "EEOC decisions"\n')
    text = {"lead": "this week", "tag": "EEOC decisions"}
    assert len(checks.text_in_code_problems(text, [code])) == 2
    assert checks.text_in_code_problems(text, [code], whole_under=25) == ["a.py repeats text tag: 'EEOC decisions'"]
    assert checks.text_in_code_problems(text, [code], min_len=15) == []


def test_post_problems(tmp_path):
    posts.write_post(tmp_path, "Tag", "s", "2026-11-16", "Subject", "Body")
    posts.write_post(tmp_path, "Monthly", "m", "2026-11-01", "Subject", "Body")
    (tmp_path / "posts" / "s" / ".gitkeep").write_text("")
    assert checks.post_problems(tmp_path, {"s": "Tag", "m": "Monthly"}, monthly=["m"]) == []
    posts.write_post(tmp_path, "Wrong tag", "s", "2026-11-17", "[Example] Subject", "Body")
    (tmp_path / "posts" / "other").mkdir()
    (tmp_path / "posts" / "other" / "2026-11-16.md").write_text("x")
    probs = "\n".join(checks.post_problems(tmp_path, {"s": "Tag", "m": "Monthly"}))
    for want in ("not the Buttondown tag 'Tag'", "is not a Monday", "[Example]", "posts/other: not one of",
                 "m/2026-11-01.md: week 2026-11-01 is not a Monday"):
        assert want in probs, want


def test_footer_problems():
    f = footer(how_url("x"), "https://github.com/a/x", claude=False)
    assert checks.footer_problems("Body.\n\n" + f + "\n", how_url("x"), "https://github.com/a/x", False) == []
    assert checks.footer_problems("Body.\n\n" + f, how_url("x"), "https://github.com/a/x", True)
    assert checks.footer_problems("Claude says hi.\n\n" + footer(how_url("x"), "r") + "\n", how_url("x"), "r", True)
    assert checks.footer_problems(f + "\n\nTrailing line\n", how_url("x"), "https://github.com/a/x", False)


# ---------- list_problems ----------

DEC4 = """## Board decisions

*Nonprecedential decisions*
- A v. B
- C v. D

*Precedential decisions*
* E v. F
"""
DEC4_FIXED = DEC4.replace("*\n- A", "*\n\n- A").replace("*\n* E", "*\n\n* E")


def test_list_problems_dec4_shape_fails():
    out = checks.list_problems(DEC4)
    assert len(out) == 2 and "line 4" in out[0] and "Nonprecedential" in out[0] and "line 8" in out[1]


def test_list_problems_fixed_shape_passes():
    assert not checks.list_problems(DEC4_FIXED)


def test_list_problems_heading_then_list_and_glued_heading_are_fine():
    # verified with Python-Markdown 3.10: both render as a heading plus a list / paragraph
    assert not checks.list_problems("## Heading\n- a\n- b\n\ntext\n## Glued\ntext\n")


def test_list_problems_numbered_and_plus():
    assert checks.list_problems("Intro:\n1. a\n2. b\n")
    assert checks.list_problems("Intro:\n1) a\n")
    assert checks.list_problems("Intro:\n+ a\n")
    assert not checks.list_problems("Intro:\n\n1. a\n2. b\n")


def test_list_problems_code_fences_ignored():
    assert not checks.list_problems("Run:\n\n```\ntext\n- not a list\n1. nor this\n```\n\nafter\n")
    assert not checks.list_problems("Run:\n\n~~~\ntext\n- x\n~~~\n")
    # the text after a closed fence is checked again
    assert checks.list_problems("```\nx\n```\n\nsome text\n- a\n")


def test_list_problems_nested_and_continuation_items():
    assert not checks.list_problems("- a\n  - b\n    - c\n- d\n")
    assert not checks.list_problems("- a\n  wrapped line\n  - b\n- c\n")
    assert not checks.list_problems("1. a\n   - b\n2. c\n")
    # an indented item under a plain paragraph is still folded into it
    assert checks.list_problems("para\n  - b\n")


def test_list_problems_not_lists():
    assert not checks.list_problems("*italic*\n**bold**\n-5 degrees\n* * *\n---\n")
    assert not checks.list_problems("")


def test_list_problems_year_with_period_counts_as_a_numbered_item():
    # "2026. A year" is an ordered-list item to Python-Markdown too, so a line like this under text is flagged
    assert checks.list_problems("Since\n2026. A year\n")
