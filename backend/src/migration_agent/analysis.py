"""Conservative, read-only AST candidates for the registered Pydantic migration."""

import ast
import os
import tokenize
from dataclasses import asdict, dataclass, field
from pathlib import Path

from migration_agent.reference_index import BASE_URL, REFERENCES_BY_RULE
from migration_agent.source_index import (
    Bindings,
    ContextFile,
    ImportLink,
    SourceIndex,
    SourceLocation,
    import_module,
)


class AnalysisError(Exception):
    """The requested analysis directory cannot be read."""


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    column: int
    rule: str
    symbol: str
    confidence: str
    message: str
    reference: str
    evidence: tuple[SourceLocation, ...] = ()


@dataclass
class AnalysisReport:
    root: str
    max_file_bytes: int = 1_000_000
    excluded_directory_names: tuple[str, ...] = ()
    scanned_files: int = 0
    skipped_files: int = 0
    complete: bool = True
    findings: list[Finding] = field(default_factory=list)
    diagnostics: list[dict] = field(default_factory=list)
    model_definitions: list[SourceLocation] = field(default_factory=list)
    import_links: list[ImportLink] = field(default_factory=list)
    context_files: list[ContextFile] = field(default_factory=list)
    schema_version: int = 2
    migration: str = "pydantic-1.10.21-to-2.10.6"
    limitations: tuple[str, ...] = (
        "Candidates require review; no code is executed or changed.",
        "Local root/src imports, explicit re-exports and top-level model bases are resolved statically.",
        "Dynamic imports, assignment aliases, decorated classes and instance data flow are unresolved.",
        "String field annotations and arbitrary packaging/source-root configuration are unresolved.",
        "Test context follows import reachability; it does not prove behavioral coverage.",
        "Import/inheritance chains stop after 64 links; method overrides are not evaluated.",
        "Bindings changed in one scope are conservatively treated as uncertain throughout it.",
    )

    def to_dict(self) -> dict:
        return asdict(self)


EXCLUDED = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".cache",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    "build",
    "dist",
    "artifacts",
    "work",
}
IMPORT_RULES = {
    "pydantic.validator": (
        "validator",
        "Review validator conversion, including each_item semantics.",
    ),
    "pydantic.root_validator": (
        "root-validator",
        "Review model validation and its input/output contract.",
    ),
    "pydantic.generics.GenericModel": (
        "generic-model",
        "Review generic model inheritance under V2.",
    ),
    "pydantic.BaseSettings": ("base-settings", "Review the separate pydantic-settings dependency."),
}
METHODS = {
    "parse_obj": "model_validate",
    "dict": "model_dump",
    "json": "model_dump_json",
    "parse_raw": "model_validate_json",
    "copy": "model_copy",
    "construct": "model_construct",
    "schema": "model_json_schema",
}
METADATA = {"__fields__", "__validators__", "__config__"}


