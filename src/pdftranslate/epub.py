"""Translate reflowable EPUB text in place, keeping resource paths and markup."""

import hashlib
import json
import posixpath
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote
from xml.dom import Node, minidom
from xml.parsers.expat import ExpatError
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

XHTML = "http://www.w3.org/1999/xhtml"
DC = "http://purl.org/dc/elements/1.1/"
XML = "http://www.w3.org/XML/1998/namespace"
INLINE = set("a abbr b bdi bdo cite code del em i ins kbd mark q s samp small span strong sub sup time u var br".split())
SKIP = {"style", "script", "pre", "math", "svg", "audio", "video", "object", "iframe", "rt"}


def elements(node):
    return [child for child in node.childNodes if child.nodeType == Node.ELEMENT_NODE]


def text_nodes(node):
    if node.nodeType == Node.TEXT_NODE:
        yield node
    for child in node.childNodes:
        yield from text_nodes(child)


def value(node):
    return "".join(text.data for text in text_nodes(node))


def inline(node):
    if node.nodeType != Node.ELEMENT_NODE:
        return True
    return (node.namespaceURI == XHTML and node.localName in INLINE
            and all(inline(child) for child in elements(node)))


def runs(parent):
    """Group adjacent inline content. A figure, nested list or table starts a new group."""
    if parent.namespaceURI != XHTML or parent.localName in SKIP:
        return
    group = []
    for child in list(parent.childNodes):
        if inline(child):
            group.append(child)
        else:
            if group:
                yield parent, group
                group = []
            yield from runs(child)
    if group:
        yield parent, group


def content_units(doc, kind):
    if kind == "package":
        for node in doc.getElementsByTagNameNS(DC, "title"):
            yield node, list(node.childNodes), False
    elif kind == "ncx":
        for node in doc.getElementsByTagNameNS("*", "text"):
            yield node, list(node.childNodes), False
    else:
        for node in doc.getElementsByTagNameNS(XHTML, "title"):
            yield node, list(node.childNodes), False
        for body in doc.getElementsByTagNameNS(XHTML, "body"):
            for node, group in runs(body):
                yield node, group, kind != "nav"


def package_resources(book):
    container = minidom.parseString(book.read("META-INF/container.xml"))
    packages = container.getElementsByTagNameNS("*", "rootfile")
    if len(packages) != 1:
        raise ValueError("Expected one EPUB package document")
    if "META-INF/encryption.xml" in book.namelist():
        raise ValueError("Encrypted or font-obfuscated EPUB resources are unsupported")
    path = packages[0].getAttribute("full-path")
    opf = minidom.parseString(book.read(path))
    for node in opf.getElementsByTagNameNS("*", "meta"):
        if node.getAttribute("property") == "rendition:layout" and value(node).strip() == "pre-paginated":
            raise ValueError("Fixed-layout EPUB is unsupported")
    for item in opf.getElementsByTagNameNS("*", "itemref"):
        if "rendition:layout-pre-paginated" in item.getAttribute("properties").split():
            raise ValueError("Fixed-layout EPUB is unsupported")
    resources = {path: "package"}
    for item in opf.getElementsByTagNameNS("*", "item"):
        media = item.getAttribute("media-type")
        if media in {"application/xhtml+xml", "application/x-dtbncx+xml"}:
            name = posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(item.getAttribute("href"))))
            resources[name] = ("ncx" if media.endswith("ncx+xml") else
                               "nav" if "nav" in item.getAttribute("properties").split() else "chapter")
    if "chapter" not in resources.values():
        raise ValueError("No reflowable XHTML chapters found")
    return resources


