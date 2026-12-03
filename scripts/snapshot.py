"""A tab's saved page: the text of the last read_page and the refs parsed from it.

A snapshot is an indented tree of `role "name" [ref_N]` lines, where indentation is nesting. Each tab is saved as two
files, `tab_<key>.txt` (the raw text) and `tab_<key>.refs.json` (the refs: a flat ref -> {role, name, attrs, line}
map with no depth). `Snapshot` holds both and answers the enclosure questions the guard asks ("is this button inside
a cookie dialog?", "which field sits beside it?") from the text, so no caller re-walks lines by hand.

Import direction: lexicon, workspace -> aa_lib -> snapshot -> hooks, ledger. aa_lib reaches this module only by an
import inside a function. The guard loads it through hooks.load_modules(), never at import time.

A partial read appends to the saved text, so one ref can stand in it more than once. The readers below differ on
purpose in which copy they take; each says so:
  first copy:   context_names, ancestor_names, field_beside, consent_offers_nothing_else
  richest copy: subtree_names
  last copy:    listbox_suggestion
Two indent rules also stand side by side, and neither is a slip: `_indent` (aa_lib) counts spaces only, `_depth`
counts any whitespace. Each reader keeps the rule it always had."""

from __future__ import annotations

import hashlib
import re
from functools import cached_property
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

import aa_lib as L
import lexicon as X

CODE_FIELD_RE = re.compile(r"^\s*(textbox|spinbutton|heading)\b")
_BRACKETED_RE = re.compile(r"\[([^\[\]]*)\]")


def _depth(line: str) -> int:
    return len(line) - len(line.lstrip())  # any whitespace; `L._indent` counts spaces only


def parse_refs(text: str) -> dict[str, dict]:
    """Map ref -> {role, name, attrs, line} for every element line of a read_page result."""
    refs: dict[str, dict] = {}
    for raw in text.splitlines():
        match = L.ELEMENT_RE.match(raw.rstrip())
        if not match:
            continue
        attrs = {k: L._unescape(v) for k, v in L.ATTR_RE.findall(match.group("attrs") or "")}
        role = match.group("role").lower()
        raw_name = match.group("name") or ""
        name, value = L._label(role, L._name(raw_name))
        # the marks that were stripped, not the first one: MARKS_RE takes them in any order, and a flag read off
        # the start alone would be dropped from "[hidden] [icon] Add" -- a guess arriving as a name the site wrote,
        # the one direction that fails open. ("[hidden] " is written first of all the field marks, so it may ask
        # the start; a pressable control never gets a field mark at all, see bridge.js markFields.)
        found = L.MARKS_RE.match(L._unescape(raw_name))
        marks = found.group(0) if found else ""
        refs[match.group("ref")] = {"role": role, "name": name, "attrs": attrs, "line": raw.strip()[:400]}
        if raw_name.startswith("[hidden]"):
            refs[match.group("ref")]["hidden"] = True  # the extension saw no person could see this field
        if "[icon]" in marks or "[text]" in marks:
            refs[match.group("ref")]["icon"] = True  # a name the extension wrote: evidence, never an allow
        if "[text]" in marks:
            refs[match.group("ref")]["child"] = True  # from child text: refused like a name the site wrote
        if value is not None:
            refs[match.group("ref")]["value"] = value
        if name.startswith("[AA "):
            refs[match.group("ref")]["marker"] = True  # a marker of the helper extension: no control of the page
    return refs


def question_labels(text: str) -> dict[str, str]:
    """ref -> question text of the fields in an "all" read: the label line right above the field
    (`label [ref]` with a child `generic "Question"`, or `label "Question" [ref]`). The label of a group of radio
    buttons or checkboxes holds until the status line after them; a label that repeats the previous field's own name
    (the "Yes" after a checkbox) is no question."""
    out: dict[str, str] = {}
    lines = text.splitlines()
    pending, used, last = "", False, ""
    for i, raw in enumerate(lines):
        match = L.ELEMENT_RE.match(raw.rstrip())
        if not match:
            continue
        role, ref = match.group("role").lower(), match.group("ref")
        name = L._label(role, L._name(match.group("name") or ""))[0]
        if role == "label":
            indent = len(match.group("indent"))
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            text_ = name or (line_name(nxt) if len(nxt) - len(nxt.lstrip()) > indent else "")
            if text_ and last != text_ and not last.startswith(text_ + ","):
                pending, used = text_, False
        elif role == "status":
            if used:
                pending = ""
        elif role in L.TYPE_ROLES or role in L.TICK_ROLES:
            if pending:
                out[ref], used = pending, True
                if role in L.TYPE_ROLES:
                    pending = ""
            last = name.rsplit(" / ", 1)[-1] if role in L.TICK_ROLES else name  # a radio reads "Question / Option"
    return out


