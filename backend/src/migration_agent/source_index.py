"""Index local imports and model inheritance without importing source modules."""

import ast
from collections import deque
from dataclasses import dataclass
from pathlib import PurePosixPath


@dataclass(frozen=True)
class SourceLocation:
    path: str
    line: int
    symbol: str
    role: str


@dataclass(frozen=True)
class ImportLink:
    path: str
    line: int
    target: str
    module: str


@dataclass(frozen=True)
class ContextFile:
    path: str
    role: str
    reasons: tuple[str, ...]
    related_paths: tuple[str, ...]


def import_module(node: ast.ImportFrom, package: str) -> str | None:
    """Resolve relative import syntax using package names, never runtime imports."""
    if not node.level:
        return node.module or ""
    parts = package.split(".") if package else []
    if node.level > len(parts):
        return None
    prefix = parts[: len(parts) - node.level + 1]
    return ".".join(prefix + ([node.module] if node.module else []))


class Bindings(ast.NodeVisitor):
    """Collect bindings for one scope; conflicts and conditional bindings stay unknown."""

    def __init__(self, module="", package="", *, module_scope=False):
        self.module = module
        self.package = package
        self.module_scope = module_scope
        self.names: dict[str, str | None] = {}
        self.locations: dict[str, ast.AST] = {}

    def bind(self, name: str, symbol: str | None = None, node=None):
        if name in self.names and self.names[name] != symbol:
            self.names[name] = None
        else:
            self.names[name] = symbol
        if node is not None:
            self.locations[name] = node

    def visit_Import(self, node):
        for alias in node.names:
            self.bind(
                alias.asname or alias.name.split(".")[0],
                alias.name if alias.asname else alias.name.split(".")[0],
                node,
            )

    def visit_ImportFrom(self, node):
        module = import_module(node, self.package)
        for alias in node.names:
            if alias.name == "*":
                self.bind("*", node=node)
            else:
                symbol = f"{module}.{alias.name}" if module else None
                self.bind(alias.asname or alias.name, symbol, node)

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.bind(node.id, node=node)

    def visit_FunctionDef(self, node):
        self.bind(node.name, node=node)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        symbol = f"{self.module}.{node.name}" if self.module_scope and self.module else None
        # Repeated class definitions are ambiguous even when their names match.
        if node.name in self.names:
            symbol = None
        self.bind(node.name, symbol, node)

    def visit_Lambda(self, node):
        pass

    def visit_ExceptHandler(self, node):
        if node.name:
            self.bind(node.name)
        self.generic_visit(node)

    def visit_Global(self, node):
        for name in node.names:
            self.bind(name)

    visit_Nonlocal = visit_Global

    def visit_MatchAs(self, node):
        if node.name:
            self.bind(node.name)
        self.generic_visit(node)

    visit_MatchStar = visit_MatchAs

    def visit_MatchMapping(self, node):
        if node.rest:
            self.bind(node.rest)
        self.generic_visit(node)

    def visit_ListComp(self, node):
        pass

    visit_SetComp = visit_ListComp
    visit_DictComp = visit_ListComp
    visit_GeneratorExp = visit_ListComp

    def visit_If(self, node):
        conditional = Bindings(self.module, self.package, module_scope=self.module_scope)
        conditional.generic_visit(node)
        for name in conditional.names:
            self.bind(name)

    visit_Try = visit_If
    visit_TryStar = visit_If
    visit_For = visit_If
    visit_AsyncFor = visit_If
    visit_While = visit_If
    visit_With = visit_If
    visit_AsyncWith = visit_If
    visit_Match = visit_If


def expression_symbol(node, bindings):
    if "*" in bindings:
        return None
    if isinstance(node, ast.Name):
        return bindings.get(node.id)
    if isinstance(node, ast.Attribute):
        parent = expression_symbol(node.value, bindings)
        return f"{parent}.{node.attr}" if parent else None
    if isinstance(node, ast.Subscript):
        return expression_symbol(node.value, bindings)
    return None


