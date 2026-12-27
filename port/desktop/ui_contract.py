"""Read the X9 UI call sites and check the published template factory offline.

    python -B port/desktop/ui_contract.py --root D:/WildFire --compile --output ui.json

build_contract(root) returns JSON-compatible data. No X9 module is imported.
The optional x86 check compiles original Python 2 sources in the isolated
compiler host. Static call sites include branches which may never run.
"""
import argparse
import ast
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
CLIENT = Path("research/ENTITIES_PY/client")
LOGIN = "LoginNewMultiLoginDlg"
EXTERNAL = ("xngui", "gridCommon", "commonui")
ANCHORS = "LEFT_TOP MIDDLE_BOTTOM CENTER LEFT_BOTTOM RIGHT_BOTTOM LEFT_MIDDLE RIGHT_MIDDLE MIDDLE_TOP RIGHT_TOP SIDE".split()


def parse_source(path):
    """Keep original line numbers when reading legacy statements with Python 3."""
    text = path.read_text("utf-8-sig")
    try:
        return ast.parse(text, str(path))
    except SyntaxError:
        # Analysis copy only. The compiler always receives the original bytes.
        text = re.sub(r"\b(\d+)L\b", r"\1", text)
        text = re.sub(r"(?m)^([ \t]*)(print|exec)[ \t]+(?=[^( \t])", r"\1pass # ", text)
        text = re.sub(r"(?m)^([ \t]*)except (.*), (\w+):$", r"\1except \2 as \3:", text)
        text = re.sub(r"(?m)^([ \t]*)raise ([A-Za-z_.]+),", r"\1raise \2 # ", text)
        # guis/xngui.py::XContainer.__coord_set takes one unpacked pair.
        text = text.replace("def __coord_set(self, (x, y)):", "def __coord_set(self, xy):")
        return ast.parse(text, str(path))


def definitions(tree, kind=ast.FunctionDef):
    return {node.name: node for node in tree.body if isinstance(node, kind)}


def calls(tree):
    return sorted((node for node in ast.walk(tree) if isinstance(node, ast.Call)),
                  key=lambda node: (node.lineno, node.col_offset))


def literal(node):
    return node.value if isinstance(node, ast.Constant) else None


def enums(tree):
    # SRC: guis/xnui.py::make_type, get_anchor and module-level constants.
    values = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.targets[0], ast.Name):
            continue
        name, expr = node.targets[0].id, node.value
        if name == "_layout_type" or name in ANCHORS or name.startswith(("msg_", "FLAG_", "LAYOUT_")):
            if name in ("LAYOUT_TYPES", "LAYOUT_TYPES_R"):
                continue
            if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
                value = values[expr.left.id] + literal(expr.right)
            elif isinstance(expr, ast.Call) and ast.unparse(expr.func) == "make_type":
                values["_layout_type"] += 1
                value = values["_layout_type"]
            elif name == "LAYOUT_NONE":
                value = None
            else:
                value = ast.literal_eval(expr)
            values[name] = value
    messages = {k: v for k, v in values.items() if k.startswith("msg_")}
    aliases = defaultdict(list)
    for name, value in messages.items():
        aliases[str(value)].append(name)
    return {"messages": messages, "message_names": dict(aliases),
            "anchors": {k: values[k] for k in ANCHORS},
            "flags": {k: v for k, v in values.items() if k.startswith("FLAG_")},
            "layout": {k: v for k, v in values.items() if k.startswith("LAYOUT_")}}


def formats(expr, local):
    """Extract the format string, preserving case, quotes and fixed sentinels."""
    if isinstance(expr, ast.Name) and expr.id in local:
        return local[expr.id]
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Mod):
        expr = expr.left
    if isinstance(literal(expr), str):
        return {expr.value}
    if isinstance(literal(expr), int):
        return {str(expr.value)}
    return {"<" + ast.unparse(expr) + ">"}


