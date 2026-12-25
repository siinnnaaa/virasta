"""Review workflows for Word files: comments, tracked changes and comparison.

* :func:`list_comments` lists the comments of a .docx with the block number
  and the text each comment is anchored to.
* :func:`add_comment` adds a comment anchored to a paragraph or a substring
  of one run (used by the ``comment`` operation of ``docx edit``).
* :func:`remove_comment` deletes a comment and its anchor range.
* :func:`accept_changes` / :func:`reject_changes` resolve tracked insertions,
  deletions, moves, paragraph-mark changes and property changes across the
  body, headers, footers, footnotes and endnotes.
* :func:`compare` returns a compact semantic diff of two .docx files
  (added, removed, changed/moved blocks, retitled headings, changed table
  cells).
"""

from __future__ import annotations

import copy
import difflib
import json
import re
from collections import defaultdict
from pathlib import Path

from lxml import etree

from .docx_edit import (
    EditError,
    _open_docx,
    _t,
    outline,
    paragraph_text,
    scan,
)

_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_WRAPPERS = (_t("ins"), _t("del"), _t("moveFrom"), _t("moveTo"))
_PROP_CHANGES = {
    "pPrChange": "pPr",
    "rPrChange": "rPr",
    "sectPrChange": "sectPr",
    "tblPrChange": "tblPr",
    "trPrChange": "trPr",
    "tcPrChange": "tcPr",
    "tblGridChange": "tblGrid",
}
_RANGE_MARKERS = (
    _t("moveFromRangeStart"), _t("moveFromRangeEnd"),
    _t("moveToRangeStart"), _t("moveToRangeEnd"),
    _t("customXmlInsRangeStart"), _t("customXmlInsRangeEnd"),
    _t("customXmlDelRangeStart"), _t("customXmlDelRangeEnd"),
    _t("customXmlMoveFromRangeStart"), _t("customXmlMoveFromRangeEnd"),
    _t("customXmlMoveToRangeStart"), _t("customXmlMoveToRangeEnd"),
)


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------


def _comment_block_index(doc, el) -> int | None:
    """Top-level block number that contains *el* (or None)."""
    items = scan(doc)
    top = el
    while top.getparent() is not None and top.getparent().tag != _t("body"):
        # Stop at the direct child of body; wrappers such as sdtContent keep
        # walking until the sdt/body boundary, which scan() flattens.
        parent = top.getparent()
        if parent.tag == _t("sdtContent"):
            top = parent
            continue
        if parent.tag in (_t("sdt"), _t("customXml")):
            break
        top = parent
    if top.getparent() is not None and top.getparent().tag == _t("sdtContent"):
        top = top.getparent().getparent()
    for index, item in enumerate(items):
        if item["el"] is top:
            return index
    # Fall back to identity scan of the items (covers AlternateContent).
    for index, item in enumerate(items):
        for node in item["el"].iter():
            if node is el:
                return index
    return None


def _doc_roots(doc) -> list[tuple[object, object, bool]]:
    """``(root, part, generic)`` for every XML part that can hold comments."""
    roots: list[tuple[object, object, bool]] = []
    seen: set[int] = set()

    def add(element, part, generic):
        if element is None or id(element) in seen:
            return
        seen.add(id(element))
        roots.append((element, part, generic))

    add(doc.element, doc.part, False)
    all_parts = list(doc.part.package.parts)
    header_part = getattr(doc.part, "_comments_part", None)
    for part in all_parts:
        name = str(part.partname)
        if name == "/word/document.xml":
            continue
        if not re.match(r"/word/(header\d*|footer\d*|footnotes|endnotes)\.xml$", name):
            continue
        element = getattr(part, "element", None)
        if element is not None:
            add(element, part, False)
            continue
        try:
            element = etree.fromstring(part.blob)
        except Exception:
            continue
        add(element, part, True)
    del header_part
    return roots


