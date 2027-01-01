"""A small command line framework on argparse, for the CLI's commands (typer did this before 3.6).

Commands are plain functions. Their parameters say what the command takes:

    @app.command()
    def add(summary: List[str], owner: Optional[str] = Option(None, "-o", "--owner", help="...")):
        '''Add a card to db.'''

- A parameter without a default is a required argument. `List[str]` takes one or more words; `int` a number.
- A parameter whose default is an Option is an option. `bool` makes it a flag; `List[str]` lets it be repeated;
  an Enum limits it to the Enum's values (and the function gets the Enum member). An Option can have an envvar
  (a flag with one is on when the variable is 1, true, yes or on).
- The docstring is the command's help; its first paragraph is the line in the list of commands.

An App can hold other Apps as groups (`cards projects add`), and a callback that runs before any command, or
instead of one. As with click, options and arguments can come in any order, and usage errors exit with 2 after
"Error: ..." on stderr.
"""
from __future__ import annotations

import argparse
import enum
import inspect
import os
import pathlib
import re
import shutil
import sys
import textwrap
import types
import typing
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

TRUE_WORDS = ("1", "true", "t", "yes", "y", "on")
FALSE_WORDS = ("0", "false", "f", "no", "n", "off", "")


class Option:
    """The default value of a command's parameter that's an option."""

    def __init__(self, default: Any = None, *flags: str, help: str | None = None, envvar: str | None = None):
        self.default = default
        self.flags = flags
        self.help = help
        self.envvar = envvar


@dataclass
class Context:
    """What a callback is told about the command line."""

    invoked_subcommand: str | None
    given: set[str] = field(default_factory=set)  # its options that were given, on the command line or in envvars


class UsageError(Exception):
    pass


def env_flag(name: str) -> bool:
    value = os.getenv(name, "").strip().lower()
    if value in TRUE_WORDS:
        return True
    if value in FALSE_WORDS:
        return False
    raise UsageError(f"Invalid value for {name}: {value!r} is not a valid boolean.")


@dataclass
class _Param:
    name: str
    kind: str  # "argument", "flag", "option", "multiple" (a repeatable option)
    type: Any = str
    option: Option | None = None
    many: bool = False  # an argument that takes one or more words


def _params(func: Callable) -> list[_Param]:
    hints = typing.get_type_hints(func)
    params = []
    for name, parameter in inspect.signature(func).parameters.items():
        hint = hints.get(name, str)
        if hint is Context:
            continue
        origin_args = typing.get_args(hint)
        if typing.get_origin(hint) in (typing.Union, types.UnionType):  # Optional[X]
            hint = next(a for a in origin_args if a is not type(None))
            origin_args = typing.get_args(hint)
        is_list = typing.get_origin(hint) in (list, typing.List)  # noqa: UP006 - the CLI uses List[str]
        base = origin_args[0] if is_list else hint
        if isinstance(parameter.default, Option):
            kind = "flag" if base is bool else "multiple" if is_list else "option"
            params.append(_Param(name, kind, base, parameter.default))
        else:
            params.append(_Param(name, "argument", base, many=is_list))
    return params


def _metavar(base) -> str:
    if isinstance(base, type) and issubclass(base, enum.Enum):
        return "[" + "|".join(m.value for m in base) + "]"
    return {int: "INTEGER", pathlib.Path: "PATH"}.get(base, "TEXT")


def _convert(base):
    if isinstance(base, type) and issubclass(base, enum.Enum):
        return str
    return base