class NativeCalls(ast.NodeVisitor):
    """Record argument alternatives at each call, including if/else assignments."""

    def __init__(self, owner, fn, out, widget):
        self.owner, self.out, self.widget = owner, out, widget
        self.where = owner + "." + fn.name
        self.local = {}
        self.kinds = []
        self.discard = {n.value for n in ast.walk(fn) if isinstance(n, ast.Expr)}
        self.visit(fn)

    def visit_Assign(self, node):
        self.visit(node.value)
        for target in node.targets:
            if isinstance(target, ast.Name):
                self.local[target.id] = formats(node.value, self.local)
                if target.id == "inst_name" and isinstance(node.value, ast.Subscript):
                    self.kinds = ast.literal_eval(node.value.value)

    def visit_If(self, node):
        self.visit(node.test)
        before = self.local.copy()
        for item in node.body:
            self.visit(item)
        yes, self.local = self.local, before
        for item in node.orelse:
            self.visit(item)
        for key, value in yes.items():
            self.local[key] = value | self.local.get(key, set())

    def visit_Call(self, node):
        self.generic_visit(node)
        if not isinstance(node.func, ast.Attribute):
            return
        receiver, method = ast.unparse(node.func.value), node.func.attr
        args = node.args
        site = {"source": self.where, "line": node.lineno}
        if receiver == "C_ui":
            self.out["api"][method].append(dict(site, args=list(map(ast.unparse, args))))
            if method == "create":
                self.out["create"] = dict(site, args=list(map(ast.unparse, args)),
                                           msg=[int(msg) for msg in sorted(formats(args[5], self.local))])
        if method == "do_command":
            args = args[int(receiver == "C_ui"):]
            name = literal(args[0])
            if name is None:
                self.out["forwarders"].append(dict(site, args=list(map(ast.unparse, args))))
                return
            key = "commands" if isinstance(name, str) else "numeric_commands"
            forms = sorted(formats(args[1], self.local)) if len(args) > 1 else [""]
            self.out[key][str(name)].append(dict(site, formats=forms, used=node not in self.discard))
        if method != "__init__" or not self.widget or self.where != self.owner + ".__init__":
            return
        if receiver.startswith("super("):
            receiver = self.widget["bases"][0]
        else:
            args = args[1:]  # explicit XObject.__init__(self, ...)
        if receiver not in ("XObject", "XClick") or len(args) < 5:
            return
        kinds = [literal(args[1])]
        if kinds == [None]:
            # XPanel and XDialog use ['2D kind', '3D kind'][use_3d].
            if not isinstance(args[1], ast.Name) or args[1].id != "inst_name":
                return
            kinds = self.kinds
        self.widget["create"] = dict(site, kinds=kinds, formats=sorted(formats(args[2], self.local)),
                                     x=ast.unparse(args[3]), y=ast.unparse(args[4]))


def dispatch(fn, messages):
    """Retain message comparisons and guards, including distinct numeric aliases."""
    rows = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.If):
            continue
        names = sorted({n.id for n in ast.walk(node.test)
                        if isinstance(n, ast.Name) and n.id in messages})
        if names:
            targets = {ast.unparse(call.func) for stmt in node.body for call in calls(stmt)}
            rows.append(dict(line=node.lineno, messages=names, guard=ast.unparse(node.test),
                             calls=sorted(t for t in targets if t.startswith("self."))))
    return sorted(rows, key=lambda row: row["line"])


def native_contract(tree):
    out = dict(enums(tree), widgets={}, api=defaultdict(list), commands=defaultdict(list),
               numeric_commands=defaultdict(list), forwarders=[], dispatch={})
    classes = definitions(tree, ast.ClassDef)
    for name, cls in classes.items():
        methods = definitions(cls)
        widget = {"bases": list(map(ast.unparse, cls.bases))}
        if "__init__" in methods:
            widget["signature"] = ast.unparse(methods["__init__"].args)
        if "on_message" in methods:
            out["dispatch"][name] = dispatch(methods["on_message"], out["messages"])
        for fn in methods.values():
            NativeCalls(name, fn, out, widget)
        out["widgets"][name] = widget
    for fn in definitions(tree).values():
        NativeCalls("xnui", fn, out, None)
    for key in ("commands", "numeric_commands", "api"):
        out[key] = dict(sorted(out[key].items()))
    # Preserve case, fixed values (e.g. flags=-1) and string keys containing
    # numeric substitutions. The wrapper quotes msg='%d' and enable='%d'.
    forms = {fmt for rows in out["commands"].values() for site in rows for fmt in site["formats"]}
    forms.update(fmt for widget in out["widgets"].values()
                 for fmt in widget.get("create", {}).get("formats", ()))
    out["fields"] = {fmt: dict(re.findall(r"(\w+)=('[^']*'|[^ \t]+)", fmt))
                     for fmt in sorted(forms) if fmt and not fmt.startswith("<")}
    return out


def hierarchy(classes, name):
    """Declared bases first, for finding inherited wrapper constructors."""
    if name not in classes:
        return
    yield name
    for base in classes[name].bases:
        yield from hierarchy(classes, ast.unparse(base))