def _comment_texts(doc) -> dict[int, dict]:
    """Comment metadata and anchored text, keyed by comment id."""
    out: dict[int, dict] = {}
    for comment in doc.comments:
        cid = comment.comment_id
        timestamp = getattr(comment, "timestamp", None)
        out[cid] = {
            "id": cid,
            "author": comment.author or "",
            "initials": comment.initials or "",
            "date": timestamp.isoformat() if hasattr(timestamp, "isoformat") else
                    (str(timestamp) if timestamp else None),
            "text": comment.text,
            "anchor": "",
            "block": None,
        }
    roots = _doc_roots(doc)
    for root, _part, _generic in roots:
        active: set[int] = set()
        starts: dict[int, object] = {}
        for el in root.iter():
            tag = el.tag
            if tag == _t("commentRangeStart"):
                cid = el.get(_t("id"))
                if cid is None:
                    continue
                cid = int(cid)
                active.add(cid)
                starts[cid] = el
            elif tag == _t("commentRangeEnd"):
                cid = el.get(_t("id"))
                if cid is not None:
                    active.discard(int(cid))
            elif tag in (_t("t"), _t("delText")) and active:
                text = el.text or ""
                for cid in active:
                    if cid in out:
                        out[cid]["anchor"] += text
        for cid, el in starts.items():
            if cid in out and out[cid]["block"] is None:
                out[cid]["block"] = _comment_block_index(doc, el)
    for info in out.values():
        info["anchor"] = " ".join(info["anchor"].split())
    return out


def list_comments(path) -> dict:
    doc = _open_docx(path)
    comments = sorted(_comment_texts(doc).values(), key=lambda c: c["id"])
    return {"path": str(path), "count": len(comments), "comments": comments}


def _split_run(run, needle: str):
    """Split *run* around the first *needle*, returning the needle's Run."""
    r = run._r
    text = run.text
    index = text.find(needle)
    if index < 0:
        return None
    allowed = {_t("rPr"), _t("t")}
    if any(child.tag not in allowed for child in r):
        raise EditError("this run contains tabs/breaks or fields; comment the whole "
                        "block by omitting 'find'")
    before, middle, after = text[:index], needle, text[index + len(needle):]
    parent = r.getparent()
    if parent is None:
        raise EditError("the run is not attached to a paragraph")
    position = parent.index(r)
    pieces = [piece for piece in (before, middle, after)
              if piece != "" or piece is middle]
    if before == "" and middle == "":
        pieces = [""] + pieces
    new_runs = []
    for piece in pieces:
        clone = copy.deepcopy(r)
        for child in list(clone):
            if child.tag != _t("rPr"):
                clone.remove(child)
        t = etree.SubElement(clone, _t("t"))
        t.text = piece
        if piece[:1].isspace() or piece[-1:].isspace():
            t.set(_XML_SPACE, "preserve")
        new_runs.append(clone)
    for offset, clone in enumerate(new_runs):
        parent.insert(position + offset, clone)
    parent.remove(r)
    anchor_offset = len(pieces) - (2 if after else 1)
    anchor_el = new_runs[anchor_offset]
    from docx.text.run import Run
    return Run(anchor_el, run._parent)


def add_comment(doc, block_el, *, text: str, author: str = "",
                initials: str | None = None, find: str | None = None) -> dict:
    """Add a comment anchored to a paragraph element or a substring of it."""
    from docx.text.paragraph import Paragraph
    from docx.text.run import Run

    if not isinstance(text, str) or not text.strip():
        raise EditError("comment needs a non-empty 'text'")
    if not isinstance(author, str):
        raise EditError("comment 'author' must be a string")
    if initials is not None and not isinstance(initials, str):
        raise EditError("comment 'initials' must be a string")
    if block_el.tag != _t("p"):
        raise EditError("a comment can only be anchored to a paragraph block, "
                        "not a table or an image block")
    paragraph = Paragraph(block_el, doc)
    runs = [run for run in paragraph.runs]
    if not runs or not any(run.text for run in runs):
        raise EditError("the paragraph has no text to anchor a comment to")
    if find is not None:
        if not isinstance(find, str) or not find:
            raise EditError("'find' must be a non-empty string")
        for run in runs:
            if find in run.text:
                target = _split_run(run, find)
                if target is None:  # pragma: no cover - guarded above
                    break
                comment = doc.add_comment([target], text=text, author=author,
                                          initials=initials or "")
                return {"id": comment.comment_id, "author": author,
                        "text": text, "anchor": find}
        whole = paragraph_text(block_el)
        if find in whole:
            raise EditError("'find' text crosses a formatting run; comment the "
                            "whole block by omitting 'find'")
        raise EditError(f"text {find!r} was not found in that paragraph")
    nonempty = [run for run in runs if run.text]
    comment = doc.add_comment([nonempty[0], nonempty[-1]], text=text,
                              author=author, initials=initials or "")
    # Add an extra marker through python-docx only on the selected runs.
    del Run  # imported for the helper above
    return {"id": comment.comment_id, "author": author, "text": text,
            "anchor": " ".join(paragraph_text(block_el).split())[:120]}


