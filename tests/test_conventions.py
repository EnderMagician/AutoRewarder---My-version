"""Convention checks for R1 (short_error), R2 (CSS vars / external URLs), R5 (JS classes)."""

import ast
import pathlib
import re
import unittest
from typing import Dict, List, Set, Tuple

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
GUI_DIR = REPO_ROOT / "gui"

R1_TARGETS = [
    REPO_ROOT / "src" / "api.py",
    REPO_ROOT / "src" / "dailytasks",
    REPO_ROOT / "src" / "search",
    REPO_ROOT / "src" / "emulator",
    REPO_ROOT / "src" / "stats",
    REPO_ROOT / "src" / "accounts",
    REPO_ROOT / "src" / "utils.py",
    REPO_ROOT / "AutoRewarder.py",
    REPO_ROOT / "AutoRewarder_CLI.py",
]

# Exception types exempted by R1:
_R1_FREE_EXC_NAMES = {
    "OSError",
    "FileNotFoundError",
    "PermissionError",
    "IsADirectoryError",
    "NotADirectoryError",
    "ValueError",
    "KeyError",
    "TypeError",
    "JSONDecodeError",
    "UnicodeDecodeError",
}

_SAFE_WRAPPER_NAMES = {"short_error", "redact"}

# Shrinking allowlists — emptied in Phase 3 & Phase 6.
R1_ALLOWLIST_FILES: Set[str] = set()

R2_UNDEFINED_VAR_ALLOWLIST: Set[str] = set()

R2_EXTERNAL_URL_ALLOWLIST: Set[str] = set()

# JS-only selector hooks and stateful marker classes queried by script.js / tests
# (no standalone visual style needed for these class names).
R5_ALLOWLIST_CLASSES: Set[str] = {
    # Button/label text slots queried via querySelector()
    "btn-label",
    "batch-btn-label",
    "stop-label",
    "refresh-label",
    # Schedule form field hooks read by save_settings() / refreshSummary()
    "schedule-advanced",
    "schedule-dashboard",
    "schedule-enabled",
    "schedule-queries-pc",
    "schedule-queries-mobile",
    "schedule-queries-per-hour",
    "schedule-run-duration",
    "schedule-run-time",
    "schedule-search-profile",
    # State marker classes toggled by JS and paired with ancestor selectors in CSS
    "active",
    "busy",
    "disabled",
    "expanded",
    "is-enabled",
    "is-hidden",
    "ready",
    "status-recorded",
    "warning",
    "without-result",
}


def _exc_type_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _handler_is_r1_free(handler: ast.ExceptHandler) -> bool:
    if handler.type is None:
        return False
    if isinstance(handler.type, ast.Tuple):
        types = list(handler.type.elts)
    else:
        types = [handler.type]
    if not types:
        return False
    return all(_exc_type_name(t) in _R1_FREE_EXC_NAMES for t in types)


def _uses_name(node: ast.AST, name: str) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id == name:
            return True
    return False


def _is_safe_call(node: ast.AST) -> bool:
    if isinstance(node, ast.Call):
        fn = node.func
        if isinstance(fn, ast.Name) and fn.id in _SAFE_WRAPPER_NAMES:
            return True
        if isinstance(fn, ast.Attribute) and fn.attr in _SAFE_WRAPPER_NAMES:
            return True
    return False


