"""Finds claims in resume text that the profile doesn't back up: disguised text, numbers in any spelling,
names, and big claims such as seniority or awards. Used by the truth guard in tailor.py."""

from __future__ import annotations

import re
import unicodedata

from . import skills as sk

_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                     "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_UNITS |= {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_SCALES = {"dozen": 12, "hundred": 100, "k": 1e3, "thousand": 1e3, "lakh": 1e5, "lakhs": 1e5, "m": 1e6, "mn": 1e6,
           "million": 1e6, "crore": 1e7, "crores": 1e7, "bn": 1e9, "billion": 1e9}
_NUM = re.compile(r"\d+(?:\.\d+)?|[a-z]+")

# Words that claim status, reward, scale or time. Fine when the profile says them, never otherwise.
_CLAIMS = set("""senior lead led leader head chief director manager managed principal president vp cto ceo founder
cofounder founded expert former formerly previously ex interned employed hired consultant award awarded winner won
winning medal medallist medalist champion finalist prize gold silver bronze scholarship fellowship patent published
publication certified honored national international worldwide global phd doctorate doctoral masters mba revenue sales
profit funding funded venture paying paid customer client enterprise adopted industry years decade doubled tripled
quadrupled half halved hundreds thousands millions dozens countless""".split())
_FILLER = set("""a an the and or of to in on for with by at from as is are was were be been i my me we our it its this
that these those who which than then so more over under into using via also while after before during about""".split())


def clean(text: str) -> str:
    """What a reader sees: compatibility forms folded, invisible characters gone, s-p-a-c-e-d words joined."""
    text = "".join(ch for ch in unicodedata.normalize("NFKC", text) if unicodedata.category(ch) != "Cf")
    return re.sub(r"\b(?:[A-Za-z][ .\-_]){4,}[A-Za-z]\b", lambda m: re.sub(r"[ .\-_]", "", m.group()), text)


def disguised(text: str) -> str | None:
    if any(unicodedata.category(b) == "Cf" and (a.isascii() and a.isalnum() or c.isascii() and c.isalnum())
           for a, b, c in zip(" " + text, text, text[1:] + " ")):
        return "has invisible characters inside words"
    for word in re.findall(r"[^\W\d_]+", text):
        scripts = {unicodedata.name(ch, "?").split()[0] for ch in word}
        if "LATIN" in scripts and scripts & {"CYRILLIC", "GREEK"}:
            return f"mixes alphabets inside '{word}'"
    return None


def numbers(text: str) -> set[float]:
    """Every number as a value, so '300k', 'three lakh' and '300 thousand' can't pass as 300."""
    out: set[float] = set()
    current: float | None = None
    spelled_one = False
    prev_end = 0
    low = clean(text).lower().replace(",", "")

    def flush():
        nonlocal current, spelled_one
        if current is not None and not spelled_one:
            out.add(current)
        current, spelled_one = None, False

    for m in _NUM.finditer(low):
        w, joined = m.group(), not low[prev_end:m.start()].strip(" -")
        if w[0].isdigit():
            flush()
            current = float(w)
        elif w in _UNITS:
            if current is not None and joined and current >= 20 and _UNITS[w] < 10:
                current += _UNITS[w]
            else:
                flush()
                current, spelled_one = float(_UNITS[w]), w == "one"
        elif w in _SCALES and (len(w) > 2 or (current is not None and m.start() == prev_end)):
            current, spelled_one = (current if current is not None and joined else 1) * _SCALES[w], False
        else:
            flush()
        prev_end = m.end()
    flush()
    return out


def _stem(w: str) -> str:
    w = w.lower().strip(".'-")
    w = re.sub(r"'s$", "", w)
    return re.sub(r"(?:ing|ed|es|s|er)$", "", w) if len(w) > 4 else w


def _words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z][A-Za-z0-9+#'.]*", clean(text).replace("-", " "))


def stems(text: str) -> set[str]:
    return {_stem(w) for w in _words(text) if w.lower() not in _FILLER} | {str(n) for n in numbers(text)}


_CLAIM_STEMS = {_stem(w) for w in _CLAIMS}


def unsupported(text: str, source: str, skills: set[str]) -> list[str]:
    """Problems with `text` given the only text allowed to back it up."""
    problems = []
    hidden = disguised(text)
    if hidden:
        problems.append(f"{hidden}; retype it in plain letters")
    shown = clean(text)
    known = stems(source) | {s for skill in skills for s in stems(skill)}
    new = sorted(n for n in numbers(shown) - numbers(source))
    if new:
        problems.append(f"numbers {[f'{n:g}' for n in new]} don't appear in the profile text behind this")
    claims = sorted({w.lower() for w in _words(shown) if _stem(w) in _CLAIM_STEMS and _stem(w) not in known})
    if claims:
        problems.append(f"claims {claims} that the profile doesn't make")
    if any(w.islower() and w not in _FILLER for w in _words(shown)):  # a Title Case Line says nothing about names
        names = [w for s in re.split(r"[.!?]\s+", shown) for w in _words(s)[1:]
                 if w[0].isupper() and w != "I" and _stem(w) not in known and sk.canonical(w) not in skills]
        if names:
            problems.append(f"names {sorted(set(names))}, which the profile doesn't mention")
    return problems


def traces_to(text: str, sources: list[str]) -> bool:
    """True if one source line backs most of the text."""
    mine = stems(text)
    return any(len(mine & stems(s)) >= 0.6 * len(mine) for s in sources)
