"""Read-only X9 API audit. Never import, rewrite or execute recovered scripts.

The source is Python 2.7, including print statements and legacy except syntax.
Walk logical statements and lexical scopes with the Python 3 tokenizer.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import tokenize

sys.dont_write_bytecode = True
if __package__:
    from .scripts.x9_inventory import TARGETS
else:
    from scripts.x9_inventory import TARGETS


PORT = Path(__file__).resolve().parents[1]
SOURCE = PORT / "build/recovered/ENTITIES_PY"
LOGS = PORT / "build/desktop/logs"
TARGET_SET = set(TARGETS)
RELEVANT = re.compile(rb"\b(?:" + b"|".join(t.encode("ascii") for t in TARGETS) + rb")\b")
CONTROL = {"if", "elif", "else", "while", "for", "try", "except", "finally", "with"}
ASSIGN = {"=", "+=", "-=", "*=", "/=", "//=", "%=", "**=", "&=", "|=", "^=", "<<=", ">>="}


@dataclass
class Scope:
    parent: Scope | None = None
    kind: str = "module"
    aliases: dict = field(default_factory=dict)

    @property
    def import_time(self):
        return self.kind != "function" and (self.parent is None or self.parent.import_time)

    def lookup(self, name):
        scope = self
        while scope:
            if name in scope.aliases:
                return scope.aliases[name]
            scope = scope.parent
            # A method does not capture a class namespace.
            while scope and scope.kind == "class":
                scope = scope.parent
        return (name, None) if name in TARGET_SET else None


def levels(tokens):
    depth = 0
    for token in tokens:
        if token.string in (")", "]", "}"):
            depth -= 1
        yield depth
        if token.string in ("(", "[", "{"):
            depth += 1


def parts(tokens, separator, depth=0):
    start = 0
    for i, (level, tok) in enumerate(zip(levels(tokens), tokens)):
        if tok.string == separator and level == depth:
            yield tokens[start:i]
            start = i + 1
    yield tokens[start:]


def component_test(tokens, scope):
    """Resolve explicit client/server component gates without executing code."""
    if not any(t.string == "component" for t in tokens):
        return None

    def match(node):
        if isinstance(node, ast.BoolOp):
            values = [match(x) for x in node.values]
            if isinstance(node.op, ast.Or):
                return True if True in values else None if None in values else False
            return False if False in values else None if None in values else True
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            value = match(node.operand)
            return None if value is None else not value
        if not isinstance(node, ast.Compare) or len(node.ops) != 1:
            return None
        left = node.left
        if not (isinstance(left, ast.Attribute) and left.attr == "component" and
                isinstance(left.value, ast.Name) and scope.lookup(left.value.id) == ("BigWorld", None)):
            return None
        operand = ast.literal_eval(node.comparators[0])
        op = node.ops[0]
        if isinstance(operand, str) and isinstance(op, (ast.Eq, ast.NotEq)):
            return (operand == "client") == isinstance(op, ast.Eq)
        if (isinstance(operand, (tuple, list, set)) and all(isinstance(x, str) for x in operand)
                and isinstance(op, (ast.In, ast.NotIn))):
            return ("client" in operand) == isinstance(op, ast.In)
        return None

    try:
        return match(ast.parse(" ".join(t.string for t in tokens), mode="eval").body)
    except (SyntaxError, ValueError, TypeError):
        return None


class Scan:
    def __init__(self):
        self.sites = defaultdict(list)
        self.imports = defaultdict(list)
        self.dynamic = []
        self.errors = []

    def location(self, token, scope, nested=False, deferred=False):
        return {"file": self.path, "line": token.start[0], "column": token.start[1] + 1,
                "top_level": scope.kind == "module" and not nested and not deferred,
                "import_time": scope.import_time and not deferred,
                "client_possible": self.client, "guard_line": self.guard_line}

    def scan_import(self, tokens, scope, nested):
        words = [t.string for t in tokens]
        split = words.index("import")
        origin = "".join(words[1:split]) if words[0] == "from" else ""
        rest = tokens[split + 1:]
        if rest and rest[0].string == "(":
            rest = rest[1:-1]
        if origin in TARGET_SET:
            self.imports[origin].append(self.location(tokens[1], scope, nested))
        for group in parts(rest, ","):
            if not group:
                continue
            vals = [t.string for t in group]
            alias = vals[-1] if "as" in vals else None
            full = "".join(vals[:-2] if alias else vals)
            local = alias or full.partition(".")[0]
            site = self.location(group[0], scope, nested)
            if not origin and full in TARGET_SET:
                scope.aliases[local] = (full, None)
                self.imports[full].append(site)
            elif origin in TARGET_SET:
                if full == "*":
                    self.dynamic.append(dict(site, module=origin, operation="import *"))
                    continue
                scope.aliases[local] = (origin, full)
                self.sites[origin, full].append(dict(site, kind="from_import"))
            else:
                scope.aliases[local] = None

    def expression(self, tokens, scope, nested):
        words = [t.string for t in tokens]
        depth = list(levels(tokens))
        # Lambda bodies and generator expressions are deferred even if
        # constructed at module level. The generator's outer iterable is eager.
        deferred = set()
        for i, word in enumerate(words):
            if word == "lambda":
                colon = next((j for j in range(i + 1, len(words))
                              if words[j] == ":" and depth[j] == depth[i]), None)
                if colon is not None:
                    for j in range(colon + 1, len(words)):
                        if depth[j] < depth[i] or (depth[j] == depth[i] and words[j] == ","):
                            break
                        deferred.add(j)
            elif word == "for" and depth[i] > 0:
                start = next((j for j in range(i - 1, -1, -1) if depth[j] < depth[i]), None)
                if start is not None and words[start] == "(":
                    deferred.update(range(start + 1, i))
        for i, tok in enumerate(tokens):
            if tok.type != tokenize.NAME or (i and words[i - 1] in (".", "class", "def")):
                continue
            if (tok.string == "__import__" and i + 2 < len(tokens)
                    and words[i + 1] == "(" and tokens[i + 2].type == tokenize.STRING):
                module = words[i + 2].strip("'\"")
                if module in TARGET_SET:
                    self.dynamic.append(dict(self.location(tok, scope, nested, i in deferred),
                                             module=module, operation="__import__"))
            binding = scope.lookup(tok.string)
            if binding is None:
                continue
            module, attr = binding
            site = self.location(tok, scope, nested, i in deferred)
            if attr is None:
                if words[i + 1:i + 2] != ["."]:
                    if i >= 2 and words[i - 1] == "(" and words[i - 2] in (
                            "getattr", "setattr", "hasattr", "delattr", "vars", "dir"):
                        item = dict(site, module=module, operation=words[i - 2])
                        if i + 2 < len(tokens) and tokens[i + 2].type == tokenize.STRING:
                            try:
                                literal = ast.literal_eval(words[i + 2])
                                if isinstance(literal, str) and literal.isidentifier():
                                    item["literal"] = literal
                            except (SyntaxError, ValueError):
                                pass
                        self.dynamic.append(item)
                    continue
                if i + 2 >= len(tokens) or tokens[i + 2].type != tokenize.NAME:
                    continue
                attr = words[i + 2]
                end = i + 3
            else:
                if i + 1 < len(words) and words[i + 1] in ASSIGN:
                    continue
                end = i + 1
            if attr == "__dict__":
                self.dynamic.append(dict(site, module=module, operation=attr))
                continue
            following = words[end] if end < len(words) else ""
            if following == "(":
                kind = "call"
            elif following in ASSIGN or (i and words[i - 1] == "del"):
                kind = "write"
            else:
                kind = "read"
            self.sites[module, attr].append(dict(site, kind=kind))

    def simple(self, tokens, scope, nested):
        if not tokens:
            return
        if tokens[0].string in ("import", "from"):
            self.scan_import(tokens, scope, nested)
            return
        self.expression(tokens, scope, nested)
        if len(tokens) > 1 and tokens[0].type == tokenize.NAME and tokens[1].string == "=":
            scope.aliases[tokens[0].string] = None

    def statement(self, tokens, scope, indent):
        nested = indent > 0
        word = tokens[0].string
        prior_taken = self.taken.pop(indent, False)
        if word not in CONTROL and word not in ("def", "class"):
            for group in parts(tokens, ";"):
                self.simple(group, scope, nested)
            return scope
        colon = next((i for i, level in enumerate(levels(tokens))
                      if level == 0 and tokens[i].string == ":"), None)
        if colon is None:
            self.expression(tokens, scope, nested)
            return scope
        # Decorators, base classes and defaults are evaluated in the enclosing scope.
        self.expression(tokens[:colon], scope, nested)
        child = scope
        if word in ("if", "elif", "else"):
            self.guard_line = tokens[0].start[0]
            taken = prior_taken if word != "if" else False
            gate = component_test(tokens[1:colon], scope) if word != "else" else True
            if word != "else":
                self.taken[indent] = taken or gate is True
            if taken or gate is False:
                self.client = False
                child = Scope(scope.parent, scope.kind, scope.aliases.copy())
        if word in ("def", "class"):
            child = Scope(scope, "function" if word == "def" else "class")
            scope.aliases[tokens[1].string] = None
            if word == "def":
                for arg in parts(tokens[3:colon - 1], ","):
                    for tok in arg:
                        if tok.type == tokenize.NAME:
                            child.aliases[tok.string] = None
                            break
        for group in parts(tokens[colon + 1:], ";"):
            self.simple(group, child, True)
        return child

    def file(self, path, source):
        self.path = path
        self.taken = {}
        stack = [(Scope(), True, None)]
        pending = stack[0]
        tokens = []
        try:
            for t in tokenize.generate_tokens(io.StringIO(source).readline):
                if t.type == tokenize.INDENT:
                    stack.append(pending)
                elif t.type == tokenize.DEDENT:
                    stack.pop()
                elif t.type in (tokenize.NEWLINE, tokenize.ENDMARKER):
                    if tokens:
                        scope, self.client, self.guard_line = stack[-1]
                        child = self.statement(tokens, scope, len(stack) - 1)
                        pending = child, self.client, self.guard_line
                        tokens = []
                elif t.type not in (tokenize.COMMENT, tokenize.NL):
                    tokens.append(t)
        except (tokenize.TokenError, SyntaxError, ValueError, IndexError) as exc:
            self.errors.append({"file": path, "error": str(exc)})


def compare(scan, inventory):
    observed = inventory.get("modules", {})
    modules = {}
    missing = []
    import_missing = []
    server_imports = []
    for name in TARGETS:
        snapshot = observed.get(name, {})
        names = set(snapshot.get("members", []))
        state = snapshot.get("state", "no_snapshot" if not inventory else "unobserved")
        dynamic = snapshot.get("dynamic", False)
        members = {}
        for (module, attr), sites in sorted(scan.sites.items()):
            if module != name:
                continue
            counts = Counter(x["kind"] for x in sites)
            required = [x for x in sites if x["kind"] != "write"]
            client = [s for s in required if s["client_possible"]]
            calls = [s for s in client if s["kind"] == "call"]
            if state != "loaded":
                status = "unknown"
            elif attr in names:
                status = "listed"
            elif dynamic:
                status = "unknown"
            elif not required:
                status = "write_only"
            else:
                status = "missing"
            summary = {"uses": len(sites), "calls": counts["call"], "reads": counts["read"],
                       "writes": counts["write"], "from_imports": counts["from_import"],
                       "client_calls": len(calls),
                       "top_level": sum(s["top_level"] for s in sites),
                       "import_time": sum(s["import_time"] for s in required),
                       "client_import_time": sum(s["import_time"] for s in client)}
            members[attr] = dict(summary, status=status, locations=sites)
            if status == "missing":
                issue = dict(summary, api=name + "." + attr)
                if calls:
                    missing.append(dict(issue, example=calls[0]))
                if summary["client_import_time"]:
                    import_missing.append(dict(issue, example=next(s for s in client if s["import_time"])))
                if summary["import_time"] > summary["client_import_time"]:
                    server_imports.append(dict(issue, example=next(
                        s for s in required if s["import_time"] and not s["client_possible"])))
        modules[name] = {
            "state": state, "dynamic": dynamic, "dir_size": len(names),
            "builtin": snapshot.get("builtin"), "source_module": snapshot.get("source_module"),
            "imports": scan.imports[name], "distinct": len(members),
            "calls": sum(x["calls"] for x in members.values()),
            "uses": sum(x["uses"] for x in members.values()),
            "status_counts": dict(Counter(x["status"] for x in members.values())),
            "members": members,
        }
    missing.sort(key=lambda r: (-r["client_calls"], -r["client_import_time"], r["api"]))
    import_missing.sort(key=lambda r: (-r["client_import_time"], -r["client_calls"], r["api"]))
    status = Counter()
    for module in modules.values():
        status.update(module["status_counts"])
    return {
        "summary": {
            "modules": len(modules),
            "loaded": sum(m["state"] == "loaded" for m in modules.values()),
            "distinct_members": sum(status.values()), "member_statuses": dict(status),
            "direct_calls": sum(m["calls"] for m in modules.values()),
            "client_missing_call_names": len(missing), "client_import_gaps": len(import_missing),
        },
        "modules": modules, "missing_calls": missing,
        "non_client_import_sites": server_imports,
        "missing_at_import": import_missing, "dynamic_accesses": scan.dynamic,
        "unknown_modules": [k for k, v in modules.items() if v["state"] != "loaded"],
        "partial_scans": scan.errors,
    }


def audit(source, inventory_path):
    inventory = {}
    snapshot = None
    if inventory_path.is_file():
        raw = inventory_path.read_bytes()
        inventory = json.loads(raw.decode("utf8"))
        if inventory.get("schema") != 1 or not isinstance(inventory.get("modules"), dict):
            raise ValueError("Expected the directory snapshot from x9_inventory.write_inventory")
        for record in inventory["modules"].values():
            if record.get("state") == "loaded" and not isinstance(record.get("members"), list):
                raise ValueError("Loaded module without a directory listing")
        snapshot = {"file": inventory_path.name, "sha256": hashlib.sha256(raw).hexdigest(),
                    "python": inventory.get("python"), "bits": inventory.get("bits")}
    manifest = source.parent / "manifest.json"
    expected = {}
    if manifest.is_file():
        expected = {row["path"]: row["sha256"] for row in json.loads(manifest.read_text("utf8"))["files"]}
    counts = Counter()
    scan = Scan()
    source_hash = hashlib.sha256()
    for folder in ("client", "common"):
        files = sorted((source / folder).rglob("*.py"))
        if not files:
            raise FileNotFoundError(source / folder)
        counts[folder] = len(files)
        for path in files:
            data = path.read_bytes()
            rel = path.relative_to(source).as_posix()
            digest = hashlib.sha256(data).hexdigest()
            if expected and expected.get(rel) != digest:
                raise ValueError("Recovered source does not match manifest: " + rel)
            source_hash.update((rel + "\0" + digest + "\n").encode("utf8"))
            if not RELEVANT.search(data):
                continue
            counts["tokenized"] += 1
            try:
                scan.file(rel, data.decode("utf-8-sig"))
            except UnicodeDecodeError as exc:
                scan.errors.append({"file": rel, "error": str(exc)})
    if expected:
        counts["manifest_checked"] = counts["client"] + counts["common"]
        expected_count = sum(p.startswith(("client/", "common/")) and p.endswith(".py")
                             for p in expected)
        if expected_count != counts["manifest_checked"]:
            raise ValueError("Incomplete recovered script tree")
    return dict(compare(scan, inventory), schema=1, inventory=snapshot, files=dict(counts),
                source_sha256=source_hash.hexdigest(), notes=[
                    "Sites count static references, not invocations during execution.",
                    "Direct calls include static import aliases. Only the first module member is compared.",
                    "Top level excludes indented suites. Import-time candidates include class bodies, defaults, decorators and conditional branches.",
                    "Client rankings exclude provably inactive BigWorld.component branches. guard_line is the nearest if/elif/else header.",
                    "Lexical token analysis does not evaluate branches, propagated values, dynamic imports or all shadowing and generator cases.",
                    "Dynamic accesses and unknown modules are excluded from the missing lists.",
                    "Listed means dir() included the name. It does not establish usability, signature, behavior or native implementation.",
                    "Missing means absent from the observed non-dynamic module directory in this snapshot, not a permanent engine limitation.",
                ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--inventory", type=Path, default=LOGS / "api-inventory.json")
    parser.add_argument("--output", type=Path, default=LOGS / "api-coverage.json")
    parser.add_argument("--limit", type=int, default=12)
    args = parser.parse_args()
    report = audit(args.source, args.inventory)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=True, indent=2), encoding="utf8")
    print("Files", report["files"], "partial", len(report["partial_scans"]),
          "dynamic sites", len(report["dynamic_accesses"]))
    print("Unknown modules", ", ".join(report["unknown_modules"]) or "none")
    if not report["inventory"]:
        print("No engine snapshot. Missing names cannot be confirmed.")
    for key in ("missing_calls", "missing_at_import"):
        print(key, len(report[key]))
        for item in report[key][:max(0, args.limit)]:
            example = item["example"]
            print(item["api"], "client calls", item["client_calls"], "import-time", item["client_import_time"],
                  "%s:%d" % (example["file"], example["line"]))
    return 1 if report["partial_scans"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
