"""House-rule checks for a topic's pipeline repo, for its pytest tests. Each returns a list of problems (empty when
the rule holds), so a repo's test is one line:

    from topic_mail import checks
    def test_readme():  assert not checks.readme_problems(ROOT / "README.md", must_link=[HF, HUB_PAGE, METHODS])
    def test_methods(): assert not checks.methods_problems(ROOT / "methods" / "dod.md")
    def test_copy():    assert not checks.text_in_code_problems(TEXT, (ROOT / "digest").rglob("*.py"))
    def test_keys():    assert not checks.unused_text_keys(TEXT, (ROOT / "digest").rglob("*.py"))
    def test_posts():   assert not checks.post_problems(ROOT, {"dod": TOPIC})
    def test_footer():  assert not checks.footer_problems(body, how_url("dod"), REPO, claude=False)

The rules (the house rules every topic follows):
- README: no model id, dollar amount or number outside code, links and the license; links the pages it must
  (the Hugging Face dataset, the hub page, the methods); every relative link points at a file that exists.
- Methods page: no model id, dollar amount or number outside link targets, and nothing copied from the rules code
  (rule_strings()).
- Every word a reader sees lives in yaml: no text value is also typed into the code, and every text key is used.
- Posts: what the hub's build checks (topic is the Buttondown tag of the topic that owns the slug, and the rest).
- Footer: the last line is footer(), and Claude is named nowhere else in the email.
"""
from __future__ import annotations

import ast
import datetime as dt
import re
from pathlib import Path
from typing import Iterable

from .footer import footer as footer_line
from .posts import FILE_RE, REQUIRED, PostError, read_post

NUMBER = re.compile(r"\d[\d,.]*")


def _numbers(prose: str, allowed: Iterable[str]) -> list[str]:
    allowed = set(allowed)
    return [m.group(0) for m in NUMBER.finditer(prose) if m.group(0).rstrip(".,") not in allowed]


def _context(text: str, needle: str) -> str:
    i = text.find(needle)
    return text[max(0, i - 30): i + len(needle) + 30].replace("\n", " ")


# ---------- README ----------

def readme_prose(md: str) -> str:
    """What a README says in its own words: without code blocks, indented code, inline code, link targets, bare
    URLs, numbered-list markers, or the License section and anything after it."""
    md = re.split(r"^#+\s*License\b", md, flags=re.M)[0]
    md = re.sub(r"```.*?```", " ", md, flags=re.S)
    md = re.sub(r"^(?: {4}|\t)(?![-*+] |\d+\. ).*$", " ", md, flags=re.M)   # indented code, not nested list items
    md = re.sub(r"`[^`]*`", " ", md)
    md = re.sub(r"\]\([^)]*\)", "]", md)
    md = re.sub(r"<https?://[^>]*>|https?://\S+", " ", md)
    md = re.sub(r"^\s*\d+\. ", "", md, flags=re.M)
    return md


def readme_problems(readme: Path, must_link: Iterable[str] = (), allowed_numbers: Iterable[str] = ()) -> list[str]:
    """README.md: nothing that drifts, the links it must have, and relative links that resolve.

    must_link: URLs that must appear as a Markdown link target, `(url)`; typically the Hugging Face dataset, the
    topic's hub page and its methods page. allowed_numbers: numbers that are names, not facts (e.g. "12866")."""
    readme = Path(readme)
    md = readme.read_text(encoding="utf-8")
    out = []
    if "claude-" in md.lower():
        out.append("README names a model id (claude-...)")
    if re.search(r"\$\s?\d", md):
        out.append("README has a dollar amount")
    prose = readme_prose(md)
    out += [f"README has a number outside code and links: {n!r} in {_context(prose, n)!r}"
            for n in _numbers(prose, allowed_numbers)]
    out += [f"README does not link {url}" for url in must_link if f"({url})" not in md]
    for rel in re.findall(r"\]\((?!https?:|#|mailto:)([^)#\s]+)", md):
        if not (readme.parent / rel).exists():
            out.append(f"README links {rel}, which does not exist")
    return out


# ---------- methods pages ----------

def methods_problems(page: Path | str, allowed_numbers: Iterable[str] = (), forbidden: Iterable[str] = ()) -> list[str]:
    """A methods page (methods/<slug>.md, shown at the hub's /<slug>/#how): no model id, no dollar amount, no number
    outside link targets, and none of `forbidden` (strings from the rules code, see rule_strings()) in its words.
    page: a path, or the page's text."""
    md = page.read_text(encoding="utf-8") if isinstance(page, Path) else page
    prose = re.sub(r"\]\([^)]*\)", "]", md)
    out = []
    if "claude-" in md.lower():
        out.append("methods page names a model id (claude-...)")
    if re.search(r"\$\s?\d", prose):
        out.append("methods page has a dollar amount")
    out += [f"methods page has a number (it belongs in the linked file): {n!r} in {_context(prose, n)!r}"
            for n in _numbers(prose, allowed_numbers)]
    low = prose.lower()
    out += [f"methods page copies {s!r} from the rules code (link to the file instead)" for s in sorted(set(forbidden))
            if re.search(r"(?<!\w)" + re.escape(s.lower()) + r"(?!\w)", low)]
    return out