def remove_comment(doc, comment_id: int) -> dict:
    """Remove a comment and its anchor markers from the document."""
    if not isinstance(comment_id, int) or isinstance(comment_id, bool):
        raise EditError("comment id must be an integer")
    found = False
    for comment in list(doc.comments):
        if comment.comment_id == comment_id:
            found = True
            break
    if not found:
        raise EditError(f"no comment with id {comment_id}; see 'virasta docx comments'")
    id_text = str(comment_id)
    roots = _doc_roots(doc)
    for root, _part, _generic in roots:
        for el in list(root.iter()):
            if el.tag in (_t("commentRangeStart"), _t("commentRangeEnd")) \
                    and el.get(_t("id")) == id_text:
                parent = el.getparent()
                if parent is not None:
                    parent.remove(el)
            elif el.tag == _t("commentReference") and el.get(_t("id")) == id_text:
                run = el.getparent()
                parent = run.getparent() if run is not None else None
                if parent is not None:
                    if run.tag == _t("r") and not any(
                            child.tag not in (_t("rPr"), _t("commentReference"))
                            for child in run):
                        parent.remove(run)
                    else:
                        run.remove(el)
    part = getattr(doc.part, "_comments_part", None)
    if part is not None:
        root = getattr(part, "element", None)
        if root is not None:
            for el in list(root.iter(_t("comment"))):
                if el.get(_t("id")) == id_text:
                    root.remove(el)
    return {"removed_comment": comment_id}


# ---------------------------------------------------------------------------
# Tracked changes: accept / reject
# ---------------------------------------------------------------------------


def _content_wrappers(root):
    return [el for el in root.iter(*_WRAPPERS)
            if el.getparent() is not None
            and el.getparent().tag not in (_t("rPr"), _t("trPr"), _t("pPr"))]


def _unwrap(el) -> None:
    parent = el.getparent()
    if parent is None:
        return
    index = parent.index(el)
    for child in list(el):
        parent.insert(index, child)
        index += 1
    parent.remove(el)


def _convert_deleted_text(el) -> None:
    for node in list(el.iter(_t("delText"))):
        node.tag = _t("t")
    for node in list(el.iter(_t("delInstrText"))):
        node.tag = _t("instrText")
    for node in list(el.iter(_t("moveFromRangeStart"))) + list(
            el.iter(_t("moveFromRangeEnd"))):
        node.getparent().remove(node)


def _paragraph_has_content(p) -> bool:
    for el in p.iter():
        if el.tag == _t("t") and (el.text or "").strip():
            return True
        if el.tag in (_t("drawing"), _t("pict"), _t("object"), _t("fldSimple"),
                      _t("tab"), _t("br"), _t("cr")):
            return True
    return False