class Candidates(ast.NodeVisitor):
    def __init__(self, path: str, tree: ast.Module, index: SourceIndex):
        self.path = path
        self.findings: list[Finding] = []
        self.scopes: list[dict[str, str | None]] = []
        self.scope_kinds: list[str] = []
        self.model_context: list[bool] = []
        self.index = index
        self.module = index.path_modules.get(path, "")
        self.package = index.packages.get(path, "")
        self.binding_locations: list[dict] = []
        self.related = any(
            (isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "pydantic")
            or (
                isinstance(node, ast.Import)
                and any(alias.name.split(".")[0] == "pydantic" for alias in node.names)
            )
            for node in ast.walk(tree)
        )

    def emit(self, node, rule, symbol, message, confidence="resolved_import", evidence=()):
        self.findings.append(
            Finding(
                self.path,
                node.lineno,
                node.col_offset + 1,
                rule,
                symbol,
                confidence,
                message,
                REFERENCES_BY_RULE.get(rule, BASE_URL),
                evidence,
            )
        )

    def scope(self, body, kind, arguments=None):
        bindings = Bindings(self.module, self.package, module_scope=kind == "module")
        for statement in body:
            bindings.visit(statement)
        if arguments:
            for argument in arguments.posonlyargs + arguments.args + arguments.kwonlyargs:
                bindings.bind(argument.arg)
            for argument in (arguments.vararg, arguments.kwarg):
                if argument:
                    bindings.bind(argument.arg)
        self.scopes.append(bindings.names)
        self.binding_locations.append(bindings.locations)
        self.scope_kinds.append(kind)
        for statement in body:
            self.visit(statement)
        self.scopes.pop()
        self.binding_locations.pop()
        self.scope_kinds.pop()

    def resolve(self, node):
        if isinstance(node, ast.Name):
            # Function bodies do not close over a class namespace.
            inside_function = False
            for names, kind in zip(reversed(self.scopes), reversed(self.scope_kinds), strict=True):
                if kind == "class" and inside_function:
                    continue
                if "*" in names:
                    return None
                if node.id in names:
                    return names[node.id]
                if kind in {"function", "comprehension"}:
                    inside_function = True
        if isinstance(node, ast.Attribute):
            parent = self.resolve(node.value)
            return f"{parent}.{node.attr}" if parent else None
        if isinstance(node, ast.Subscript):
            return self.resolve(node.value)
        return None

    def model_receiver(self, node):
        # Only direct constructors and known validation factories preserve the model here.
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr in {
                "parse_obj",
                "parse_raw",
                "model_validate",
                "model_validate_json",
                "construct",
                "model_construct",
            }:
                return self.model_receiver(node.func.value)
            return self.model_receiver(node.func)
        symbol = self.resolve(node)
        model, evidence = self.index.model(symbol)
        if not model:
            return None, ()
        name = node
        while isinstance(name, (ast.Attribute, ast.Subscript)):
            name = name.value
        if isinstance(name, ast.Name):
            inside_function = False
            for names, locations, kind in zip(
                reversed(self.scopes),
                reversed(self.binding_locations),
                reversed(self.scope_kinds),
                strict=True,
            ):
                if kind == "class" and inside_function:
                    continue
                if name.id in names:
                    binding = locations.get(name.id)
                    if isinstance(binding, (ast.Import, ast.ImportFrom)):
                        evidence = (
                            SourceLocation(self.path, binding.lineno, symbol, "import"),
                        ) + evidence
                    break
                if kind in {"function", "comprehension"}:
                    inside_function = True
        return model, evidence

    def visit_Module(self, node):
        self.scope(node.body, "module")

    def visit_ImportFrom(self, node):
        module = import_module(node, self.package)
        for alias in node.names:
            symbol, _ = self.index.canonical(f"{module}.{alias.name}" if module else None)
            if (node.module or "").startswith("pydantic.v1"):
                self.emit(
                    node,
                    "compatibility-layer",
                    symbol,
                    "V1 compatibility imports need review against the target API policy.",
                )
            if symbol in IMPORT_RULES:
                rule, message = IMPORT_RULES[symbol]
                self.emit(node, rule, symbol, message)
            if alias.name == "*":
                self.emit(
                    node,
                    "wildcard-import",
                    f"{module}.*",
                    "Wildcard exports cannot be resolved statically.",
                    "uncertain",
                )

    def visit_FunctionDef(self, node):
        for expression in (
            node.decorator_list
            + node.args.defaults
            + [value for value in node.args.kw_defaults if value is not None]
        ):
            self.visit(expression)
        self.scope(node.body, "function", node.args)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node):
        for expression in node.args.defaults:
            self.visit(expression)
        self.scope([node.body], "function", node.args)

    def visit_ClassDef(self, node):
        for expression in node.bases + node.decorator_list:
            self.visit(expression)
        model = any(self.index.model(self.resolve(base))[0] for base in node.bases)
        if node.name == "Config" and self.model_context and self.model_context[-1]:
            self.emit(
                node,
                "model-config",
                "Config",
                "Review ConfigDict keys and alias population behavior.",
                "model_context",
            )
        self.model_context.append(model)
        self.scope(node.body, "class")
        self.model_context.pop()

    def visit_AnnAssign(self, node):
        if (
            self.scope_kinds[-1] == "class"
            and self.model_context
            and self.model_context[-1]
            and node.value is None
        ):
            annotation = node.annotation
            optional = (
                isinstance(annotation, ast.Subscript)
                and self.resolve(annotation.value) == "typing.Optional"
            )
            if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
                optional = any(
                    isinstance(value, ast.Constant) and value.value is None
                    for value in (annotation.left, annotation.right)
                )
            if optional:
                self.emit(
                    node,
                    "optional-required",
                    ast.unparse(node.target),
                    "Nullable field has no default; verify missing and explicit-null inputs.",
                    "model_context",
                )
        self.generic_visit(node)

    def visit_Call(self, node):
        symbol, _ = self.index.canonical(self.resolve(node.func))
        if symbol in {"pydantic.validator", "pydantic.root_validator"}:
            for keyword in node.keywords:
                if keyword.arg == "each_item":
                    self.emit(
                        keyword,
                        "validator-each-item",
                        symbol,
                        "Per-item validation needs a behavior check during conversion.",
                    )
        if isinstance(node.func, ast.Attribute) and node.func.attr in METHODS:
            symbol = self.resolve(node.func)
            model, evidence = self.model_receiver(node.func.value)
            # A known unrelated import is a counterexample, e.g. json or pandas.
            if model or (self.related and (symbol is None or symbol.startswith("pydantic."))):
                self.emit(
                    node.func,
                    "model-method",
                    ast.unparse(node.func),
                    f"Review {METHODS[node.func.attr]} for {model or 'an unresolved receiver'}.",
                    "resolved_model" if model else "uncertain",
                    evidence,
                )
        self.generic_visit(node)

    def visit_Attribute(self, node):
        symbol, _ = self.index.canonical(self.resolve(node))
        if symbol in IMPORT_RULES:
            rule, message = IMPORT_RULES[symbol]
            self.emit(node, rule, symbol, message)
        model, evidence = self.model_receiver(node.value) if node.attr in METADATA else (None, ())
        if node.attr in METADATA and (model or self.related):
            self.emit(
                node,
                "model-metadata",
                ast.unparse(node),
                "Review model metadata access under V2.",
                "resolved_model" if model else "uncertain",
                evidence,
            )
        self.generic_visit(node)

    def visit_ListComp(self, node):
        # Comprehension targets shadow imports without leaking to their outer scope.
        self.visit(node.generators[0].iter)
        bindings = Bindings()
        for generator in node.generators:
            bindings.visit(generator.target)
        self.scopes.append(bindings.names)
        self.binding_locations.append(bindings.locations)
        self.scope_kinds.append("comprehension")
        for index, generator in enumerate(node.generators):
            if index:
                self.visit(generator.iter)
            for condition in generator.ifs:
                self.visit(condition)
        for name in ("elt", "key", "value"):
            if hasattr(node, name):
                self.visit(getattr(node, name))
        self.scope_kinds.pop()
        self.scopes.pop()
        self.binding_locations.pop()

    visit_SetComp = visit_ListComp
    visit_DictComp = visit_ListComp
    visit_GeneratorExp = visit_ListComp