class _Parser(argparse.ArgumentParser):
    """argparse, with click's wording for usage errors."""

    def __init__(self, **kwargs):
        if sys.version_info >= (3, 14):
            kwargs.setdefault("color", False)
        super().__init__(allow_abbrev=False, formatter_class=argparse.RawDescriptionHelpFormatter, **kwargs)

    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"Try '{self.prog} --help' for help.\n", file=sys.stderr)
        print(f"Error: {self._click_words(message)}", file=sys.stderr)
        raise SystemExit(2)

    def _click_words(self, message: str) -> str:
        if m := re.match(r"the following arguments are required: ([^,]+)", message):
            name = m.group(1)
            many = any(a.metavar == name and a.nargs == "+" for a in self._actions)
            return f"Missing argument '{name}{'...' if many else ''}'."
        if m := re.match(r"argument (\S+): invalid \w+ value: '(.*)'$", message):
            name, value = m.groups()
            return f"Invalid value for {_quoted_flags(name)}: '{value}' is not a valid integer."
        if m := re.match(r"argument (\S+): invalid choice: '(.*?)'.*\(choose from (.*)\)$", message):
            name, value, choices = m.groups()
            choices = ", ".join(f"'{c.strip(chr(39))}'" for c in choices.split(", "))
            return f"Invalid value for {_quoted_flags(name)}: '{value}' is not one of {choices}."
        if m := re.match(r"argument (\S+): expected one argument$", message):
            return f"Option '{m.group(1).split('/')[0]}' requires an argument."
        if m := re.match(r"unrecognized arguments: (\S+)", message):
            extra = m.group(1)
            return f"No such option: {extra}" if extra.startswith("-") else f"Got unexpected extra argument ({extra})"
        return message[:1].upper() + message[1:]


def _quoted_flags(name: str) -> str:
    return " / ".join(f"'{flag}'" for flag in name.split("/"))


@dataclass
class _Command:
    name: str
    func: Callable
    hidden: bool = False

    def help_line(self) -> str:
        doc = inspect.cleandoc(self.func.__doc__ or "")
        return " ".join(doc.split("\n\n")[0].split())

    def parser(self, prog: str) -> _Parser:
        params = _params(self.func)
        usage_args = " ".join(f"{p.name.upper()}{'...' if p.many else ''}" for p in params if p.kind == "argument")
        parser = _Parser(
            prog=prog,
            usage=f"%(prog)s [OPTIONS] {usage_args}".rstrip(),
            description=inspect.cleandoc(self.func.__doc__ or "").replace("%", "%%"),
        )
        _add_params(parser, params)
        return parser


def _add_params(parser: argparse.ArgumentParser, params: list[_Param], suppress_defaults: bool = False):
    for p in params:
        if p.kind == "argument":
            parser.add_argument(
                p.name, metavar=p.name.upper(), type=_convert(p.type), nargs="+" if p.many else None
            )
            continue
        option = p.option
        notes = []
        if option.default not in (None, False):
            notes.append(f"[default: {option.default}]")
        if option.envvar:
            notes.append(f"[env var: {option.envvar}]")
        help_text = " ".join([option.help or "", *notes]).strip().replace("%", "%%") or None
        kwargs: dict[str, Any] = {"dest": p.name, "help": help_text}
        if suppress_defaults:
            kwargs["default"] = argparse.SUPPRESS
        if p.kind == "flag":
            parser.add_argument(*option.flags, action="store_true", **kwargs)
        else:
            kwargs.setdefault("default", option.default)
            parser.add_argument(
                *option.flags,
                action="append" if p.kind == "multiple" else "store",
                type=_convert(p.type),
                metavar=_metavar(p.type),
                choices=[m.value for m in p.type] if isinstance(p.type, type) and issubclass(p.type, enum.Enum) else None,
                **kwargs,
            )


def _values(params: list[_Param], namespace: argparse.Namespace) -> tuple[dict, set[str]]:
    """The function's keyword arguments from the parsed command line, with envvars and Enum members; and which
    options were given (only known for a group's options, which are left out of the namespace when not given)."""
    values, given = {}, set()
    for p in params:
        if hasattr(namespace, p.name):
            value = getattr(namespace, p.name)
            given.add(p.name)
        else:
            value = p.option.default
        if p.kind == "flag" and p.option.envvar and not value and os.getenv(p.option.envvar) is not None:
            value = env_flag(p.option.envvar)
            given.add(p.name)
        if value is not None and isinstance(p.type, type) and issubclass(p.type, enum.Enum):
            value = p.type(value)
        values[p.name] = value
    return values, given