def signature_issue(fn, call, skip=0):
    """Check the explicit Python 2 arguments counted by scan_template."""
    spec = fn.args
    names = [arg.arg for arg in spec.args[1:]]
    argc = len(call.args) - skip
    if argc > len(names) and not spec.vararg:
        return "too many arguments"
    supplied = set(names[:argc])
    for kw in call.keywords:
        if kw.arg in supplied or (kw.arg not in names and not spec.kwarg):
            return "duplicate or unknown keyword " + kw.arg
        supplied.add(kw.arg)
    missing = set(names[:len(names) - len(spec.defaults)]) - supplied
    if missing:
        return "missing " + ", ".join(sorted(missing))
    return None


def constructors(tree):
    classes = definitions(tree, ast.ClassDef)
    inits = {k: definitions(v).get("__init__") for k, v in classes.items()}
    result = {}
    for name in classes:
        fn = next((inits[n] for n in hierarchy(classes, name) if inits[n]), None)
        if fn:
            result[name] = fn
    return result


def login_node(call, name, kind):
    # Keep symbols and coordinates, never export text fields or account values.
    result = {"name": name, "widget": kind, "line": call.lineno,
              "parent": ast.unparse(call.args[0])}
    for key, expr in zip(("x", "y"), call.args[1:3]):
        try:
            result[key] = ast.literal_eval(expr)
        except ValueError:
            result[key] = ast.unparse(expr)
    result["resources"] = sorted(
        {n.attr for n in ast.walk(call) if isinstance(n, ast.Attribute)
         and isinstance(n.value, ast.Name) and n.value.id == "rc"} |
        {n.value for n in ast.walk(call) if isinstance(literal(n), str)
         and re.fullmatch("[A-Z][A-Z_0-9]+", n.value)})
    return result


def scan_template(cls, constructors, out):
    name = cls.name
    login = out["login"] if name == LOGIN else None
    base = ast.unparse(cls.bases[0])
    known = {"self": base.split(".")[-1]}
    assigned = {n.value: ast.unparse(n.targets[0]) for n in ast.walk(cls)
                if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)}
    for call in calls(cls):
        if not isinstance(call.func, ast.Attribute):
            continue
        recv, kind = ast.unparse(call.func.value), call.func.attr
        loc = f"{name}:{call.lineno}"
        if recv == "factory":
            out["factory"]["calls"][kind] += 1
            if kind == "get_child_ui":
                out["factory"]["children"].append(dict(source=loc, args=list(map(ast.unparse, call.args))))
        if recv.startswith("self"):
            out["methods"][kind] += 1
            if login is not None:
                login["methods"][known.get(recv, recv) + "." + kind] += 1
        root_init = kind == "__init__" and (recv.startswith("super(") or recv == base)
        if root_init:
            recv, kind = base.split(".", 1)
            out["factory"]["bases"][base] += 1
            if login is not None:
                login["init"] = list(map(ast.unparse, call.args))
        elif recv == "xnui" and kind == "get_anchor":
            out["factory"]["anchors"][ast.unparse(call)] += 1
            continue
        elif recv in EXTERNAL:
            out["external"][recv + "." + kind] += 1
        elif recv != "xnui":
            continue
        else:
            out["controls"][kind] += 1
            target = assigned.get(call, "")
            if login is not None:
                item = login_node(call, target, kind)
                if item["parent"] not in known:
                    out["errors"].append(f"{loc} unknown parent {item['parent']}")
                login["nodes"].append(item)
                login["controls"][kind] += 1
            if target:
                known[target] = kind
        if recv not in constructors:
            continue
        if kind not in constructors[recv]:
            out["errors"].append(f"{loc} no {recv}.{kind} constructor")
        elif any(isinstance(a, ast.Starred) for a in call.args) or any(
                kw.arg is None for kw in call.keywords):
            out["dynamic"].append(loc)
        else:
            issue = signature_issue(constructors[recv][kind], call,
                                    int(root_init and not ast.unparse(call.func.value).startswith("super(")))
            if issue:
                out["errors"].append(f"{loc} {recv}.{kind} {issue}")
            else:
                out["checked"] += 1
                out["checked_by_module"][recv] += 1
    if login is not None:
        for node in ast.walk(cls):
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Attribute):
                target = node.targets[0]
                if target.attr.startswith("event_"):
                    login["events"][ast.unparse(target)] = ast.unparse(node.value)
        handlers = set(login["events"].values())
        login["handlers"] = {fn.name: dict(source=LOGIN, line=fn.lineno) for fn in definitions(cls).values()
                             if "self." + fn.name in handlers}


