"""Split workspace.css into rules so FP-090 can add or remove one :has() rule at a time."""

import re


def parse(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return _block(css, 0)[0]


def _block(css, at):
    nodes, start, quote = [], at, None
    while at < len(css):
        char = css[at]
        if quote:
            quote = None if char == quote else quote
        elif char in "\"'":
            quote = char
        elif char == ";" :
            nodes.append((css[start : at + 1].strip(), None))
            start = at + 1
        elif char == "{":
            head = css[start:at].strip()
            if head.startswith(("@media", "@container", "@supports")):
                children, at = _block(css, at + 1)
                nodes.append((head, children))
            else:
                end = css.index("}", at)
                nodes.append((head, css[at + 1 : end].strip()))
                at = end
            start = at + 1
        elif char == "}":
            return nodes, at
        at += 1
    return nodes, at


def split_selectors(head):
    parts, depth, start = [], 0, 0
    for index, char in enumerate(head):
        depth += (char == "(") - (char == ")")
        if char == "," and depth == 0:
            parts.append(head[start:index].strip())
            start = index + 1
    return [*parts, head[start:].strip()]


def has_selectors(nodes):
    found = []
    for head, body in nodes:
        if isinstance(body, list):
            found += [f"{head} || {s}" for s in has_selectors(body)]
        elif body is not None and not head.startswith("@"):
            found += [s for s in split_selectors(head) if ":has(" in s]
    return found


def render(nodes, keep, prefix=""):
    out = []
    for head, body in nodes:
        if body is None:
            out.append(head)
        elif isinstance(body, list):
            out.append(head + " {\n" + render(body, keep, prefix + head + " || ") + "\n}")
        elif head.startswith("@"):
            out.append(head + " { " + body + " }")
        else:
            kept = [s for s in split_selectors(head) if ":has(" not in s or keep(prefix + s)]
            if kept:
                out.append(", ".join(kept) + " { " + body + " }")
    return "\n".join(out)


def variants(css):
    nodes = parse(css)
    rules = list(dict.fromkeys(has_selectors(nodes)))
    full = render(nodes, lambda s: True)
    none = render(nodes, lambda s: False)
    result = {
        "control-original": css,
        "control-rendered": full,
        "no-has": none,
        "no-container": full.replace("container-type: inline-size;", ""),
        "no-has-no-container": none.replace("container-type: inline-size;", ""),
    }
    for index, rule in enumerate(rules):
        result[f"only-{index:02} {rule}"] = render(nodes, lambda s, r=rule: s == r)
    for index, rule in enumerate(rules):
        result[f"drop-{index:02} {rule}"] = render(nodes, lambda s, r=rule: s != r)
    return result