class App:
    def __init__(self, help: str | None = None):
        self.help = help
        self.commands: dict[str, _Command | App] = {}
        self._callback: Callable | None = None

    def command(self, name: str | None = None, hidden: bool = False):
        def register(func):
            command_name = name or func.__name__
            self.commands[command_name] = _Command(command_name, func, hidden)
            return func

        return register

    def callback(self):
        """A function to run before any command, or alone when no command is given."""

        def register(func):
            self._callback = func
            return func

        return register

    def add_app(self, app: App, name: str):
        self.commands[name] = app

    def option_names(self, name: str) -> set[str]:
        """The option strings (like -o and --owner) of the command called name."""
        command = self.commands[name]
        parser = command.parser(name) if isinstance(command, _Command) else command._group_parser(name)
        return {flag for action in parser._actions for flag in action.option_strings}

    def help_line(self) -> str:
        return " ".join((self.help or "").split())

    def _group_parser(self, prog: str) -> _Parser:
        params = _params(self._callback) if self._callback else []
        listed = sorted((name, c.help_line()) for name, c in self.commands.items() if not getattr(c, "hidden", False))
        width = max(len(name) for name, _ in listed)
        line_width = max(shutil.get_terminal_size().columns - 2, width + 30)
        epilog = "commands:\n" + "\n".join(
            textwrap.fill(
                f"  {name:<{width}}  {line}", line_width, subsequent_indent=" " * (width + 4), break_on_hyphens=False
            )
            for name, line in listed
        )
        doc = inspect.cleandoc(self._callback.__doc__ or "") if self._callback else ""
        parser = _Parser(
            prog=prog,
            usage="%(prog)s [OPTIONS] COMMAND [ARGS]...",
            description=(self.help or doc).replace("%", "%%"),
            epilog=epilog,
        )
        _add_params(parser, params, suppress_defaults=True)
        return parser

    def __call__(self, args: list[str] | None = None, prog: str = "cards"):
        """Run the command line: args, or sys.argv's. Exits with the command's exit code."""
        try:
            self._run(list(sys.argv[1:] if args is None else args), prog)
        except KeyboardInterrupt:
            print("\nAborted!", file=sys.stderr)
            raise SystemExit(1) from None
        raise SystemExit(0)

    def _run(self, args: list[str], prog: str):
        parser = self._group_parser(prog)
        own, name, rest = _split(parser, args)
        namespace = parser.parse_args(own)
        if name is not None and name not in self.commands:
            parser.error(f"No such command '{name}'.")
        if self._callback:
            params = _params(self._callback)
            try:
                values, given = _values(params, namespace)
            except UsageError as exc:
                parser.error(str(exc))
            if "ctx" in inspect.signature(self._callback).parameters:
                values["ctx"] = Context(name, given)
            self._callback(**values)
        elif name is None:
            parser.print_help()
            raise SystemExit(2)
        if name is None:
            return
        command = self.commands[name]
        if isinstance(command, App):
            command._run(rest, f"{prog} {name}")
            return
        command_parser = command.parser(f"{prog} {name}")
        namespace = command_parser.parse_intermixed_args(rest)
        try:
            values, _ = _values(_params(command.func), namespace)
        except UsageError as exc:
            command_parser.error(str(exc))
        command.func(**values)


def _split(parser: argparse.ArgumentParser, args: list[str]) -> tuple[list[str], str | None, list[str]]:
    """The group's own options, the command's name (None if there's none), and everything after the name."""
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--" or not arg.startswith("-") or arg == "-":
            if arg == "--":
                return args[:i], (args[i + 1] if i + 1 < len(args) else None), args[i + 2 :]
            return args[:i], arg, args[i + 1 :]
        flag = arg.split("=", 1)[0]
        action = parser._option_string_actions.get(flag)
        if action is None and not arg.startswith("--") and len(arg) > 2:
            action = parser._option_string_actions.get(arg[:2])  # -oVALUE
            takes_next = False
        else:
            takes_next = action is not None and action.nargs != 0 and "=" not in arg
        i += 2 if takes_next else 1
    return args, None, []