def _process_root(root, accept: bool) -> int:
    changed = 0

    # 1. Property changes (pPrChange, rPrChange, ...): keep current or restore old.
    for change in list(root.iter()):
        if change.getparent() is None:
            continue
        local = etree.QName(change).localname
        prop = _PROP_CHANGES.get(local)
        if prop is None:
            continue
        parent = change.getparent()
        changed += 1
        if accept:
            parent.remove(change)
            continue
        old = change.find(_t(prop))
        grand = parent.getparent()
        if old is not None and grand is not None:
            index = grand.index(parent)
            old_copy = copy.deepcopy(old)
            grand.remove(parent)
            grand.insert(index, old_copy)
        else:
            parent.remove(change)

    # 2. Table rows marked inserted/deleted.
    for tr in list(root.iter(_t("tr"))):
        if tr.getparent() is None:
            continue
        trPr = tr.find(_t("trPr"))
        if trPr is None:
            continue
        ins = trPr.find(_t("ins"))
        dele = trPr.find(_t("del"))
        if ins is not None:
            changed += 1
            if accept:
                trPr.remove(ins)
            else:
                tr.getparent().remove(tr)
        elif dele is not None:
            changed += 1
            if accept:
                tr.getparent().remove(tr)
            else:
                trPr.remove(dele)

    # 3. Paragraph-mark changes (contained in w:pPr/w:rPr).
    mark_deleted: list = []   # accepted deletions: join with the next paragraph
    mark_inserted: list = []  # rejected insertions: join with the previous one
    for p in list(root.iter(_t("p"))):
        if p.getparent() is None:
            continue
        pPr = p.find(_t("pPr"))
        if pPr is None:
            continue
        rPr = pPr.find(_t("rPr"))
        if rPr is None:
            continue
        mark_ins = rPr.find(_t("ins"))
        mark_del = rPr.find(_t("del"))
        if mark_ins is not None:
            changed += 1
            rPr.remove(mark_ins)
            if not accept:
                mark_inserted.append(p)
        if mark_del is not None:
            changed += 1
            rPr.remove(mark_del)
            if accept:
                mark_deleted.append(p)

    # 4. Run-level content wrappers.  Repeat until none are left (nested
    #    insertions inside moves are unwrapped one level at a time).
    for _ in range(20):
        wrappers = _content_wrappers(root)
        if not wrappers:
            break
        for el in wrappers:
            if el.getparent() is None:
                continue
            tag = el.tag
            changed += 1
            if accept:
                if tag in (_t("ins"), _t("moveTo")):
                    _unwrap(el)
                else:  # del / moveFrom
                    el.getparent().remove(el)
            else:
                if tag in (_t("del"), _t("moveFrom")):
                    _convert_deleted_text(el)
                    _unwrap(el)
                else:  # ins / moveTo
                    el.getparent().remove(el)

    # 5. Range bookmarks used by tracked moves: no longer needed once resolved.
    for tag in _RANGE_MARKERS:
        for el in list(root.iter(tag)):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)

    # 6. Join paragraphs whose mark deletion/insertion was resolved.
    def _join(p, into, *, at_end: bool) -> None:
        if p.getparent() is None or into is None or into.getparent() is None:
            return
        pPr = into.find(_t("pPr"))
        at = len(into) if at_end else (
            (into.index(pPr) + 1) if pPr is not None else 0)
        for child in list(p):
            if child.tag == _t("pPr"):
                continue
            into.insert(at, child)
            at += 1
        p.getparent().remove(p)

    if accept:
        for p in mark_deleted:
            if p.getparent() is None:
                continue
            if not _paragraph_has_content(p):
                p.getparent().remove(p)
                continue
            nxt = p.getnext()
            if nxt is not None and nxt.tag == _t("p"):
                _join(p, nxt, at_end=False)
    else:
        for p in mark_inserted:
            if p.getparent() is None:
                continue
            if not _paragraph_has_content(p):
                p.getparent().remove(p)
                continue
            prev = p.getprevious()
            if prev is not None and prev.tag == _t("p"):
                _join(p, prev, at_end=True)
    return changed


def _apply_review(src, out, *, accept: bool) -> dict:
    doc = _open_docx(src)
    total = 0
    roots = _doc_roots(doc)
    for root, part, generic in roots:
        total += _process_root(root, accept)
        if generic and part is not None:
            part._blob = etree.tostring(root, xml_declaration=True,
                                        encoding="UTF-8", standalone=True)
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    # Re-open to report how many tracked markers are left (should be zero).
    check = _open_docx(out_path)
    remaining = count_changes(check)
    return {"path": str(out_path), "mode": "accept" if accept else "reject",
            "changes": total, "remaining": remaining}


