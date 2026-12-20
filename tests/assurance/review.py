"""Conservative source review inventory. Not a qualified complexity analyzer."""
import argparse
from collections import Counter
import csv
from importlib.metadata import version
import io
import re
from tree_sitter import Language, Parser
import tree_sitter_c
import tree_sitter_rust
from common import ROOT, RESULTS, fingerprints, require, run, save, sha

ROOTS = ("app", "arch", "comm", "core", "driver", "dynamic", "kernel", "multicore",
         "platform", "sdk", "service", "tools/cli", "tools/config", "tools/verify")
RUST = Parser(Language(tree_sitter_rust.language()))
C = Parser(Language(tree_sitter_c.language()))
FUNCTIONS = {"function_item", "function_definition"}
BRANCHES = {"if_expression", "if_statement", "while_expression", "while_statement",
            "for_expression", "for_statement", "do_statement", "conditional_expression",
            "try_expression", "loop_expression"}


def scope(path):
    if path.startswith("tools/"):
        return "tools"
    if path.startswith(("arch/riscv/", "arch/xtensa/", "arch/common/", "platform/esp32/")):
        return "other-ports"
    if path.startswith("sdk/"):
        return "sdk"
    if path.startswith(("arch/arm/", "platform/")):
        return "arm-platform"
    return "common"


def test_only(n):
    if n.type not in ("mod_item", "function_item", "impl_item", "const_item", "struct_item"):
        return False
    previous = n.prev_named_sibling
    while previous and previous.type in ("attribute_item", "line_comment", "block_comment"):
        if previous.type == "attribute_item" and re.sub(rb"\s+", b"", previous.text) in (
                b"#[cfg(test)]", b"#[test]"):
            return True
        previous = previous.prev_named_sibling
    return False


def nodes(root, omit_functions=False):
    todo = [root]
    while todo:
        n = todo.pop()
        if test_only(n) or (omit_functions and n is not root and n.type in FUNCTIONS):
            continue
        yield n
        todo.extend(reversed(n.named_children))


def complexity(function):
    total = 1
    for n in nodes(function, True):
        if n.type in BRANCHES:
            total += 1
        if n.type == "let_declaration" and n.child_by_field_name("alternative"):
            total += 1
        if n.type == "binary_expression":
            op = n.child_by_field_name("operator")
            total += int(op is not None and op.text in (b"&&", b"||"))
        if n.type == "match_block":
            total += max(0, sum(c.type == "match_arm" for c in n.named_children) - 1)
        if n.type == "match_pattern" and n.child_by_field_name("condition"):
            total += 1
        if n.type == "case_statement" and n.child_by_field_name("value"):
            total += 1
    return total


def function_name(node):
    if node.type == "function_item":
        return node.child_by_field_name("name").text.decode()
    declarator = node.child_by_field_name("declarator")
    while declarator and declarator.type != "identifier":
        declarator = declarator.child_by_field_name("declarator")
    require(declarator, "unidentified C function")
    return declarator.text.decode()


def rust_review(n):
    kinds = {"unsafe_block": "unsafe-block", "foreign_mod_item": "foreign-block"}
    if n.type in kinds:
        return kinds[n.type]
    if n.type in {"function_item", "impl_item", "trait_item", "function_signature_item"}:
        if any(c.type == "unsafe" or (c.type == "function_modifiers" and
               any(part.type == "unsafe" for part in c.children)) for c in n.children):
            return "unsafe-" + n.type.removesuffix("_item")
    if n.type == "macro_invocation":
        name = n.child_by_field_name("macro").text.decode().split("::")[-1]
        if name in {"asm", "global_asm", "naked_asm"}:
            return name
    if n.type == "static_item" and any(c.type == "mutable_specifier" for c in n.children):
        return "mutable-static"
    return None


