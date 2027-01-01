import io
import shlex
import sys
from dataclasses import dataclass

from cards.cli import app


@dataclass
class Result:
    exit_code: int
    stdout: str
    stderr: str
    exception: BaseException | None = None


class CliRunner:
    """Run the CLI in this process, with stdin from input and stdout and stderr captured."""

    def invoke(self, cli, args, input=None):
        saved = sys.stdin, sys.stdout, sys.stderr
        sys.stdin, sys.stdout, sys.stderr = io.StringIO(input or ""), io.StringIO(), io.StringIO()
        exception = None
        try:
            cli(list(args))
            exit_code = 0
        except SystemExit as exc:
            if exc.code is None or isinstance(exc.code, int):
                exit_code = exc.code or 0
            else:
                print(exc.code, file=sys.stderr)
                exit_code = 1
        except Exception as exc:  # noqa: BLE001 - reported in the result, as click's runner did
            exception = exc
            exit_code = 1
        finally:
            stdout, stderr = sys.stdout.getvalue(), sys.stderr.getvalue()
            sys.stdin, sys.stdout, sys.stderr = saved
        return Result(exit_code, stdout, stderr, exception)


runner = CliRunner()


def arg(path) -> str:
    """A path quoted for a command string, so shlex.split keeps a Windows path's backslashes."""
    return shlex.quote(str(path))


def cards_cli_out_err(command_string):
    command_list = shlex.split(command_string)
    result = runner.invoke(app, command_list)
    output = result.stdout.rstrip()
    stderr = result.stderr.rstrip()
    return output, stderr


def cards_cli(command_string):
    output, _ = cards_cli_out_err(command_string)
    return output