def rule_strings(paths: Iterable[Path]) -> set[str]:
    """What a methods page could copy from the rules code: every string in a module-level UPPER_CASE constant and
    every pattern passed to re.*(), plus each alternative inside a pattern. Left out: URLs, strings under 8
    characters, single words under 12 (common words would match any description), and multi-line strings."""
    out = set()
    for p in paths:
        tree = ast.parse(Path(p).read_text(encoding="utf-8"))
        found = []
        for n in tree.body:
            if isinstance(n, (ast.Assign, ast.AnnAssign)):
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                if any(isinstance(t, ast.Name) and t.id.isupper() for t in targets) and n.value is not None:
                    found += [c.value for c in ast.walk(n.value) if isinstance(c, ast.Constant) and isinstance(c.value, str)]
        for n in ast.walk(tree):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                    and n.func.value.id == "re" and n.args and isinstance(n.args[0], ast.Constant)
                    and isinstance(n.args[0].value, str)):
                found.append(n.args[0].value)
        for s in found:
            for piece in [s] + s.split("|"):
                piece = re.sub(r"\\b|\(\?:|[()?]", "", piece).strip()
                if len(piece) < 8 or piece.startswith("http") or "\n" in piece:
                    continue
                if re.fullmatch(r"\w+", piece) and len(piece) < 12:
                    continue
                out.add(piece)
    return out


# ---------- reader text lives in yaml ----------

def text_leaves(text, path: tuple = ()):
    """(key path, string) for every string in a yaml text tree (dicts and lists)."""
    if isinstance(text, dict):
        for k, v in text.items():
            yield from text_leaves(v, path + (k,))
    elif isinstance(text, list):
        for i, v in enumerate(text):
            yield from text_leaves(v, path + (i,))
    elif isinstance(text, str):
        yield path, text


def _code(code_files: Iterable[Path]) -> dict[Path, str]:
    return {Path(p): Path(p).read_text(encoding="utf-8") for p in code_files}


def string_literals(src: str) -> list[str]:
    """Every string literal in Python source (f-string pieces included), docstrings left out."""
    tree = ast.parse(src)
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in docs]


def text_in_code_problems(text, code_files: Iterable[Path], head: int = 40, min_len: int = 0,
                          literals: bool = True, whole_under: int = 0, ignore: Iterable[str] = ()) -> list[str]:
    """No reader text is also typed into the code. For every string of more than one word (and at least min_len
    characters) in the yaml text tree, each line's first `head` characters must not appear in the code: inside any
    string literal (literals=True: comments and docstrings may mention it) or anywhere in the source
    (literals=False). Single words are skipped: they are also identifiers.
    whole_under: a value shorter than this many characters counts only when a whole string literal equals it
    (a short phrase like "this week" may sit inside longer code strings). ignore: top-level keys not checked."""
    code = _code(code_files)
    lits = {p: string_literals(src) for p, src in code.items()}
    hay = {p: ("\n".join(lits[p]) if literals else src) for p, src in code.items()}
    ignore = set(ignore)
    out = []
    for key, value in text_leaves(text):
        v = value.strip()
        if " " not in v or len(v) < min_len or (key and key[0] in ignore):
            continue
        name = ".".join(map(str, key))
        if len(v) < whole_under:
            out += [f"{p.name} repeats text {name}: {v!r}" for p in code if any(s.strip() == v for s in lits[p])]
            continue
        for line in v.splitlines():
            h = line.strip()[:head]
            if " " not in h:
                continue
            out += [f"{p.name} repeats text {name}: {h!r}" for p, src in hay.items() if h in src]
    return out


def unused_text_keys(text, code_files: Iterable[Path], skip: Iterable[str] = (), depth: int | None = None,
                     ignore: Iterable[str] = ()) -> list[str]:
    """Every key in the yaml text tree is used: its name appears in the code as a quoted string (TEXT["key"],
    t("key"), T['key'], ...). skip: keys whose children are looked up by data, not by name (the children are not
    checked; the key itself is). depth=1 checks only the top-level keys. ignore: keys not checked at all (e.g. read
    as T[f"col_{c}"])."""
    src = "\n".join(_code(code_files).values())
    skip, ignore = set(skip), set(ignore)
    out = []

    def walk(d, path):
        for k, v in d.items():
            if k in ignore:
                continue
            if not re.search(rf"""["']{re.escape(str(k))}["']""", src):
                out.append(f"text key {'.'.join(map(str, path + (k,)))} is not used in the code")
            if isinstance(v, dict) and k not in skip and (depth is None or len(path) + 1 < depth):
                walk(v, path + (k,))

    walk(text, ())
    return out


# ---------- posts ----------