def parse(path):
    data = (ROOT / path).read_bytes()
    parser = RUST
    if path.endswith(".c"):
        parser = C
        # Union of conditional bodies, including the unsupported-command fallback.
        # Strip preprocessor directives without changing source line numbers.
        if path.endswith("ss_shell.c"):
            require(not re.search(rb"(?m)^#(?:else|elif)", data.replace(
                b"#else\n        return SS_UNSUPPORTED;\n#endif", b"")), "check shell alternatives")
        data = re.sub(rb"(?m)^#.*", b"", data)
        data = re.sub(rb"(?m)^SS_MEMORY_WEAK ", b"", data)
    root = parser.parse(data).root_node
    if root.has_error:
        bad = next((n for n in nodes(root) if n.is_error or n.is_missing), root)
        raise ValueError(f"syntax scan failed {path}:{bad.start_point.row+1} {bad.type}")
    return root


def csv_report(name, columns, values, check):
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(sorted(values))
    data = text.getvalue().encode()
    if check:
        require((RESULTS / name).read_bytes() == data, f"{name} changed")
    else:
        RESULTS.mkdir(parents=True, exist_ok=True)
        (RESULTS / name).write_bytes(data)
    return sha(data)


def self_test():
    rust = RUST.parse(b"fn a(x: bool, y: bool) { if x && !y || y { f()?; } match x { true if y => 1, _ => 0 } }")
    c = C.parse(b"int f(int x, int y){if(x && y)return 0; switch(x){case 1:return 1;default:return y?2:3;}}")
    require(complexity(rust.root_node.named_children[0]) == 7, "Rust complexity rule changed")
    branch = RUST.parse(b"fn a() { let Some(x) = y else { return }; }")
    require(complexity(branch.root_node.named_children[0]) == 2, "let-else counting changed")
    require(complexity(c.root_node.named_children[0]) == 5, "C complexity rule changed")
    rust = RUST.parse(b"unsafe impl Send for X {} unsafe fn f(){ unsafe { core::arch::asm!(\"nop\"); } }")
    require([kind for n in nodes(rust.root_node) if (kind := rust_review(n))] ==
            ["unsafe-impl", "unsafe-function", "unsafe-block", "asm"], "unsafe syntax rule changed")


def scan(check):
    self_test()
    paths = sorted(p for p in run("git", "ls-files", "--", *ROOTS).splitlines()
                   if p.endswith((".rs", ".c", ".S", ".s")) and "/tests/" not in p
                   and not p.endswith(("/tests.rs", "/model.rs")))
    functions, review = [], []
    for path in paths:
        group = scope(path)
        if path.endswith((".s", ".S")):
            review.append((group, path, 1, "assembly-file"))
            continue
        root = parse(path)
        for node in nodes(root):
            line = node.start_point.row + 1
            if node.type in FUNCTIONS:
                score = complexity(node)
                functions.append((group, path, line, function_name(node), score, int(score > 15)))
            kind = rust_review(node) if path.endswith(".rs") else None
            if kind:
                review.append((group, path, line, kind))
    inventory = csv_report("functions.csv", ["scope", "path", "line", "function", "estimate", "above15"],
                           functions, check)
    critical = csv_report("unsafe_asm.csv", ["scope", "path", "line", "review_kind"], review, check)
    counts = {}
    for group in sorted(set(r[0] for r in functions)):
        values = [row[4] for row in functions if row[0] == group]
        counts[group] = {"functions": len(values), "over15": sum(v > 15 for v in values),
                         "max": max(values), "review": dict(Counter(r[-1] for r in review if r[0] == group))}
    tools = {name: version(name) for name in ("tree-sitter", "tree-sitter-c", "tree-sitter-rust")}
    save("review.json", {"counts": counts, "tools": tools, "functions_sha256": inventory,
                         "unsafe_asm_sha256": critical, "files": fingerprints([*paths, "tests/assurance/review.py"]),
                         "rule": "source-union-v1, no macro expansion, unqualified estimate"}, check)
    print("PASS", len(functions), "functions", sum(f[-1] for f in functions),
          "above 15;", len(review), "review sites")
    for group, item in counts.items():
        print(group, item["functions"], item["over15"], item["max"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    scan(parser.parse_args().check)