def count_changes(doc) -> int:
    """Number of tracked-change markers left in *doc*."""
    count = 0
    for root, _part, _generic in _doc_roots(doc):
        for el in root.iter():
            if el.tag in _WRAPPERS:
                parent = el.getparent()
                if parent is not None and parent.tag in (_t("rPr"), _t("trPr")):
                    count += 1
                elif parent is not None and parent.tag not in (_t("pPr"),):
                    count += 1
            elif el.tag in (_t("commentReference"),):
                continue
            elif etree.QName(el).localname in _PROP_CHANGES:
                count += 1
    return count


def accept_changes(src, out) -> dict:
    return _apply_review(src, out, accept=True)


def reject_changes(src, out) -> dict:
    return _apply_review(src, out, accept=False)


# ---------------------------------------------------------------------------
# Semantic comparison
# ---------------------------------------------------------------------------


def _cut(text: str, chars: int) -> str:
    text = " ".join((text or "").split())
    if chars <= 0 or len(text) <= chars:
        return text
    return text[: max(1, chars - 1)].rstrip() + "…"


def _item_key(item: dict) -> str:
    if item["type"] == "table":
        return "table:" + json.dumps(item.get("data") or item.get("head") or [],
                                     ensure_ascii=False)
    if item["type"] == "image":
        return f"image:{item.get('width_mm')}:{item.get('height_mm')}"
    return f"{item['type']}:{item.get('text', '')}"


def _describe(item: dict, chars: int, index: int | None = None) -> dict:
    out: dict = {}
    if index is not None:
        out["i"] = index
    out["type"] = item["type"]
    if item["type"] == "table":
        out["text"] = f"{item.get('rows', 0)}x{item.get('cols', 0)} table"
        head = item.get("head")
        if head:
            out["head"] = [_cut(c, chars) for c in head]
    elif item["type"] == "image":
        out["text"] = "image"
    else:
        out["text"] = _cut(item.get("text", ""), chars)
    if item.get("level"):
        out["level"] = item["level"]
    return out


def _table_diff(before: dict, after: dict, chars: int) -> list[dict]:
    a = before.get("data") or []
    b = after.get("data") or []
    changes = []
    rows = max(len(a), len(b))
    for r in range(rows):
        ra = a[r] if r < len(a) else []
        rb = b[r] if r < len(b) else []
        for c in range(max(len(ra), len(rb))):
            old = ra[c] if c < len(ra) else ""
            new = rb[c] if c < len(rb) else ""
            if old != new:
                changes.append({"row": r, "col": c, "before": _cut(old, chars),
                                "after": _cut(new, chars)})
    return changes


def _pair_score(old_item: dict, new_item: dict) -> float | None:
    """How well two unmatched blocks pair up as an edit, or None."""
    if old_item["type"] != new_item["type"]:
        return None
    kind = old_item["type"]
    if kind in ("table", "image"):
        return 1.0
    ta, tb = old_item.get("text", ""), new_item.get("text", "")
    ratio = difflib.SequenceMatcher(None, ta, tb, autojunk=False).ratio()
    if kind == "heading":
        return 0.5 + ratio
    if ratio >= 0.4:
        return ratio
    return None


def _longest_increasing(pairs: list[tuple[int, int]]) -> set[int]:
    """Indices (into *pairs*) of a longest subsequence sorted by new index."""
    if not pairs:
        return set()
    ordered = sorted(range(len(pairs)), key=lambda n: pairs[n][0])
    # Patience sorting with predecessor links, O(n log n).
    import bisect
    tails: list[int] = []          # new indices of the best chain tails
    tail_pair: list[int] = []      # pair index owning each tail
    prev: dict[int, int | None] = {}
    for pair_index in ordered:
        j = pairs[pair_index][1]
        pos = bisect.bisect_left(tails, j)
        prev[pair_index] = tail_pair[pos - 1] if pos > 0 else None
        if pos == len(tails):
            tails.append(j)
            tail_pair.append(pair_index)
        else:
            tails[pos] = j
            tail_pair[pos] = pair_index
    keep: set[int] = set()
    current = tail_pair[-1]
    while current is not None:
        keep.add(current)
        current = prev[current]
    return keep


