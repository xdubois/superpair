#!/usr/bin/python3
"""Maintain the French PO and verify its checked-in gettext catalog (python3-babel)."""
import argparse
import ast
import gettext
import io
from pathlib import Path
from string import Formatter

from babel.messages.catalog import Catalog
from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po, write_po

ROOT = Path(__file__).resolve().parents[1]
PO = ROOT / "po/fr.po"
MO = ROOT / "locale/fr/LC_MESSAGES/ai-workspace.mo"

# argparse uses the process gettext domain. These strings do not occur in our sources.
ARGPARSE = (
    "usage: ", "%(heading)s:", "positional arguments", "optional arguments", "options",
    "subcommands", "show this help message and exit", "unrecognized arguments: %s",
    "argument %(argument_name)s: %(message)s", "the following arguments are required: %s",
    "expected one argument", "expected at most one argument", "expected at least one argument",
    "not allowed with argument %s", "ambiguous option: %(option)s could match %(matches)s",
    "ignored explicit argument %r", "invalid %(type)s value: %(value)r",
    "invalid choice: %(value)r (choose from %(choices)s)",
    "invalid choice: %(value)r, maybe you meant %(closest)r? (choose from %(choices)s)",
    "%(prog)s: error: %(message)s\n", "%(prog)s: warning: %(message)s\n",
    "unknown parser %(parser_name)r (choices: %(choices)s)",
)


def extract():
    messages = Catalog(project="AI Workspace", charset="utf-8")
    for source in sorted((ROOT / "src/ai_workspace").rglob("*.py")):
        tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_":
                if (len(node.args) != 1 or not isinstance(node.args[0], ast.Constant)
                        or not isinstance(node.args[0].value, str)):
                    raise ValueError(f"{source.name}:{node.lineno}: _() requires a literal message")
                messages.add(node.args[0].value, locations=[(source.relative_to(ROOT).as_posix(), node.lineno)])
    for message in ARGPARSE:
        messages.add(message, locations=[("argparse", 0)])
    return messages


def fields(text):
    return sorted((name, spec, conv) for _, name, spec, conv in Formatter().parse(text) if name is not None)


def validate(template, catalog):
    issues = []
    expected = {m.id for m in template if m.id}
    present = {m.id for m in catalog if m.id}
    for message in sorted(expected ^ present):
        issues.append(f"Missing or obsolete msgid: {message}")
    for message in catalog:
        if not message.id:
            continue
        if not message.string or message.fuzzy:
            issues.append(f"Missing translation: {message.id}")
        elif fields(message.id) != fields(message.string):
            issues.append(f"Incorrect placeholders: {message.id}")
        for problem in message.check(catalog):
            issues.append(f"{message.id}: {problem}")
    if issues:
        raise SystemExit("\n".join(issues))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--update", action="store_true", help="refresh source references and add untranslated strings")
    mode.add_argument("--check", action="store_true", help="check coverage and the compiled catalog without writing")
    args = parser.parse_args()
    template = extract()
    with PO.open("rb") as source:
        catalog = read_po(source, locale="fr", abort_invalid=True)
    if args.update:
        catalog.update(template, no_fuzzy_matching=True)
        dest = io.BytesIO()
        write_po(dest, catalog, sort_output=True, include_lineno=False, width=100)
        PO.write_bytes(dest.getvalue().rstrip(b"\n") + b"\n")
        return
    validate(template, catalog)
    if args.check:
        with MO.open("rb") as binary:
            data = gettext.GNUTranslations(binary)
        if any(data.gettext(m.id) != m.string for m in catalog if m.id):
            raise SystemExit("Outdated translation catalog. Run ./scripts/translations.py.")
    else:
        MO.parent.mkdir(parents=True, exist_ok=True)
        buffer = io.BytesIO()
        write_mo(buffer, catalog)
        MO.write_bytes(buffer.getvalue())
    print(f"French catalog OK ({len(catalog)} messages)")


if __name__ == "__main__":
    main()