def find_r1_violations_in_source(
    source: str, filename: str = "<string>"
) -> List[Tuple[int, str]]:
    """Return (lineno, description) for R1 violations in Python source code."""
    tree = ast.parse(source, filename=filename)
    violations: List[Tuple[int, str]] = []

    class _Visitor(ast.NodeVisitor):
        def __init__(self, exc_name: str, safe_depth: int = 0) -> None:
            self.exc_name = exc_name
            self.safe_depth = safe_depth

        def visit_Call(self, node: ast.Call) -> None:
            if _is_safe_call(node):
                return
            # str(e)
            if (
                isinstance(node.func, ast.Name)
                and node.func.id == "str"
                and any(_uses_name(arg, self.exc_name) for arg in node.args)
            ):
                violations.append(
                    (node.lineno, f"str({self.exc_name}) outside short_error/redact")
                )
                return
            # "...".format(e)
            if isinstance(node.func, ast.Attribute) and node.func.attr == "format":
                all_args = list(node.args) + [kw.value for kw in node.keywords]
                if any(_uses_name(arg, self.exc_name) for arg in all_args):
                    violations.append(
                        (
                            node.lineno,
                            f".format() with {self.exc_name} outside short_error/redact",
                        )
                    )
                    return
            self.generic_visit(node)

        def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
            for value in node.values:
                if isinstance(value, ast.FormattedValue):
                    if _is_safe_call(value.value):
                        continue
                    if _uses_name(value.value, self.exc_name):
                        violations.append(
                            (
                                value.lineno,
                                f"f-string interpolates {self.exc_name} outside short_error/redact",
                            )
                        )
                    else:
                        self.visit(value.value)

        def visit_BinOp(self, node: ast.BinOp) -> None:
            if isinstance(node.op, (ast.Add, ast.Mod)):
                if not _is_safe_call(node.left) and not _is_safe_call(node.right):
                    if _uses_name(node.left, self.exc_name) or _uses_name(
                        node.right, self.exc_name
                    ):
                        # Avoid double-reporting inner str(e) if already matched by BinOp
                        op_sym = "+" if isinstance(node.op, ast.Add) else "%"
                        violations.append(
                            (
                                node.lineno,
                                f"'{op_sym}' formats {self.exc_name} outside short_error/redact",
                            )
                        )
                        return
            self.generic_visit(node)

    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            if not node.name or _handler_is_r1_free(node):
                continue
            visitor = _Visitor(node.name)
            for stmt in node.body:
                visitor.visit(stmt)

    # Deduplicate by (lineno, description)
    seen: Set[Tuple[int, str]] = set()
    out: List[Tuple[int, str]] = []
    for item in sorted(violations):
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _iter_r1_files() -> List[pathlib.Path]:
    files: List[pathlib.Path] = []
    for target in R1_TARGETS:
        if target.is_file() and target.suffix == ".py":
            files.append(target)
        elif target.is_dir():
            files.extend(sorted(target.rglob("*.py")))
    return files


def find_r2_undefined_css_vars(files_text: Dict[str, str]) -> Set[str]:
    """Return CSS custom property names referenced via var(--x) but never defined."""
    defined: Set[str] = set()
    used: Set[str] = set()
    def_re = re.compile(r"(--[A-Za-z0-9_-]+)\s*:")
    setprop_re = re.compile(r"setProperty\(\s*['\"](--[A-Za-z0-9_-]+)['\"]")
    var_re = re.compile(r"var\(\s*(--[A-Za-z0-9_-]+)")
    for name, text in files_text.items():
        if name.endswith(".css"):
            defined.update(def_re.findall(text))
        elif name.endswith(".html"):
            for style_block in re.findall(
                r"<style[^>]*>(.*?)</style>", text, re.S | re.I
            ):
                defined.update(def_re.findall(style_block))
        if name.endswith((".js", ".html")):
            defined.update(setprop_re.findall(text))
        used.update(var_re.findall(text))
    return used - defined


def find_r2_external_resources(files_text: Dict[str, str]) -> List[Tuple[str, str]]:
    """Return (filename, url) for http(s):// resource references in gui files."""
    hits: List[Tuple[str, str]] = []
    # Match <link href="https://...">, <script src="https://...">, <img src="https://...">, url(https://...), @import "https://..."
    patterns = [
        re.compile(
            r"""<(?:link|script|img|source)\b[^>]*?\b(?:href|src)\s*=\s*["'](https?://[^"']+)["']""",
            re.I,
        ),
        re.compile(r"""url\(\s*["']?(https?://[^"')]+)["']?\s*\)""", re.I),
        re.compile(r"""@import\s+(?:url\()?["']?(https?://[^"')]+)["']?""", re.I),
    ]
    for name, text in files_text.items():
        for pat in patterns:
            for match in pat.finditer(text):
                hits.append((name, match.group(1)))
    return hits