def edit_document(data, kind, entries, mode, identifier=None):
    doc = minidom.parseString(data)
    expected = {}
    for parent, group, pair in list(content_units(doc, kind)):
        original = [text for node in group for text in text_nodes(node) if text.data.strip()]
        if not original:
            continue
        key = str(len(expected) + 1)
        source = [text.data for text in original]
        expected[key] = {"source": source, "zh": [""] * len(source)}
        if mode == "extract":
            continue
        entry = entries.get(key, {})
        translated = entry.get("zh")
        if (entry.get("source") != source or not isinstance(translated, list)
                or len(translated) != len(source) or not all(isinstance(s, str) and s.strip() for s in translated)):
            raise ValueError(f"Missing or mismatched translation in unit {key}")
        target = original
        if mode == "parallel" and pair:
            # Duplicate only inline content. Keep one copy of block structure, images and anchor IDs.
            prefix = parent.prefix + ":" if parent.prefix else ""
            wrapper = doc.createElementNS(XHTML, prefix + "span")
            wrapper.setAttribute("lang", "zh-CN")
            wrapper.setAttributeNS(XML, "xml:lang", "zh-CN")
            for node in group:
                wrapper.appendChild(node.cloneNode(True))
            for element in wrapper.getElementsByTagName("*"):
                for attr in ("id", "xml:id", "name"):
                    if element.hasAttribute(attr):
                        element.removeAttribute(attr)
            target = [n for n in text_nodes(wrapper) if n.data.strip()]
            after = group[-1].nextSibling
            parent.insertBefore(doc.createElementNS(XHTML, prefix + "br"), after)
            parent.insertBefore(wrapper, after)
        for node, replacement in zip(target, translated):
            node.data = replacement
    for index, image in enumerate(doc.getElementsByTagNameNS(XHTML, "img"), 1):
        alt = image.getAttribute("alt")
        if not alt.strip():
            continue
        key = f"alt-{index}"
        expected[key] = {"source": [alt], "zh": [""]}
        if mode != "extract":
            entry = entries.get(key, {})
            target = entry.get("zh")
            if entry.get("source") != [alt] or not isinstance(target, list) or len(target) != 1 or not isinstance(target[0], str) or not target[0].strip():
                raise ValueError(f"Missing image description {key}")
            image.setAttribute("alt", target[0] if mode == "chinese" else alt + " / " + target[0])
    if mode == "extract":
        return expected
    if set(expected) != set(entries):
        raise ValueError("Translation units differ from source")
    if kind == "package":
        uid = doc.documentElement.getAttribute("unique-identifier")
        for el in doc.getElementsByTagNameNS(DC, "identifier"):
            if el.getAttribute("id") == uid and el.firstChild:
                el.firstChild.data = identifier
        languages = doc.getElementsByTagNameNS(DC, "language")
        if languages:
            if mode == "chinese":
                for lang in list(languages)[1:]:
                    lang.parentNode.removeChild(lang)
                languages[0].firstChild.data = "zh-CN"
            elif not any(value(lang) == "zh-CN" for lang in languages):
                lang = languages[0].cloneNode(False)
                lang.appendChild(doc.createTextNode("zh-CN"))
                languages[0].parentNode.appendChild(lang)
    if kind == "ncx":
        for meta in doc.getElementsByTagNameNS("*", "meta"):
            if meta.getAttribute("name") == "dtb:uid":
                meta.setAttribute("content", identifier)
    if kind in {"chapter", "nav"} and (mode == "chinese" or kind == "nav"):
        for el in [doc.documentElement, *doc.documentElement.getElementsByTagName("*")]:
            if el.namespaceURI == XHTML and (el is doc.documentElement or el.hasAttribute("lang") or el.hasAttribute("xml:lang")):
                el.setAttribute("lang", "zh-CN")
                el.setAttributeNS(XML, "xml:lang", "zh-CN")
    return doc.toxml(encoding="utf-8")


def workflow(source, root):
    with source.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    translations = root / "translations.json"
    try:
        with ZipFile(source) as book:
            if book.read("mimetype") != b"application/epub+zip":
                raise ValueError("Invalid EPUB mimetype")
            resources = package_resources(book)
            if not root.exists():
                documents = {p: edit_document(book.read(p), k, {}, "extract") for p, k in resources.items()}
                task = {"source_sha256": digest, "translation_status": "DRAFT", "documents": documents}
                root.parent.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(dir=root.parent) as temp:
                    stage = Path(temp) / "task"
                    stage.mkdir()
                    (stage / translations.name).write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")
                    stage.rename(root)
            task = json.loads(translations.read_text(encoding="utf-8"))
            if task.get("source_sha256") != digest:
                raise ValueError("EPUB source differs from workspace; use another --workspace")
            if task.get("translation_status") != "FROZEN":
                return {"status": "needs_translation", "translations": str(translations),
                        "next": "按 documents 的文件和单元阅读整段 source，将对应译文逐项填入 zh，保留强调、链接文字、编号及必要空格。完成后设为 FROZEN 并重跑。"}
            documents = task["documents"]
            if documents.keys() != resources.keys():
                raise ValueError("EPUB document list differs from source")
            output = root / "output"
            output.mkdir(exist_ok=True)
            with TemporaryDirectory(dir=output) as temp:
                files = {}
                for mode in ("chinese", "parallel"):
                    identifier = uuid.uuid5(uuid.NAMESPACE_URL, f"paradoc:{digest}:{mode}").urn
                    dest = output / f"{source.stem}-{mode}.epub"
                    tmp = Path(temp) / dest.name
                    with ZipFile(tmp, "w", ZIP_DEFLATED) as result:
                        result.writestr("mimetype", b"application/epub+zip", ZIP_STORED)
                        for name in book.namelist():
                            if name == "mimetype":
                                continue
                            data = book.read(name)
                            if name in resources:
                                try:
                                    data = edit_document(data, resources[name], documents[name], mode, identifier)
                                except ValueError as exc:
                                    raise ValueError(f"{name}: {exc}") from exc
                            result.writestr(name, data)
                    files[mode] = dest
                for dest in files.values():
                    (Path(temp) / dest.name).replace(dest)
            return {"status": "built", "files": {k: str(v) for k, v in files.items()}}
    except (BadZipFile, ExpatError) as exc:
        raise ValueError(f"Invalid EPUB: {exc}") from exc