def property_accessors(classes):
    result = {}
    for owner, cls in classes.items():
        for n in cls.body:
            if not isinstance(n, ast.Assign) or not isinstance(n.targets[0], ast.Name):
                continue
            if not isinstance(n.value, ast.Call) or ast.unparse(n.value.func) != "property":
                continue
            for arg, mode in zip(n.value.args, (ast.Load, ast.Store)):
                if isinstance(arg, ast.Name):
                    result[owner, n.targets[0].id, mode] = arg.id
    return result


def login_priority(classes, panel, out):
    """Statically trace explicit wrapper calls and simple property access.

    Only UI receivers are followed on the LogonPanel side. Runtime overrides,
    third-party helpers, conditional callbacks and dynamic imports may differ.
    """
    login = out["login"]
    panel_methods = definitions(panel)
    for target in login["events"].values():
        handler = target.removeprefix("self.")
        if handler in panel_methods:
            login["handlers"][handler] = dict(source=panel.name, line=panel_methods[handler].lineno)
        if handler not in login["handlers"]:
            out["errors"].append(f"{LOGIN} missing event handler {target}")
    methods = {k: definitions(c) for k, c in classes.items()}
    accessors = property_accessors(classes)
    known = {node["name"]: node["widget"] for node in login["nodes"]}
    known["self"] = "XDialog"
    pending = [(kind, "__init__") for kind in set(known.values())]
    pending.extend(tuple(name.split(".", 1)) for name in login["methods"])

    def properties(fn, receivers):
        for node in ast.walk(fn):
            if not isinstance(node, ast.Attribute) or not isinstance(node.value, (ast.Attribute, ast.Name)):
                continue
            owner = receivers.get(ast.unparse(node.value))
            if owner:
                for cls in hierarchy(classes, owner):
                    accessor = accessors.get((cls, node.attr, type(node.ctx)))
                    if accessor:
                        pending.append((owner, accessor))
                        break

    for fn in ("__init__", "init_ui", "init_edit_hover", "change_input_mode", "change_to_openid_mode"):
        if fn not in panel_methods:
            continue
        method = panel_methods[fn]
        properties(method, known)
        for call in calls(method):
            target = ast.unparse(call.func)
            if target.startswith("xnui."):
                login["panel_controls"][call.func.attr] += 1
                pending.append((call.func.attr, "__init__"))
            elif target == "guiManager.get_ui" and isinstance(literal(call.args[0]), str):
                login["panel_ui"].append(literal(call.args[0]))
            elif isinstance(call.func, ast.Attribute):
                owner = known.get(ast.unparse(call.func.value))
                if owner:
                    pending.append((owner, call.func.attr))
    visited = set()
    used = set()
    while pending:
        owner, method = pending.pop()
        if (owner, method) in visited:
            continue
        visited.add((owner, method))
        defining = next((k for k in hierarchy(classes, owner) if method in methods[k]), None)
        if not defining:
            continue
        used.add(defining + "." + method)
        fn = methods[defining][method]
        properties(fn, {"self": owner})
        for call in calls(fn):
            target = ast.unparse(call.func)
            if target in classes:
                pending.append((target, "__init__"))
            if not isinstance(call.func, ast.Attribute):
                continue
            recv, attr = ast.unparse(call.func.value), call.func.attr
            if recv == "self":
                pending.append((owner, attr))
            elif recv in classes:
                pending.append((recv, attr))
            elif recv.startswith("super("):
                for parent in classes[defining].bases:
                    pending.append((ast.unparse(parent), attr))
    for key in ("commands", "api"):
        login[key] = sorted(name for name, sites in out[key].items()
                            if any(s["source"] in used for s in sites))
    login["command_sources"] = {key: sorted({s["source"] for s in out["commands"][key]
                                             if s["source"] in used}) for key in login["commands"]}
    login["creates"] = sorted({kind for name, method in visited if method == "__init__"
                               for kind in out["widgets"].get(name, {}).get("create", {}).get("kinds", [])})


def compile_sources(client, sources, out):
    sys.path.insert(0, str(HERE.parent))
    try:
        from native_python import compile_batch, normalized_source
    finally:
        sys.path.pop(0)
    out["compiled_x86"] = 0
    for offset in range(0, len(sources), 64):
        paths = sources[offset:offset + 64]
        rows = compile_batch([normalized_source(path.read_bytes()) for path in paths], "x86")
        for path, row in zip(paths, rows, strict=True):
            if row.startswith("ok "):
                out["compiled_x86"] += 1
            else:
                out["errors"].append(f"{path.relative_to(client)} {row}")