def post_problems(root: Path, tags: dict[str, str], monthly: Iterable[str] = ()) -> list[str]:
    """Every posts/<slug>/*.md under root meets the hub's contract (data-stories build.py read_post): a known slug,
    the required fields, slug = folder, topic = tags[slug] (the Buttondown tag of the topic that owns the slug),
    week = file name and a Monday (the 1st for a slug in `monthly`), sent_at with a time zone, a subject that does
    not start with [Example], example true or false, and a body."""
    root = Path(root)
    monthly = set(monthly)
    out = []
    posts = root / "posts"
    for d in sorted(posts.iterdir()) if posts.is_dir() else []:
        if not d.is_dir():
            continue
        files = sorted(f for f in d.iterdir() if f.name != ".gitkeep")
        if d.name not in tags:
            if files:
                out.append(f"posts/{d.name}: not one of this repo's slugs ({', '.join(sorted(tags))})")
            continue
        for f in files:
            where = f"posts/{d.name}/{f.name}"
            if not FILE_RE.match(f.name):
                out.append(f"{where}: file name is not YYYY-MM-DD.md")
                continue
            try:
                meta, body = read_post(f)
            except PostError as exc:
                out.append(f"{where}: {exc}")
                continue
            missing = [k for k in REQUIRED if not meta.get(k)]
            if missing:
                out.append(f"{where}: front matter is missing {', '.join(missing)}")
                continue
            if meta["slug"] != d.name:
                out.append(f"{where}: slug {meta['slug']!r} is not the folder name")
            if meta["topic"] != tags[d.name]:
                out.append(f"{where}: topic {meta['topic']!r} is not the Buttondown tag {tags[d.name]!r}")
            if meta["week"] != f.stem:
                out.append(f"{where}: week {meta['week']} is not the file name")
            try:
                week = dt.date.fromisoformat(meta["week"])
                if d.name in monthly and week.day != 1:
                    out.append(f"{where}: week {week} is not the first of a month (monthly topic)")
                elif d.name not in monthly and week.weekday() != 0:
                    out.append(f"{where}: week {week} is not a Monday")
            except ValueError:
                out.append(f"{where}: week is not a date: {meta['week']!r}")
            try:
                t = dt.datetime.fromisoformat(meta["sent_at"].replace("Z", "+00:00"))
                if t.tzinfo is None:
                    out.append(f"{where}: sent_at has no time zone")
            except ValueError:
                out.append(f"{where}: sent_at is not an ISO timestamp: {meta['sent_at']!r}")
            if meta["subject"].strip().lower().startswith("[example]"):
                out.append(f"{where}: subject starts with [Example]")
            if meta.get("example", "false").strip().lower() not in ("true", "false"):
                out.append(f"{where}: example must be true or false")
            if not body.strip():
                out.append(f"{where}: body is empty")
    return out


# ---------- footer ----------

def footer_problems(body: str, how_url: str, repo_url: str, claude: bool) -> list[str]:
    """The email's last line is the one-line footer, and Claude is named nowhere else."""
    lines = body.rstrip("\n").split("\n")
    want = footer_line(how_url, repo_url, claude)
    out = []
    if lines[-1] != want:
        out.append(f"last line is not the footer: {lines[-1]!r} (want {want!r})")
    elsewhere = [ln for ln in lines[:-1] if "Claude" in ln]
    if elsewhere:
        out.append(f"Claude is named outside the footer: {elsewhere[0][:80]!r}")
    if not claude and "Claude" in lines[-1]:
        out.append("a code-only email's footer names Claude")
    return out


# ---------- lists ----------

LIST_ITEM = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])[ \t]+\S")
HRULE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")
HEADING = re.compile(r"^\s{0,3}#{1,6}(\s|$)")


def list_problems(body: str) -> list[str]:
    """Every Markdown list starts after a blank line (or a heading, or another list item). Buttondown's renderer
    (Python-Markdown) folds a list that sits directly under a paragraph line, e.g. an italic sub-heading, into
    that paragraph: "- A v. B - C v. D ...". Checked against Python-Markdown 3.10: a list right after a "## heading"
    line renders as a list, and a heading glued to text above or below renders as a heading, so those are fine.
    Flagged: a list item ("- ", "* ", "+ ", "1. ") whose previous line is non-blank, not a heading, not a list item,
    and not an indented continuation of a list item. Fenced code blocks are ignored."""
    out = []
    prev = ""            # previous line outside code fences, "" for blank
    in_list = False      # the last non-blank line belongs to a list item
    fence = None
    for n, line in enumerate(body.split("\n"), 1):
        f = FENCE.match(line)
        if fence:
            if f and f.group(1) == fence:
                fence, prev, in_list = None, "", False
            continue
        if f:
            fence = f.group(1)
            continue
        if not line.strip():
            prev = ""
            continue
        if LIST_ITEM.match(line) and not HRULE.match(line):
            if prev and not in_list and not HEADING.match(prev):
                out.append(f"line {n}: list item directly under text, with no blank line between: "
                           f"{prev.strip()[:60]!r} then {line.strip()[:60]!r}")
            in_list = True
        elif in_list and line[:1] in (" ", "\t"):
            pass         # indented continuation of the list item
        else:
            in_list = False
        prev = line
    return out
