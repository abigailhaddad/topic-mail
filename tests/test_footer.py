"""topic_mail.footer reproduces every pipeline's footer line byte for byte. Each expected line below is what that
repo's own code printed on 2026-11-29 (main), or, for federal-register, the last line of its committed posts."""
import pytest

from topic_mail import footer, how_url

HUB = "https://data-stories.abigailhaddad.com"
GH = "https://github.com/abigailhaddad"
CASES = [  # repo, how_url, repo_url, claude, the line the repo writes
    ("dod", f"{HUB}/dod/#how", f"{GH}/dod", False,
     "[How this is made](https://data-stories.abigailhaddad.com/dod/#how) · [Code](https://github.com/abigailhaddad/dod)"),
    ("sf133", f"{HUB}/sf133/#how", f"{GH}/sf133-budget-execution", False,
     "[How this is made](https://data-stories.abigailhaddad.com/sf133/#how) · [Code](https://github.com/abigailhaddad/sf133-budget-execution)"),
    ("usaspending", f"{HUB}/usaspending/#how", f"{GH}/usaspending", False,
     "[How this is made](https://data-stories.abigailhaddad.com/usaspending/#how) · [Code](https://github.com/abigailhaddad/usaspending)"),
    ("opm (Claude opening)", f"{HUB}/opm/#how", f"{GH}/opm_ehri_data-1", True,
     "Written with Claude. [How this is made](https://data-stories.abigailhaddad.com/opm/#how) · [Code](https://github.com/abigailhaddad/opm_ehri_data-1)"),
    ("cba", f"{HUB}/cba/#how", f"{GH}/opm-cba-archive", False,
     "[How this is made](https://data-stories.abigailhaddad.com/cba/#how) · [Code](https://github.com/abigailhaddad/opm-cba-archive)"),
    ("usajobs senior-tech", f"{HUB}/senior-tech/#how", f"{GH}/usajobs-weekly", True,
     "Written with Claude. [How this is made](https://data-stories.abigailhaddad.com/senior-tech/#how) · [Code](https://github.com/abigailhaddad/usajobs-weekly)"),
    ("usajobs spc", f"{HUB}/spc/#how", f"{GH}/usajobs-weekly", False,
     "[How this is made](https://data-stories.abigailhaddad.com/spc/#how) · [Code](https://github.com/abigailhaddad/usajobs-weekly)"),
    ("boards", f"{HUB}/boards/#how", f"{GH}/boards-weekly", False,
     "[How this is made](https://data-stories.abigailhaddad.com/boards/#how) · [Code](https://github.com/abigailhaddad/boards-weekly)"),
    ("oira", f"{HUB}/oira/#how", f"{GH}/oira-meetings", False,
     "[How this is made](https://data-stories.abigailhaddad.com/oira/#how) · [Code](https://github.com/abigailhaddad/oira-meetings)"),
    ("eeoc picks", f"{HUB}/eeoc/#how", f"{GH}/eeoc-digest", True,
     "Written with Claude. [How this is made](https://data-stories.abigailhaddad.com/eeoc/#how) · [Code](https://github.com/abigailhaddad/eeoc-digest)"),
    ("eeoc no picks", f"{HUB}/eeoc/#how", f"{GH}/eeoc-digest", False,
     "[How this is made](https://data-stories.abigailhaddad.com/eeoc/#how) · [Code](https://github.com/abigailhaddad/eeoc-digest)"),
    ("congress-common", f"{HUB}/congress-ai/#how", f"{GH}/congress-ai-weekly", True,
     "Written with Claude. [How this is made](https://data-stories.abigailhaddad.com/congress-ai/#how) · [Code](https://github.com/abigailhaddad/congress-ai-weekly)"),
    ("federal-register fr-pra", f"{HUB}/fr-pra/#how", f"{GH}/federal-register", True,
     "Written with Claude. [How this is made](https://data-stories.abigailhaddad.com/fr-pra/#how) · [Code](https://github.com/abigailhaddad/federal-register)"),
    ("reg-comments claude", "https://reg-comments-weekly.abigailhaddad.com/about", f"{GH}/reg-comments-weekly", True,
     "Written with Claude. [How this is made](https://reg-comments-weekly.abigailhaddad.com/about) · [Code](https://github.com/abigailhaddad/reg-comments-weekly)"),
    ("reg-comments code", "https://reg-comments-weekly.abigailhaddad.com/about", f"{GH}/reg-comments-weekly", False,
     "[How this is made](https://reg-comments-weekly.abigailhaddad.com/about) · [Code](https://github.com/abigailhaddad/reg-comments-weekly)"),
    ("ota-watch picks", "https://ota-watch.abigailhaddad.com/about", f"{GH}/ota-watch", True,
     "Written with Claude. [How this is made](https://ota-watch.abigailhaddad.com/about) · [Code](https://github.com/abigailhaddad/ota-watch)"),
    ("ota-watch no picks", "https://ota-watch.abigailhaddad.com/about", f"{GH}/ota-watch", False,
     "[How this is made](https://ota-watch.abigailhaddad.com/about) · [Code](https://github.com/abigailhaddad/ota-watch)"),
    ("federal-solicitations", "https://rfp-watch.abigailhaddad.com/about", f"{GH}/federal-solicitations", True,
     "Written with Claude. [How this is made](https://rfp-watch.abigailhaddad.com/about) · [Code](https://github.com/abigailhaddad/federal-solicitations)"),
    # data-story-template's render.footer, without the "---\n" line it puts before the footer
    ("template", f"{HUB}/water/#how", "https://github.com/x/y", True,
     "Written with Claude. [How this is made](https://data-stories.abigailhaddad.com/water/#how) · [Code](https://github.com/x/y)"),
]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c[0])
def test_each_repos_footer(case):
    _, how, repo, claude, want = case
    assert footer(how, repo, claude) == want


def test_template_local_run_fallbacks():
    # data-story-template render.footer output (after its "---\n") with no site_url / github_repo
    assert footer("", "", False, slug="water") == "How this is made: methods/water.md"
    assert footer("https://h/#how", "", True) == "Written with Claude. [How this is made](https://h/#how)"
    assert footer("", "https://github.com/x/y", False, slug="water") == "How this is made: methods/water.md · [Code](https://github.com/x/y)"


def test_how_url():
    assert how_url("fr-pra") == "https://data-stories.abigailhaddad.com/fr-pra/#how"


def test_committed_posts_end_in_the_footer():
    from pathlib import Path
    for p in sorted((Path(__file__).parent / "fixtures" / "real_posts").glob("*/*.md")):
        slug = p.parent.name
        repo = "federal-register" if slug.startswith("fr-") else "congress-ai-weekly"
        assert p.read_text(encoding="utf-8").rstrip("\n").split("\n")[-1] == footer(how_url(slug), f"{GH}/{repo}"), p