class SourceIndex:
    """Resolve unique root/src modules, re-exports and undecorated top-level models."""

    MODEL_BASES = {"pydantic.BaseModel", "pydantic.generics.GenericModel", "pydantic.BaseSettings"}

    def __init__(self, trees: dict[str, ast.Module], *, root_name: str = ""):
        self.trees = trees
        self.modules: dict[str, str] = {}
        self.path_modules: dict[str, str] = {}
        self.packages: dict[str, str] = {}
        self.bindings: dict[str, Bindings] = {}
        self.classes: dict[str, tuple[str, ast.ClassDef]] = {}
        self.issues: list[dict] = []
        self.links: list[ImportLink] = []
        candidates: dict[str, list[str]] = {}
        root_package = "__init__.py" in trees
        # An analyzed package itself needs a name for its relative imports.
        for path in trees:
            parts = list(PurePosixPath(path).with_suffix("").parts)
            if len(parts) > 1 and parts[0] == "src" and not root_package:
                parts.pop(0)
            if parts[-1] == "__init__":
                parts.pop()
            if root_package and root_name.isidentifier():
                parts.insert(0, root_name)
            module = ".".join(parts)
            if module and all(part.isidentifier() for part in parts):
                candidates.setdefault(module, []).append(path)
        for module, paths in sorted(candidates.items()):
            if len(paths) != 1:
                self.issues.append(
                    {
                        "path": ", ".join(paths),
                        "kind": "ambiguous_module",
                        "message": f"Multiple files provide {module}; resolution skipped.",
                    }
                )
                continue
            self.modules[module] = paths[0]
        self._build()

    def _build(self):
        for module, path in self.modules.items():
            self.path_modules[path] = module
            package = (
                module if PurePosixPath(path).name == "__init__.py" else module.rpartition(".")[0]
            )
            self.packages[path] = package
            bindings = Bindings(module, package, module_scope=True)
            for node in self.trees[path].body:
                bindings.visit(node)
            self.bindings[module] = bindings
            for node in self.trees[path].body:
                symbol = f"{module}.{getattr(node, 'name', '')}"
                if (
                    isinstance(node, ast.ClassDef)
                    and not node.decorator_list
                    and bindings.names.get(node.name) == symbol
                    and "*" not in bindings.names
                ):
                    self.classes[symbol] = (path, node)
        link_keys = {(link.path, link.line, link.target, link.module) for link in self.links}
        for path, tree in self.trees.items():
            package = self.packages.get(path, "")
            for node in ast.walk(tree):
                modules = []
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    base = import_module(node, package)
                    if base:
                        modules = [base] + [f"{base}.{alias.name}" for alias in node.names]
                for module in modules:
                    target = self.module_path(module)
                    if target and target != path:
                        link = ImportLink(path, node.lineno, target, module)
                        key = (link.path, link.line, link.target, link.module)
                        if key not in link_keys:
                            link_keys.add(key)
                            self.links.append(link)
        self.links.sort(key=lambda link: (link.path, link.line, link.target, link.module))

    def module_path(self, symbol):
        while symbol:
            if symbol in self.modules:
                return self.modules[symbol]
            symbol = symbol.rpartition(".")[0]
        return None

    def canonical(self, symbol, seen=frozenset()):
        """Return a canonical symbol plus the local import/re-export evidence."""
        if not symbol or symbol in seen or len(seen) >= 64:
            return None, ()
        if symbol in self.classes:
            path, node = self.classes[symbol]
            return symbol, (SourceLocation(path, node.lineno, symbol, "definition"),)
        parts = symbol.split(".")
        for boundary in range(len(parts) - 1, 0, -1):
            module = ".".join(parts[:boundary])
            if module not in self.bindings:
                continue
            bindings = self.bindings[module]
            name = parts[boundary]
            target = bindings.names.get(name) if "*" not in bindings.names else None
            if target and target != f"{module}.{name}":
                suffix = ".".join(parts[boundary + 1 :])
                resolved, evidence = self.canonical(
                    target + (f".{suffix}" if suffix else ""), seen | {symbol}
                )
                node = bindings.locations[name]
                location = SourceLocation(self.modules[module], node.lineno, symbol, "import")
                return resolved, (location,) + evidence
            # A known local module's unknown export is never assumed to be external.
            if name in bindings.names or "*" in bindings.names:
                return None, ()
        if self.module_path(symbol):
            return None, ()
        return symbol, ()

    def model(self, symbol, seen=frozenset()):
        canonical, evidence = self.canonical(symbol)
        if canonical in self.MODEL_BASES and not self.module_path(canonical):
            return canonical, evidence
        if canonical not in self.classes or canonical in seen or len(seen) >= 64:
            return None, ()
        path, node = self.classes[canonical]
        bindings = self.bindings[self.path_modules[path]].names
        for base in node.bases:
            base_symbol = expression_symbol(base, bindings)
            resolved, base_evidence = self.model(base_symbol, seen | {canonical})
            if resolved:
                root = base.value if isinstance(base, ast.Subscript) else base
                while isinstance(root, ast.Attribute):
                    root = root.value
                location = self.bindings[self.path_modules[path]].locations.get(
                    root.id if isinstance(root, ast.Name) else ""
                )
                if isinstance(location, (ast.Import, ast.ImportFrom)):
                    base_evidence = (
                        SourceLocation(path, location.lineno, base_symbol, "import"),
                    ) + base_evidence
                return canonical, tuple(dict.fromkeys(evidence + base_evidence))
        return None, ()

    def model_definitions(self):
        return [
            SourceLocation(path, node.lineno, symbol, "definition")
            for symbol, (path, node) in sorted(self.classes.items())
            if self.model(symbol)[0]
        ]

    def context(self, finding_paths: set[str]):
        """Expand backwards through local imports, recording reasons instead of source text."""
        reasons: dict[str, set[str]] = {}
        related: dict[str, set[str]] = {}
        for path in finding_paths:
            reasons.setdefault(path, set()).add("migration_candidate")
        for definition in self.model_definitions():
            reasons.setdefault(definition.path, set()).add("model_definition")
        queue = deque(sorted(reasons))
        reverse: dict[str, set[str]] = {}
        for link in self.links:
            reverse.setdefault(link.target, set()).add(link.path)
        while queue:
            target = queue.popleft()
            for path in sorted(reverse.get(target, ())):
                if path not in reasons:
                    reasons[path] = set()
                    queue.append(path)
                reasons[path].add("imports_related_file")
                related.setdefault(path, set()).add(target)
        return [
            ContextFile(
                path,
                "test" if self.is_test(path) else "source",
                tuple(sorted(values)),
                tuple(sorted(related.get(path, ()))),
            )
            for path, values in sorted(reasons.items())
        ]

    @staticmethod
    def is_test(path):
        source = PurePosixPath(path)
        return (
            "tests" in source.parts
            or source.name.startswith("test_")
            or source.name.endswith("_test.py")
        )