def line_name(line: str) -> str:
    """The quoted name of a read_page line, or ''."""
    match = L.ELEMENT_RE.match(line.rstrip())
    if match:
        return L._label(match.group("role").lower(), L._name(match.group("name") or ""))[0]
    quoted = re.match(r'^\s*[A-Za-z][\w-]*\s+"((?:[^"\\]|\\.)*)"', line)
    return L._name(quoted.group(1)) if quoted else ""


def page_url(text: str, tab: Any) -> Optional[str]:
    """URL of `tab` as the Tab Context block of a tool result reports it."""
    _executed, tabs = L.tab_context(text)
    try:
        entry = tabs.get(int(tab))
    except (TypeError, ValueError):
        return None
    return entry["url"] if entry else None


def page_fingerprint(snapshot_text: str, url: str) -> str:
    """sha1 of the host and path, the names of its fields, and the names of its headings: a page the worker has not
    seen yet. Two reads of the same form give the same fingerprint, so a re-read is not progress."""
    parts = urlsplit(url or "")
    host_path = (parts.hostname or "") + (parts.path or "")
    refs = parse_refs(snapshot_text)
    fields = sorted(
        {
            item["name"]
            for item in refs.values()
            if item.get("role") in (L.TYPE_ROLES | L.TICK_ROLES) and item.get("name")
        }
    )
    headings = sorted({item["name"] for item in refs.values() if item.get("role") == "heading" and item.get("name")})
    blob = host_path + "\0" + "\0".join(fields) + "\0" + "\0".join(headings)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def snapshot_path(run_dir: Path, tab: Any) -> Path:
    return L.snap_dir(run_dir) / f"tab_{L.tab_key(tab)}.txt"


def snapshot_text(run_dir: Path, tab: Any) -> str:
    path = snapshot_path(run_dir, tab)
    return path.read_text(encoding="utf-8") if path.exists() else ""


def snapshot_refs(run_dir: Path, tab: Any) -> dict:
    return L.read_json(L.refs_path(run_dir, tab), {})