def build_contract(root, compile_x86=False):
    client = Path(root) / CLIENT
    xnui = client / "guis/xnui.py"
    proxy = client / "guis/factory.py"
    panel = client / "guis/logon/logonpanel.py"
    tree = parse_source(xnui)
    out = native_contract(tree)
    out.update(errors=[], checked=0, checked_by_module=Counter(), dynamic=[],
               controls=Counter(), external=Counter(), methods=Counter(),
               login=dict(controls=Counter(), methods=Counter(), events={}, handlers={}, nodes=[],
                          panel_controls=Counter(), panel_ui=[]))
    classes = definitions(tree, ast.ClassDef)
    extra = {k: client / ("guis/" + k.lower() + ".py") for k in EXTERNAL}
    signatures = {k: constructors(parse_source(path)) for k, path in extra.items()}
    signatures["xnui"] = constructors(tree)
    # SRC: guis/factory.py::Proxy.__getattr__ resolves lower-case module keys,
    # then gets the exact class name. Preview overrides are disabled in release.
    factory = definitions(parse_source(proxy), ast.ClassDef)["Proxy"]
    factory_methods = definitions(factory)
    constants = (client / "clientconst.py").read_text("utf-8-sig")
    paths = {key: ast.literal_eval(value) for key, value in re.findall(
        r"(?m)^(UI_FACTORY_(?:MODULE_)?PATH2?)\s*=\s*('[^']+')", constants)}
    directory = client / paths["UI_FACTORY_MODULE_PATH"].replace(".", "/")
    if paths["UI_FACTORY_PATH"] != "entities/client/" + directory.relative_to(client).as_posix():
        out["errors"].append("ClientConst module path and release resource path disagree")
    files = sorted(directory.glob("*.py"))
    index = {}
    out["factory"] = dict(paths=paths, classes=index, calls=Counter(), bases=Counter(), children=[],
                          anchors=Counter(), proxy={key: factory_methods[key].lineno
                                                  for key in ("__getattr__", "get_child_ui", "regist_ui_inherit")})
    for path in files:
        if path.stem == "__init__":
            continue
        matches = [cls for key, cls in definitions(parse_source(path), ast.ClassDef).items()
                   if key.lower() == path.stem.lower()]
        if len(matches) != 1 or matches[0].name in index:
            out["errors"].append(f"{path.name} missing or ambiguous template class")
            continue
        cls = matches[0]
        index[cls.name] = path.stem
        scan_template(cls, signatures, out)
    for requested in sorted(set(out["factory"]["calls"]) - {"get_child_ui"} - set(index)):
        out["errors"].append("missing factory." + requested)
    for ref in out["factory"]["children"]:
        child = ast.literal_eval(ref["args"][1])
        if child not in index:
            out["errors"].append(f"{ref['source']} missing fallback factory.{child}")
    panel_class = definitions(parse_source(panel), ast.ClassDef)["LogonPanel"]
    if LOGIN not in index or not any(ast.unparse(b) == "factory." + LOGIN for b in panel_class.bases):
        out["errors"].append("LogonPanel template binding missing")
    out["login"]["panel_api"] = [
        dict(source="LogonPanel." + fn.name, line=call.lineno, name=call.func.attr, argc=len(call.args))
        for fn in definitions(panel_class).values() for call in calls(fn)
        if isinstance(call.func, ast.Attribute) and ast.unparse(call.func.value) == "C_ui"]
    login_priority(classes, panel_class, out)
    if compile_x86:
        compile_sources(client, [xnui, proxy, panel, *extra.values()] + files, out)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=os.environ.get("WF_ROOT", HERE.parents[1]))
    parser.add_argument("--compile", action="store_true", help="check using the x86 CPython 2.7 compiler host")
    parser.add_argument("--output", type=Path, help="write full UTF-8 JSON map, print summary only")
    args = parser.parse_args()
    out = build_contract(args.root, args.compile)
    data = json.dumps(out, indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(data + "\n", "utf-8")
        print(json.dumps(dict(templates=len(out["factory"]["classes"]), checked=out["checked"],
                              commands=len(out["commands"]), api=len(out["api"]),
                              login_controls=len(out["login"]["nodes"]), compiled_x86=out.get("compiled_x86"),
                              errors=len(out["errors"]), first_errors=out["errors"][:8])))
    else:
        print(data)
    return int(bool(out["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
