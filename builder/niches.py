"""The niches Bid Ben covers: one file each in niches/<name>.yaml.

A niche is one kind of firm (cleaning and grounds firms, say), the trades it covers, and its own Monday issue. Adding
a niche means adding one file: nothing else in the builder names a trade or a niche. niches/cleaning-grounds.yaml
explains the layout.

The files are YAML, but only the plain part of it that those files use, read by read_yaml() below. That keeps the
builder on the standard library: the daily job installs nothing, so nothing it depends on can fail to install on a
Monday morning. A file this reader can't follow is reported by name and line, and the tests check every file in the
repository, so a mistake is caught before a build.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "niches"
SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


class NicheError(ValueError):
    """A niche file that can't be used, with where and why."""


# ---- reading the files ---------------------------------------------------------------------

def _strip_comment(line: str) -> str:
    """Drop a trailing '# comment', leaving a '#' inside quotes alone."""
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line.rstrip()


def _scalar(text: str, where: str):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] == "'":
        return text[1:-1].replace("''", "'")
    if len(text) >= 2 and text[0] == text[-1] == '"':
        if "\\" in text:
            raise NicheError(f"{where}: use 'single quotes' for text with a backslash in it")
        return text[1:-1]
    if text[:1] in "'\"":
        raise NicheError(f"{where}: a quote is opened but not closed")
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        return [_scalar(part, where) for part in _split_commas(inner, where)] if inner else []
    if text[:1] in "[{&*!|>%@`":
        raise NicheError(f"{where}: that part of YAML isn't supported here; keep to key: value and '- ' lists")
    if text in ("true", "True"):
        return True
    if text in ("false", "False"):
        return False
    if text in ("", "~", "null"):
        return None
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"-?\d+\.\d+", text):
        return float(text)
    return text


def _split_commas(text: str, where: str) -> list[str]:
    parts, cur, quote = [], "", ""
    for ch in text:
        if quote:
            cur += ch
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote, cur = ch, cur + ch
        elif ch == ",":
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    if quote:
        raise NicheError(f"{where}: a quote is opened but not closed")
    return parts + [cur]


def read_yaml(text: str, name: str = "niche file"):
    """Read the plain YAML the niche files use: nested `key: value`, `- ` lists of plain values, [a, b] lists on
    one line, 'quoted' and "quoted" text, `>` folded paragraphs, and # comments. Anything fancier is an error."""
    lines = []          # (indent, content, line number), comments and blank lines gone
    for no, raw in enumerate(text.splitlines(), 1):
        if "\t" in raw[:len(raw) - len(raw.lstrip())]:
            raise NicheError(f"{name}, line {no}: indent with spaces, not tabs")
        content = _strip_comment(raw)
        if content.strip():
            lines.append((len(content) - len(content.lstrip()), content.strip(), no))

    def block(i: int, indent: int):
        """The mapping or list that starts at line i with this indent. Returns (value, next line)."""
        if lines[i][1].startswith("- ") or lines[i][1] == "-":
            out = []
            while i < len(lines) and lines[i][0] == indent and (lines[i][1].startswith("- ") or lines[i][1] == "-"):
                where = f"{name}, line {lines[i][2]}"
                item = lines[i][1][1:].strip()
                if re.match(r"[A-Za-z_][\w-]*:(\s|$)", item) and not item.startswith(("'", '"')):
                    raise NicheError(f"{where}: lists of plain values only (quote it if it's text with a colon)")
                out.append(_scalar(item, where))
                i += 1
            if i < len(lines) and lines[i][0] > indent:
                raise NicheError(f"{name}, line {lines[i][2]}: unexpected indent")
            return out, i
        out = {}
        while i < len(lines) and lines[i][0] == indent:
            _, content, no = lines[i]
            where = f"{name}, line {no}"
            m = re.match(r"([A-Za-z_][\w-]*):(?:\s+(.*))?$", content)
            if not m:
                raise NicheError(f"{where}: expected `key: value`")
            key, rest = m.group(1), (m.group(2) or "").strip()
            if key in out:
                raise NicheError(f"{where}: `{key}` is there twice")
            i += 1
            if rest in (">", ">-"):
                words = []
                while i < len(lines) and lines[i][0] > indent:
                    words.append(lines[i][1])
                    i += 1
                out[key] = " ".join(words)
            elif rest:
                out[key] = _scalar(rest, where)
            elif i < len(lines) and (lines[i][0] > indent or (lines[i][0] == indent and lines[i][1].startswith("- "))):
                out[key], i = block(i, lines[i][0])
            else:
                out[key] = None
        if i < len(lines) and lines[i][0] > indent:
            raise NicheError(f"{name}, line {lines[i][2]}: unexpected indent")
        return out, i

    if not lines:
        return {}
    value, i = block(0, lines[0][0])
    if i < len(lines):
        raise NicheError(f"{name}, line {lines[i][2]}: unexpected indent")
    return value