class Snapshot:
    """The saved page of one tab: `text`, its `lines`, and `refs` (ref -> item, no depth).

    `refs` defaults to the refs parsed from `text`. The enclosure readers take a ref and look it up in `lines`."""

    def __init__(self, text: str | Callable[[], str], refs: Optional[dict] = None):
        # `text` may be a reader: `load` hands one over so that a caller that wants the refs alone never touches the
        # text file (a click on an unknown ref is refused on the refs, whatever state the text file is in)
        self._source, self._given = text, refs

    @cached_property
    def text(self) -> str:
        return self._source() if callable(self._source) else self._source

    @cached_property
    def refs(self) -> dict:
        return parse_refs(self.text) if self._given is None else self._given

    @cached_property
    def lines(self) -> list[str]:
        return self.text.splitlines()

    @cached_property
    def _seen(self) -> dict[str, list[int]]:
        """ref -> every line index that holds `[ref]` anywhere in the line (a name can quote one), in order."""
        seen: dict[str, list[int]] = {}
        for i, line in enumerate(self.lines):
            for ref in dict.fromkeys(_BRACKETED_RE.findall(line)):
                seen.setdefault(ref, []).append(i)
        return seen

    @cached_property
    def _written(self) -> dict[str, list[int]]:
        """ref -> every line index that is an element line of that ref, in order."""
        written: dict[str, list[int]] = {}
        for i, line in enumerate(self.lines):
            match = L.ELEMENT_RE.match(line.rstrip())
            if match:
                written.setdefault(match.group("ref"), []).append(i)
        return written

    def _first(self, ref: str) -> Optional[int]:
        found = self._seen.get(ref)
        return found[0] if found else None

    def context_names(self, ref: str, span: int = 2) -> str:
        """Names on the line of `ref`, on its parent line, and on `span` lines above and below it.

        read_page puts a label next to its box (Bootstrap) or as the parent of its box (httpbin),
        so these lines carry the label text of a checkbox or a radio button."""
        lines = self.lines
        index = self._first(ref)
        if index is None:
            return ""
        picked = set(range(max(0, index - span), min(len(lines), index + span + 1)))
        indent = _depth(lines[index])
        for j in range(index - 1, -1, -1):
            line = lines[j]
            if line.strip() and _depth(line) < indent:
                picked.add(j)
                break
        names = []
        for j in sorted(picked):
            match = L.ELEMENT_RE.match(lines[j].rstrip())
            if match and match.group("name"):
                names.append(L._label(match.group("role").lower(), L._name(match.group("name")))[0])
            else:
                quoted = re.match(r'^\s*[A-Za-z][\w-]*\s+"((?:[^"\\]|\\.)*)"', lines[j])
                if quoted:
                    names.append(L._name(quoted.group(1)))
        return " | ".join(names)

    def ancestor_names(self, ref: str, sep: str = " ") -> str:
        """The names of the lines that enclose `ref`: every line above it with a smaller indent, outermost first.

        A dialog gives its children their meaning ("Manage your data" over a "Confirm choices" button), while the
        lines beside a ref belong to other controls, so a test about the dialog a control sits in uses this, not the
        lines around it.

        `sep`: the word rules scan the result as one text and want the default space. A reader that has to tell the
        directly enclosing container from the ones further out passes a separator ("Application form | Resume"),
        because the last name is the only one that encloses the ref itself."""
        lines = self.lines
        index = self._first(ref)
        if index is None:
            return ""
        indent = _depth(lines[index])
        names = []
        for j in range(index - 1, -1, -1):
            line = lines[j]
            if not line.strip():
                continue
            level = _depth(line)
            if level < indent:
                indent = level
                name = line_name(line)
                if name:
                    names.append(name)
                if indent == 0:
                    break
        return sep.join(reversed(names))

    def field_beside(self, ref: str, span: int = 2) -> Optional[str]:
        """The name (or role) of a form field in the same container as `ref`, or None.

        The container is the nearest line that encloses `ref`, with everything under it. A page with no structure at
        all has none -- in `filter=interactive` plain div nesting is flattened, so a repeatable entry arrives as a
        flat list -- and there the `span` lines above and below stand in for it.

        The delete rule asks this: a field in the same container means the control removes an answer of the
        candidate, which the model must not be left to weigh up from a window of lines that cannot express
        containment."""
        lines = self.lines
        index = self._first(ref)
        if index is None:
            return None
        parent = next(
            (j for j in range(index - 1, -1, -1) if lines[j].strip() and L._indent(lines[j]) < L._indent(lines[index])),
            None,
        )
        if parent is None:
            picked = range(max(0, index - span), min(len(lines), index + span + 1))
        else:
            end = next(
                (
                    j
                    for j in range(parent + 1, len(lines))
                    if lines[j].strip() and L._indent(lines[j]) <= L._indent(lines[parent])
                ),
                len(lines),
            )
            picked = range(parent + 1, end)
        for j in picked:
            match = L.ELEMENT_RE.match(lines[j].rstrip())
            if j != index and match and match.group("role").lower() in L.FIELD_ROLES:
                return line_name(lines[j]) or match.group("role").lower()
        return None

    def widget_ancestor(self, ref: str) -> Optional[str]:
        """The name of the nearest picker, list or menu that encloses `ref` (its role when it has no name), or None.

        A control inside a listbox, menu, tree or grid closes that widget and sends no form: a date picker's "Done",
        a multi-select's "Apply". The word rules ask this before they refuse a final word. `dialog` is
        deliberately not a widget role: the real Submit of an Easy Apply dialog, and of every modal application
        form, sits inside one."""
        lines = self.lines
        index = self._first(ref)
        if index is None:
            return None
        indent = _depth(lines[index])
        for j in range(index - 1, -1, -1):
            line = lines[j]
            if not line.strip():
                continue
            level = _depth(line)
            if level >= indent:
                continue
            indent = level
            match = L.ELEMENT_RE.match(line.rstrip())
            if match and match.group("role").lower() in L.WIDGET_ROLES:
                return line_name(line) or match.group("role").lower()
            if indent == 0:
                break
        return None

    def consent_control(self, ref: str, name: str) -> bool:
        """A cookie or consent dialog control: its own name, or the dialog it sits in."""
        around = self.ancestor_names(ref)
        return bool(X.COOKIE.find(name) or X.COOKIE.find(around) or X.CMP.find(name) or X.CMP.find(around))

    def consent_offers_nothing_else(self, ref: str) -> bool:
        """True when the consent dialog around `ref` offers no choice but this control: a dialog found (the nearest
        enclosing line that is a dialog, or whose name has a cookie or consent-platform word) and, among its other
        lines, no tick or radio button, no button or other non-link control at all, and no link with a private-choice
        word (X.PRIVATE) or a consent-platform word (X.CMP). Anything unclear is False, so the caller keeps
        refusing."""
        lines = self.lines
        index = self._first(ref)
        if index is None:
            return False
        indent = L._indent(lines[index])
        top = None
        for j in range(index - 1, -1, -1):
            if not lines[j].strip() or L._indent(lines[j]) >= indent:
                continue
            indent = L._indent(lines[j])
            match = L.ELEMENT_RE.match(lines[j].rstrip())
            name = line_name(lines[j])
            if (
                (match and match.group("role").lower() in ("dialog", "alertdialog"))
                or X.COOKIE.find(name)
                or X.CMP.find(name)
            ):
                top = j
                break
            if indent == 0:
                break
        if top is None:
            return False
        end = next(
            (
                j
                for j in range(top + 1, len(lines))
                if lines[j].strip() and L._indent(lines[j]) <= L._indent(lines[top])
            ),
            len(lines),
        )
        for other, item in parse_refs("\n".join(lines[top + 1 : end])).items():
            if other == ref:
                continue
            role, name = item["role"], item["name"]
            if (
                role in L.TICK_ROLES
                or item["attrs"].get("type") in ("checkbox", "radio")
                or role in L.CLICKABLE_ROLES - {"link"}
            ):
                return False
            if role == "link" and (X.PRIVATE.find(name) or X.CMP.find(name)):
                return False
        return True

    def subtree_names(self, ref: str) -> list[str]:
        """The name of `ref` and the names of the lines inside it (the lines right below it with a deeper indent).

        Google's account list puts the name and the email address inside an unnamed link:
            link [ref_1]
             generic "Alex Example" [ref_17]
             generic "alex@example.com" [ref_18]
        Only read_page with filter "all" shows the lines inside; the interactive view shows "link [ref_1]" alone."""
        lines = self.lines
        best: list[str] = []
        # A read with a ref_id is appended to the page already saved, so the same ref can stand in the file twice:
        # once from the interactive view, with nothing inside it, and once from the "all" read that shows its lines.
        # Take the richest of them, never only the first.
        for index in self._seen.get(ref, []):
            indent = _depth(lines[index])
            names = [line_name(lines[index])]
            for line in lines[index + 1 :]:
                if not line.strip() or _depth(line) <= indent:
                    break
                names.append(line_name(line))
            names = [n for n in names if n.strip()]
            if len(names) > len(best):
                best = names
        return best

    def listbox_suggestion(self, ref: str, name: str) -> bool:
        """True when `ref` is a suggestion of a listbox that shows its own name as child text, with no refused word:
        `listbox > option > button "City" > generic "City"` (only generic lines may stand between and inside them).

        Only a read with filter "all" shows that structure. The same ref can stand in the file twice (see
        subtree_names): a read with a ref_id is appended, so the last copy is the newest and it alone decides. A newer
        copy that is flat, stands elsewhere or has another name therefore refuses. A name or line that may be cut (an
        ellipsis, or the 100 characters of read_page) hides its end, so it never passes. Anything unclear is False,
        and the caller keeps refusing."""
        lines = self.lines
        written = self._written.get(ref)
        at = written[-1] if written else None
        if at is None or line_name(lines[at]) != name:
            return False
        inner = []
        for line in lines[at + 1 :]:
            if not line.strip() or L._indent(line) <= L._indent(lines[at]):
                break
            match = L.ELEMENT_RE.match(line.rstrip())
            if not match or match.group("role").lower() != "generic":
                return False
            inner.append(line_name(line))
        inner = [n for n in inner if n.strip()]
        if any(len(n) >= 100 or n.endswith(("…", "...")) for n in [name, *inner]):
            return False

        def squeeze(s: str) -> str:
            return "".join(s.split())  # textContent joins two spans with no space

        if squeeze(name) not in (squeeze("".join(inner)), *map(squeeze, inner)):
            return False
        words = " ".join([name, *inner])
        if X.FINAL.find(words) or X.APPLY.find(words) or X.DELETE.find(words):
            return False
        indent, wanted = L._indent(lines[at]), ["option", "listbox"]
        for line in reversed(lines[:at]):
            if not line.strip() or L._indent(line) >= indent:
                continue
            indent = L._indent(line)
            match = L.ELEMENT_RE.match(line.rstrip())
            role = match.group("role").lower() if match else ""
            if role == wanted[0]:
                wanted.pop(0)
                if not wanted:
                    return True
            elif role != "generic":
                return False
        return False


