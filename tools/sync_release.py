"""Render bilingual release notes from docs/releases.json. Offline, check-only by default."""
import argparse
import json
import re
from datetime import date
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "https://github.com/taosaya96/NetEase_WildFire_ReBuild"
BOARD = "https://github.com/taosaya96/wildFireIssuesBoard"
SITE = "https://taosaya96.github.io/wildFireIssuesBoard/"
BEGIN, END = "<!-- release:start -->", "<!-- release:end -->"


def validate(data):
    def pair(text):
        for lang in ("zh", "en"):
            value = text.get(lang) if isinstance(text, dict) else None
            if not isinstance(value, str) or not value.strip() or re.search(r"[\r\n<>]", value):
                raise ValueError(f"Expected one line of plain text for {lang}")

    def entries(items):
        for item in items:
            if not isinstance(item.get("site", False), bool):
                raise ValueError("site must be true or false")
            if not re.fullmatch(r"[0-9a-f]{40}", item["commit"]):
                raise ValueError("Use a full, lowercase commit ID")
            pair(item["title"])
            pair(item["body"])

    if not data["releases"] or not data["policy"]:
        raise ValueError("A release and maintenance rules are required")
    entries(data["unreleased"])
    for rule in data["policy"]:
        pair(rule)
    previous = None
    for row in data["releases"]:
        if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", row["version"]):
            raise ValueError("Use MAJOR.MINOR.PATCH without a v prefix")
        version = tuple(map(int, row["version"].split(".")))
        day = date.fromisoformat(row["date"])
        if day.isoformat() != row["date"] or not row["changes"]:
            raise ValueError("A release needs a YYYY-MM-DD date and at least one change")
        if previous and (version >= previous[0] or day > previous[1]):
            raise ValueError("List distinct releases newest first by version and date")
        previous = version, day
        for key in ("stage", "summary", "pending"):
            pair(row[key])
        entries(row["changes"])


def render(data, lang, web):
    """Return Markdown, a static page and the two homepage excerpts."""
    en = lang == "en"
    suffix, other = (".en", "") if en else ("", ".en")
    def pick(zh, english):
        return english if en else zh

    title = pick("更新日志", "Changelog")
    rules = pick("版本维护规则", "Version policy")
    pending = pick("待验收", "Outstanding checks")
    upcoming = pick("未发布", "Unreleased")
    back = pick("项目首页", "Project home")
    alternate = pick("English", "简体中文")
    page = pick("index.html", "en.html")
    target = ("../" if web else "") + page
    file = f"changelog{suffix}.html"
    current = data["releases"][0]
    tag = "v" + current["version"]
    heading = f'{tag} · {current["stage"][lang]}'
    summary = current["summary"][lang]
    log_md = f"CHANGELOG{suffix}.md"
    excerpt = (f'**{pick("当前版本", "Current version")} `{tag}` · {current["stage"][lang]} · {current["date"]}**'
               f'　·　**[{title}]({log_md})**　·　[{rules}]({log_md}#{rules.lower().replace(" ", "-")})\n\n{summary}')
    strip = f'''<aside class="release-strip" aria-label="{pick("当前版本", "Current version")}">
<div class="wrap"><strong>{escape(heading)}</strong><p>{escape(summary)}</p>
<a href="{'docs/' if web else ''}{file}">{title} <span aria-hidden="true">→</span></a></div>
</aside>'''
    md = [f"# {title} · WildFire Rebuild",
          f'[{back}](README{suffix if not web else ""}.md) · [{alternate}](CHANGELOG{other}.md) · '
          f'[{pick("项目网站", "Website")}]({SITE}{page if en else ""}) · [{rules}](#{rules.lower().replace(" ", "-")})']
    html = [f'''<!doctype html>
<html lang="{pick("zh-CN", "en")}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · WildFire Rebuild</title>
<link rel="canonical" href="{SITE}docs/{file}">
<link rel="alternate" hreflang="{pick("en", "zh-CN")}" href="changelog{other}.html">
<link rel="icon" href="mark.svg" type="image/svg+xml">
<link rel="stylesheet" href="site.css">
<link rel="stylesheet" href="releases.css">
</head>
<body>
<header id="top"><div class="wrap bar">
<a class="brand" href="{target}"><img src="mark.svg" alt="" width="42" height="29"> WILDFIRE <span>REBUILD</span></a>
<a class="manual lang" href="changelog{other}.html" hreflang="{pick("en", "zh-CN")}">{alternate} ⇄</a>
</div></header>
<main class="wrap release-log">
<div class="release-nav"><a href="{target}">← {back}</a><a href="#policy">{rules} ↓</a></div>
<h1>{title}</h1>''']

    def changes(items):
        bullets = []
        html.append('<ul class="change-list">')
        for item in items:
            label, detail = item["title"][lang], item["body"][lang]
            sha = item["commit"]
            url = f'{BOARD if item.get("site") else PROJECT}/commit/{sha}'
            bullets.append(f'- **{label}**　{detail} [`{sha[:7]}`]({url})')
            html.append(f'<li><div><h3>{escape(label)}</h3><a href="{url}">{sha[:7]} ↗</a></div>'
                        f'<p>{escape(detail)}</p></li>')
        html.append("</ul>")
        md.append("\n".join(bullets))

    md.append(f"## {upcoming}")
    if data["unreleased"]:
        html.append(f'<section id="unreleased"><h2>{upcoming}</h2>')
        changes(data["unreleased"])
        html.append("</section>")
    else:
        md.append(pick("暂无待发布的变更。", "No changes awaiting release."))
    for row in data["releases"]:
        version = "v" + row["version"]
        stage, day = row["stage"][lang], row["date"]
        brief, todo = row["summary"][lang], row["pending"][lang]
        source = f"{PROJECT}/tree/{version}"
        browse = pick("查看此版本源码", "Browse source")
        md.extend([f"## {version} · {stage} · {day}", brief + f" [{browse}]({source})"])
        html.append(f'''<section id="{version}">
<div class="release-title"><h2><a href="{source}" title="{browse}">{version}</a></h2><strong>{escape(stage)}</strong><time datetime="{day}">{day}</time></div>
<p class="release-summary">{escape(brief)}</p>''')
        changes(row["changes"])
        md.append(f"> **{pending}**　{todo}")
        html.append(f'<p class="release-pending"><strong>{pending}</strong>　{escape(todo)}</p></section>')
    md.extend([f"## {rules}", "\n".join(f"{i}. {rule[lang]}" for i, rule in enumerate(data["policy"], 1))])
    html.append(f'<section id="policy"><h2>{rules}</h2><ol>')
    html.extend(f'<li>{escape(rule[lang])}</li>' for rule in data["policy"])
    guide = pick("维护步骤", "Maintainer guide")
    manual = PROJECT + "/blob/main/CONTRIBUTING.md#release-workflow"
    md.append(f"[{guide}]({manual})")
    html.append(f'''</ol><a href="{manual}">{guide} ↗</a></section>
<div class="release-nav"><a href="{target}">← {back}</a><a href="#top">{pick("回到顶部", "Top")} ↑</a></div>
</main>
</body>
</html>''')
    return log_md, "\n\n".join(md) + "\n", file, "\n".join(html) + "\n", excerpt, strip