def find_r5_undefined_js_classes(css_text: str, js_text: str) -> Set[str]:
    """Return class names created via className/classList.add in JS lacking a CSS rule."""
    css_classes = set(re.findall(r"\.([A-Za-z_][A-Za-z0-9_-]*)", css_text))
    js_classes: Set[str] = set()
    # classList.add('foo', 'bar') / classList.toggle('foo')
    for m in re.finditer(r"classList\.(?:add|toggle)\(([^)]*)\)", js_text):
        args = m.group(1)
        # Only inspect first arg of toggle or all string literal args of add
        for lit in re.findall(r"""['"]([A-Za-z_][A-Za-z0-9_-]*)['"]""", args):
            js_classes.add(lit)
    # className = 'foo bar'
    for m in re.finditer(r"""\.className\s*=\s*['"]([^'"]+)['"]""", js_text):
        for tok in m.group(1).split():
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", tok):
                js_classes.add(tok)
    return js_classes - css_classes


_MR1_FORBIDDEN_NAMES = (
    "addEventListener",
    "dispatchEvent",
    "setTimeout",
    "setInterval",
    "requestAnimationFrame",
    "queueMicrotask",
    "MutationObserver",
    "ResizeObserver",
    "Worker",
    "SharedWorker",
    "localStorage",
    "sessionStorage",
    "indexedDB",
    "fetch",
    "XMLHttpRequest",
    "WebSocket",
    "EventSource",
    "sendBeacon",
    "history",
    "location",
)

_MR1_EVENT_PROP_RE = re.compile(
    r"\.\s*on(?:"
    r"click|dblclick|mouse\w*|pointer\w*|key\w*|touch\w*|focus\w*|blur|"
    r"change|input|submit|load|error|resize|scroll|wheel|contextmenu|"
    r"animation\w*|transition\w*|drag\w*|drop|copy|cut|paste|message|"
    r"beforeunload|unload|visibilitychange"
    r")\s*=(?!=)",
    re.I,
)

_MR1_CANVAS_CREATE_RE = re.compile(
    r"""\bdocument\.createElement\(\s*['"]canvas['"]\s*\)"""
)

_MR1_STRIP_COMMENTS_RE = re.compile(
    r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|//[^\n]*|/\*.*?\*/""",
    re.S,
)


def _strip_js_comments(js_text: str) -> str:
    return _MR1_STRIP_COMMENTS_RE.sub(
        lambda m: m.group(1) if m.group(1) is not None else " ", js_text
    )


def find_mr1_violations(js_text: str) -> List[str]:
    """Return descriptions of MR1 violations (events, timers, storage, network, DOM)."""
    code = _strip_js_comments(js_text)
    violations: List[str] = []
    for name in _MR1_FORBIDDEN_NAMES:
        if re.search(rf"\b{name}\b", code):
            violations.append(f"forbidden API: {name}")
    for m in _MR1_EVENT_PROP_RE.finditer(code):
        violations.append(f"event handler assignment: {m.group(0).strip()}")
    if re.search(r"\bwindow\.open\b", code):
        violations.append("forbidden API: window.open")
    code_no_canvas = _MR1_CANVAS_CREATE_RE.sub("", code)
    if re.search(r"\bdocument\b", code_no_canvas):
        violations.append(
            "forbidden DOM access: document (only document.createElement('canvas') is allowed)"
        )
    return violations


def _load_gui_texts() -> Dict[str, str]:
    out: Dict[str, str] = {}
    for path in sorted(GUI_DIR.rglob("*")):
        if path.is_file() and path.suffix.lower() in {".css", ".html", ".js"}:
            out[path.relative_to(REPO_ROOT).as_posix()] = path.read_text(
                encoding="utf-8", errors="replace"
            )
    return out