# ---- a niche ---------------------------------------------------------------------------------

def _pattern(value, where: str) -> str:
    """A list of patterns (any one matching is enough), or one pattern, as a single regular expression."""
    if value is None:
        return ""
    parts = value if isinstance(value, list) else [value]
    if not all(isinstance(p, str) and p for p in parts):
        raise NicheError(f"{where}: needs to be text, or a list of text")
    rx = "|".join(parts)
    try:
        re.compile(rx)
    except re.error as e:
        raise NicheError(f"{where}: not a valid pattern ({e})") from None
    return rx


def _codes(value, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise NicheError(f"{where}: needs to be a list of CPV codes")
    codes = tuple(str(c) for c in value)
    if not all(re.fullmatch(r"\d{2,8}", c) for c in codes):
        raise NicheError(f"{where}: CPV codes are 2 to 8 digits, in quotes")
    return codes


def from_text(slug: str, text: str, name: str = "") -> dict:
    name = name or f"niches/{slug}.yaml"
    if not SLUG.fullmatch(slug) or not slug[0].isalpha():      # a letter first, so it can't look like an issue's date
        raise NicheError(f"{name}: name the file in lower case with hyphens, starting with a letter, like "
                         "cleaning-grounds.yaml")
    raw = read_yaml(text, name)
    if not isinstance(raw, dict) or not isinstance(raw.get("trades"), dict) or not raw["trades"]:
        raise NicheError(f"{name}: needs a `trades:` section with at least one trade")
    if not raw.get("name"):
        raise NicheError(f"{name}: needs a `name:`")
    trades = {}
    for t_slug, t in raw["trades"].items():
        where = f"{name}, trade {t_slug}"
        if not SLUG.fullmatch(t_slug):
            raise NicheError(f"{where}: trade names are lower case with hyphens")
        if not isinstance(t, dict) or not t.get("name"):
            raise NicheError(f"{where}: needs a `name:`")
        title = _pattern(t.get("title"), where + ", title")
        cpv = _codes(t.get("cpv"), where + ", cpv")
        if not title and not cpv:
            raise NicheError(f"{where}: needs `title:` patterns or `cpv:` codes, or nothing will ever match it")
        trades[t_slug] = {
            "name": str(t["name"]), "noun": str(t.get("noun") or str(t["name"]).lower()),
            "blurb": str(t.get("blurb") or ""), "cpv": cpv, "not_cpv": _codes(t.get("not_cpv"), where + ", not_cpv"),
            "title": title, "not_title": _pattern(t.get("not_title"), where + ", not_title"),
            "leave_to_others": _pattern(t.get("leave_to_others"), where + ", leave_to_others"),
            "niche": slug,
        }
    noun = str(raw.get("noun") or raw["name"]).strip()
    return {"slug": slug, "name": str(raw["name"]).strip(), "label": str(raw.get("label") or raw["name"]).strip(),
            "noun": noun, "summary": str(raw.get("summary") or noun).strip(),
            "subscriber": str(raw.get("subscriber") or "").strip(), "default": raw.get("default") is True,
            "trades": trades}


def load_all(folder: Path | None = None) -> dict[str, dict]:
    """Every niche, the default one first, then by file name. Raises NicheError if any file can't be used."""
    folder = folder or FOLDER
    found = [from_text(p.stem, p.read_text(encoding="utf-8"), f"niches/{p.name}") for p in sorted(folder.glob("*.yaml"))]
    if not found:
        raise NicheError(f"No niche files in {folder}: the builder needs at least one niches/<name>.yaml")
    defaults = [n for n in found if n["default"]]
    if len(defaults) > 1:
        raise NicheError("Only one niche can have `default: true`: " + ", ".join(n["slug"] for n in defaults))
    if not defaults:
        found[0]["default"] = True
    found.sort(key=lambda n: (not n["default"], n["slug"]))
    seen: dict[str, str] = {}
    for n in found:
        for t in n["trades"]:
            if t in seen:
                raise NicheError(f"The trade `{t}` is in both niches/{seen[t]}.yaml and niches/{n['slug']}.yaml. "
                                 "A trade belongs to one niche.")
            seen[t] = n["slug"]
    return {n["slug"]: n for n in found}


NICHES = load_all()
DEFAULT = next(iter(NICHES))


def of_trades(trades: list[str]) -> list[str]:
    """The niches a notice belongs to, from its trades."""
    return [slug for slug, n in NICHES.items() if any(t in n["trades"] for t in trades)]