def insert(path, content):
    text = path.read_text("utf8")
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(BEGIN) >= text.index(END):
        raise ValueError(f"Expected one release block in {path}")
    return text.partition(BEGIN)[0] + BEGIN + "\n" + content + "\n" + END + text.partition(END)[2]


def outputs(root, data, web):
    docs = root / "docs"
    yield root / "VERSION", data["releases"][0]["version"] + "\n"
    if web:
        yield docs / "releases.css", (ROOT / "docs/releases.css").read_text("utf8")
    for lang, name in (("zh", "index.html"), ("en", "en.html")):
        log, markdown, file, html, excerpt, strip = render(data, lang, web)
        yield root / log, markdown
        yield docs / file, html
        home = (root if web else docs) / name
        yield home, insert(home, strip)
        if not web or lang == "zh":
            readme = root / ("README.md" if lang == "zh" else "README.en.md")
            yield readme, insert(readme, excerpt)


def sync(site=None, write=False):
    data = json.loads((ROOT / "docs/releases.json").read_text("utf8"))
    validate(data)
    files = dict(outputs(ROOT, data, False))
    if site is not None:
        site = site.resolve()
        if site == ROOT or not (site / "issues_board.md").is_file() or not (site / "classic.html").is_file():
            raise ValueError("--site requires the separate wildFireIssuesBoard checkout")
        files.update(outputs(site, data, True))
    stale = [p for p, text in files.items() if not p.is_file() or p.read_text("utf8") != text]
    if stale and not write:
        raise ValueError("Outdated release files: " + ", ".join(p.name for p in stale))
    for p in stale:
        p.write_text(files[p], encoding="utf8", newline="\n")
    print(f'Release v{data["releases"][0]["version"]}: {len(files)} files checked, {len(stale)} updated')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", type=Path, help="Also sync the separate wildFireIssuesBoard checkout")
    parser.add_argument("--write", action="store_true", help="Refresh generated files and marked homepage blocks")
    args = parser.parse_args()
    sync(args.site, args.write)