class ConventionTests(unittest.TestCase):
    def test_ac1_mr1_detector_catches_bad_and_accepts_good(self):
        bad_samples = [
            "el.addEventListener('click', fn);",
            "el.dispatchEvent(new Event('click'));",
            "setTimeout(fn, 10);",
            "setInterval(fn, 10);",
            "requestAnimationFrame(fn);",
            "queueMicrotask(fn);",
            "new MutationObserver(fn);",
            "new ResizeObserver(fn);",
            "new Worker('w.js');",
            "new SharedWorker('w.js');",
            "localStorage.getItem('k');",
            "sessionStorage.setItem('k', 'v');",
            "indexedDB.open('db');",
            "fetch('/x');",
            "new XMLHttpRequest();",
            "new WebSocket('ws://x');",
            "new EventSource('/s');",
            "navigator.sendBeacon('/b', 'x');",
            "history.pushState({}, '', '/');",
            "location.href = 'https://example.com';",
            "window.open('https://example.com');",
            "x.onclick = fn;",
            "window.onmessage = fn;",
            "const t = document.title;",
            "document.createElement('div');",
        ]
        for sample in bad_samples:
            with self.subTest(bad=sample):
                self.assertTrue(
                    find_mr1_violations(sample),
                    f"Expected MR1 violation for: {sample}",
                )

        good_samples = [
            "ctx.save();",
            "const cv = document.createElement('canvas');",
            'const cv = document.createElement("canvas");',
            "// Pure canvas; no DOM, no fetch, no document.title",
            "/* addEventListener, setTimeout mentioned only in comment */",
            "if (x === 1) ctx.restore();",
        ]
        for sample in good_samples:
            with self.subTest(good=sample):
                self.assertEqual(
                    [],
                    find_mr1_violations(sample),
                    f"Unexpected MR1 violation for: {sample}",
                )

    def test_ac2_mascot_and_enderman_mr1_compliance(self):
        for rel in ("mascot.js", "enderman.js"):
            path = GUI_DIR / rel
            with self.subTest(file=rel):
                self.assertTrue(path.is_file(), f"Missing gui/{rel}")
                violations = find_mr1_violations(path.read_text(encoding="utf-8"))
                self.assertEqual(
                    [], violations, f"MR1 violations in gui/{rel}: {violations}"
                )

    def test_ac3_r1_detector_catches_bad_and_accepts_good(self):
        bad_samples = [
            'try:\n pass\nexcept Exception as e:\n log(f"{e}")\n',
            'try:\n pass\nexcept Exception as e:\n log(f"{e!s}")\n',
            "try:\n pass\nexcept Exception as e:\n log(str(e))\n",
            'try:\n pass\nexcept Exception as e:\n log("x" + str(e))\n',
            'try:\n pass\nexcept Exception as e:\n log("%s" % e)\n',
            'try:\n pass\nexcept Exception as e:\n log("{}".format(e))\n',
        ]
        for sample in bad_samples:
            with self.subTest(sample=sample.strip()):
                self.assertTrue(
                    find_r1_violations_in_source(sample),
                    f"Expected R1 violation for: {sample}",
                )

        good_samples = [
            'try:\n pass\nexcept Exception as e:\n log(f"{short_error(e)}")\n',
            "try:\n pass\nexcept Exception as e:\n log(short_error(e))\n",
            "try:\n pass\nexcept Exception as e:\n log(redact(str(e)))\n",
            "try:\n pass\nexcept OSError as e:\n log(str(e))\n",
            'try:\n pass\nexcept (ValueError, KeyError, TypeError) as e:\n log(f"{e}")\n',
        ]
        for sample in good_samples:
            with self.subTest(sample=sample.strip()):
                self.assertEqual(
                    [],
                    find_r1_violations_in_source(sample),
                    f"Unexpected R1 violation for: {sample}",
                )

    def test_r1_repo_compliance(self):
        unexpected: List[str] = []
        for path in _iter_r1_files():
            rel = path.relative_to(REPO_ROOT).as_posix()
            if rel in R1_ALLOWLIST_FILES:
                continue
            hits = find_r1_violations_in_source(path.read_text(encoding="utf-8"), rel)
            for lineno, desc in hits:
                unexpected.append(f"{rel}:{lineno}: {desc}")
        self.assertEqual([], unexpected, "R1 violations:\n" + "\n".join(unexpected))

    def test_ac4_r2_detector_catches_undefined_var_and_external_font(self):
        sample = {
            "a.css": ".x { color: var(--nope); }",
            "a.html": '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Jersey+15">',
        }
        self.assertIn("--nope", find_r2_undefined_css_vars(sample))
        ext = find_r2_external_resources(sample)
        self.assertTrue(any("fonts.googleapis.com" in url for _, url in ext))

    def test_r2_repo_compliance(self):
        texts = _load_gui_texts()
        undef = find_r2_undefined_css_vars(texts) - R2_UNDEFINED_VAR_ALLOWLIST
        self.assertEqual(set(), undef, f"Undefined CSS vars in gui/: {sorted(undef)}")
        ext = [
            (f, u)
            for f, u in find_r2_external_resources(texts)
            if u not in R2_EXTERNAL_URL_ALLOWLIST
        ]
        self.assertEqual([], ext, f"External http(s) resources in gui/: {ext}")

    def test_ac5_r5_detector_catches_unknown_js_class(self):
        css = ".known { color: red; }"
        js = "el.classList.add('known'); el.classList.add('phantom-class');"
        self.assertEqual({"phantom-class"}, find_r5_undefined_js_classes(css, js))

    def test_r5_repo_compliance(self):
        texts = _load_gui_texts()
        css_parts = [v for k, v in texts.items() if k.endswith(".css")]
        js_parts = [v for k, v in texts.items() if k.endswith(".js")]
        for k, v in texts.items():
            if k.endswith(".html"):
                css_parts.extend(
                    re.findall(r"<style[^>]*>(.*?)</style>", v, re.S | re.I)
                )
                js_parts.extend(
                    re.findall(
                        r"<script(?![^>]*src=)[^>]*>(.*?)</script>", v, re.S | re.I
                    )
                )
        missing = (
            find_r5_undefined_js_classes("\n".join(css_parts), "\n".join(js_parts))
            - R5_ALLOWLIST_CLASSES
        )
        self.assertEqual(
            set(), missing, f"JS classes without CSS rule: {sorted(missing)}"
        )

    def test_ah7_guide_names_only_settings_that_exist(self):
        # Every "Settings → Section → Name" in the docs must be on the page.
        page = (GUI_DIR / "index.html").read_text(encoding="utf-8")
        sections = set(re.findall(r'data-sec="\d"[^>]*>([^<]+)</button>', page))
        names = set(re.findall(r"<b>([^<]+)</b></label>", page))
        self.assertEqual(6, len(sections))
        found = 0
        for doc in ("USER_GUIDE.md", "README.md"):
            text = (REPO_ROOT / doc).read_text(encoding="utf-8")
            for path in re.findall(r"\*\*Settings → ([^*]+)\*\*", text):
                section, *rest = [part.strip() for part in path.split("→")]
                found += 1
                self.assertIn(section, sections, f"{doc}: {path}")
                if rest and not rest[0].startswith("("):
                    self.assertIn(rest[0], names, f"{doc}: {path}")
            for gone in (
                "Get an API key",
                "Custom…",
                "About page",
                "Model Picker",
                "Unsaved-change",
                "Enable Background Auto-Run",
                "the **Start** button",
            ):
                self.assertNotIn(gone, text, doc)
        self.assertGreater(found, 8)


if __name__ == "__main__":
    unittest.main()