def load(run_dir: Path, tab: Any) -> Snapshot:
    """The saved page of `tab`: its text and its refs, read from the two files."""
    return Snapshot(lambda: snapshot_text(run_dir, tab), snapshot_refs(run_dir, tab))


def wall_evidence(page: Snapshot, signup: bool = True) -> bool:
    """The page asks for a password or a one-time code (a field or a heading), or, with `signup`, has sign-up words:
    evidence of an account wall. The sticky `wall_seen` uses signup=False: a "Register" link is on many job pages."""
    if 'type="password"' in page.text or any(
        (i.get("attrs") or {}).get("type") == "password" for i in page.refs.values()
    ):
        return True
    for line in page.lines:
        if (CODE_FIELD_RE.match(line) and X.CODE_ASK.find(line)) or (signup and X.SIGNUP.find(line)):
            return True
    return False


def final_items(page: Snapshot, filled: bool) -> list[tuple[str, dict]]:
    """(name, item) of visible final controls (Submit and similar in any listed language; Apply after a fill).
    A control with no name of its own takes the names inside it: LinkedIn and Ashby put "Submit application" in a
    child of a nameless button."""
    found = []
    for ref, item in page.refs.items():
        name = item.get("name") or ""
        if item.get("marker"):
            continue  # an [AA alert] banner can quote the page ("Submit failed"); it is no button
        if item.get("role") not in L.CLICKABLE_ROLES - L.CHOICE_ROLES:
            continue
        if not name.strip() and page.text:
            name = " ".join(page.subtree_names(ref))[:300]
        if not name.strip():
            name = item.get("inside") or ""  # kept from an "all" read: the interactive read has no child lines
        if page.text and page.consent_control(ref, name):
            continue  # a cookie panel's "Confirm My Choices" is no application button
        if page.text and page.widget_ancestor(ref):
            continue  # a picker's "Done" closes a widget, not the application
        if X.FINAL.find(name) or (filled and X.APPLY.find(name)):
            found.append((name, item))
    return found