def compare(before: str | Path, after: str | Path, *, chars: int = 80) -> dict:
    """Semantic block diff of two .docx files."""
    a = outline(before, chars=0)["items"]
    b = outline(after, chars=0)["items"]
    keys_a = [_item_key(item) for item in a]
    keys_b = [_item_key(item) for item in b]

    # 1. Identical blocks: pair them by content.  Pairs that are out of order
    #    (not part of the longest in-order chain) are moves.
    from collections import deque
    old_by_key: dict[str, deque] = defaultdict(deque)
    for i, key in enumerate(keys_a):
        old_by_key[key].append(i)
    exact_pairs: list[tuple[int, int]] = []
    used_old: set[int] = set()
    used_new: set[int] = set()
    for j, key in enumerate(keys_b):
        queue = old_by_key.get(key)
        if queue:
            i = queue.popleft()
            exact_pairs.append((i, j))
            used_old.add(i)
            used_new.add(j)
    in_order = _longest_increasing(exact_pairs)
    moves: list[dict] = []
    for pair_index, (i, j) in enumerate(exact_pairs):
        if pair_index in in_order:
            continue
        entry = _describe(a[i], chars, i)
        moves.append({
            "from": i, "to": j, "type": a[i]["type"], "text": entry["text"],
        })
    moves.sort(key=lambda m: m["to"])

    # 2. Remaining blocks: align edits by type and text similarity.
    old_rest = [i for i in range(len(a)) if i not in used_old]
    new_rest = [j for j in range(len(b)) if j not in used_new]
    n, m = len(old_rest), len(new_rest)
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    choice = [[0] * (m + 1) for _ in range(n + 1)]  # 1 up, 2 left, 3 diagonal
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            best, how = dp[i - 1][j], 1
            if dp[i][j - 1] > best:
                best, how = dp[i][j - 1], 2
            score = _pair_score(a[old_rest[i - 1]], b[new_rest[j - 1]])
            if score is not None and dp[i - 1][j - 1] + score >= best:
                best, how = dp[i - 1][j - 1] + score, 3
            dp[i][j], choice[i][j] = best, how
    paired: list[tuple[int, int]] = []
    removed: list[dict] = []
    added: list[dict] = []
    i, j = n, m
    while i > 0 or j > 0:
        if i == 0:
            how = 2
        elif j == 0:
            how = 1
        else:
            how = choice[i][j]
        if how == 3:
            paired.append((old_rest[i - 1], new_rest[j - 1]))
            i -= 1
            j -= 1
        elif how == 1:
            removed.append(_describe(a[old_rest[i - 1]], chars, old_rest[i - 1]))
            i -= 1
        else:
            added.append(_describe(b[new_rest[j - 1]], chars, new_rest[j - 1]))
            j -= 1
    paired.reverse()
    removed.reverse()
    added.reverse()

    changed: list[dict] = []
    for old_i, new_j in paired:
        before_item, after_item = a[old_i], b[new_j]
        kind = "changed"
        if before_item["type"] == "heading" and after_item["type"] == "heading":
            kind = "heading_retitled"
        entry = {
            "kind": kind,
            "i_before": old_i,
            "i_after": new_j,
            "type": after_item["type"],
            "before": _describe(before_item, chars)["text"],
            "after": _describe(after_item, chars)["text"],
        }
        if before_item["type"] == "table":
            entry["changes"] = _table_diff(before_item, after_item, chars)
        if before_item.get("level") != after_item.get("level") and after_item.get("level"):
            entry["level_before"] = before_item.get("level")
            entry["level_after"] = after_item.get("level")
        changed.append(entry)

    identical = not (added or removed or changed or moves)
    return {
        "before": str(before),
        "after": str(after),
        "identical": identical,
        "summary": {
            "added": len(added),
            "removed": len(removed),
            "changed": len(changed),
            "moved": len(moves),
        },
        "added": added,
        "removed": removed,
        "changed": changed,
        "moved": moves,
    }