def analyze_directory(path: Path, *, max_file_bytes: int = 1_000_000) -> AnalysisReport:
    """Parse Python files without importing them, following links or writing files."""
    root = path.expanduser().resolve()
    if not root.is_dir():
        raise AnalysisError(f"Analysis directory does not exist: {root}")
    report = AnalysisReport(
        root=str(root),
        max_file_bytes=max_file_bytes,
        excluded_directory_names=tuple(sorted(EXCLUDED)),
    )

    def diagnostic(file_path, kind, message):
        report.complete = False
        report.diagnostics.append({"path": str(file_path), "kind": kind, "message": message})

    def walk_error(exc):
        diagnostic(exc.filename, "read_error", str(exc))

    trees: dict[str, ast.Module] = {}
    for directory, directories, files in os.walk(root, onerror=walk_error, followlinks=False):
        base = Path(directory)
        directories[:] = sorted(
            name
            for name in directories
            if name not in EXCLUDED
            and not (base / name).is_symlink()
            and not (base / name).is_junction()
        )
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            source = base / name
            relative = source.relative_to(root).as_posix()
            try:
                if source.is_symlink() or source.stat().st_size > max_file_bytes:
                    report.skipped_files += 1
                    diagnostic(
                        relative, "skipped", "Symbolic link or file exceeds analysis size limit."
                    )
                    continue
                with tokenize.open(source) as stream:
                    tree = ast.parse(stream.read(), filename=relative)
                report.scanned_files += 1
                trees[relative] = tree
            except (
                OSError,
                SyntaxError,
                UnicodeError,
                LookupError,
                ValueError,
                RecursionError,
            ) as error:
                diagnostic(relative, "parse_or_read_error", str(error))
    index = SourceIndex(trees, root_name=root.name)
    for issue in index.issues:
        diagnostic(issue["path"], issue["kind"], issue["message"])
    for relative, tree in trees.items():
        try:
            visitor = Candidates(relative, tree, index)
            visitor.visit(tree)
            report.findings.extend(visitor.findings)
        except RecursionError as error:
            diagnostic(relative, "analysis_limit", str(error))
    report.model_definitions = index.model_definitions()
    report.import_links = index.links
    report.context_files = index.context({hit.path for hit in report.findings})
    report.findings.sort(key=lambda hit: (hit.path, hit.line, hit.column, hit.rule))
    return report