def final_controls(page: Snapshot, filled: bool) -> list[str]:
    """Names of visible final controls (see final_items)."""
    return [name for name, _item in final_items(page, filled)]


def save_page(run_dir: Path, tab: Any, text: str, partial: bool) -> bool:
    """Save a read_page result as the tab's page and refs. False for an error (nothing saved)."""
    page = Snapshot(text)
    refs = page.refs
    if not refs and "Tab Context:" not in text:
        return False  # an error, not a page: keep the last page and its refs (a page without refs, such as "submitted", is saved)
    path = snapshot_path(run_dir, tab)
    old_refs = snapshot_refs(run_dir, tab)
    questions = question_labels(text)
    here = (page_url(text, tab) or "").split("#")[0]  # `inside` is carried within one page only
    for ref, item in refs.items():
        # a question learned from an "all" read survives a read without label lines, while the ref names the same element
        before = old_refs.get(ref) or {}
        if ref in questions:
            item["label"] = questions[ref]
        elif before.get("label") and (before.get("role"), before.get("name")) == (item["role"], item["name"]):
            item["label"] = before["label"]
        # a nameless button keeps its child names (LinkedIn's and Ashby's Submit): only an "all" read lists them, and
        # the interactive read that ends a park has no lines inside a control. The finish gate reads them.
        if not item["name"].strip() and item["role"] in L.CLICKABLE_ROLES:
            inside = " ".join(page.subtree_names(ref))[:300]
            if inside:
                item["inside"], item["inside_url"] = inside, here
            elif (
                before.get("inside")
                and before.get("role") == item["role"]
                and not before.get("name")
                and here
                and before.get("inside_url") == here
            ):
                # a click keeps the refs of the page before until the next read: the same ref on another page
                # is another control
                item["inside"], item["inside_url"] = before["inside"], here
    if partial and path.exists():
        # keep the whole page first: the labels and questions around a ref are looked up there (first match)
        text = path.read_text(encoding="utf-8") + "\n" + text
    else:
        # a full read replaces the page: delete the old refs first, so that a failed write never leaves them to judge
        # the clicks on the new page
        L.refs_path(run_dir, tab).unlink(missing_ok=True)
    L.write_text(path, text)
    if partial:
        merged = snapshot_refs(run_dir, tab)
        merged.update(refs)
        refs = merged
    L.write_json(L.refs_path(run_dir, tab), refs)
    return True
