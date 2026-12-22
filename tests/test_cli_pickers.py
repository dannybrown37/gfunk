"""Interactive choices: what is offered, and what each answer leads to."""

import argparse
import os
import pty
import sys
import termios
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from gfunk import cli, holla_tui, snoop_tui, vibe
from gfunk.workspace import DOC_MIME, FOLDER_MIME, SHEET_MIME


class Picker:
    """Stands in for fzf: chooses the first line starting with each answer."""

    def __init__(self) -> None:
        self.answers: list[str | None] = []
        self.offered: list[list[str]] = []

    def __call__(self, options: list[str], _header: str, **_kw: object) -> str | None:
        self.offered.append(options)
        answer = self.answers.pop(0)
        if answer is None:
            return None
        return next(o for o in options if o.startswith(answer))


@pytest.fixture
def picker(monkeypatch: pytest.MonkeyPatch) -> Picker:
    fake = Picker()
    monkeypatch.setattr(cli, "fzf_pick", fake)
    monkeypatch.setattr(cli, "can_browse", lambda: True)
    return fake


@pytest.fixture
def ws(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    fake = MagicMock()
    monkeypatch.setattr("gfunk.workspace.Workspace.connect", lambda: fake)
    return fake


NOTES = {"id": "d1", "name": "Notes", "mimeType": DOC_MIME}
BUDGET = {"id": "s1", "name": "Budget", "mimeType": SHEET_MIME}


# ── pick_file, pick_spreadsheet, pick_range ──────────────────────────────


@pytest.mark.parametrize(
    ("answer", "mimes", "expected", "offered"),
    [
        ("Budget", None, BUDGET, 2),
        ("Budget", {SHEET_MIME}, BUDGET, 1),
        (None, None, None, 2),
        (None, {"image/png"}, None, 0),
    ],
    ids=["any", "only-sheets", "escaped", "nothing-matches"],
)
def test_pick_file(
    picker: Picker,
    ws: MagicMock,
    *,
    answer: str | None,
    mimes: set[str] | None,
    expected: dict[str, str] | None,
    offered: int,
) -> None:
    ws.recent.return_value = [NOTES, BUDGET]
    picker.answers = [answer]
    assert cli.pick_file(ws, mime_types=mimes) == expected
    assert sum(len(options) for options in picker.offered) == offered


@pytest.mark.parametrize(
    ("sheets", "answer", "expected"),
    [
        ([BUDGET, {"id": "s2", "name": "Payroll"}], "Payroll", "s2"),
        ([BUDGET], None, None),
        ([], None, None),
    ],
    ids=["picked", "escaped", "no-spreadsheets"],
)
def test_pick_spreadsheet(
    picker: Picker,
    ws: MagicMock,
    sheets: list[dict[str, str]],
    answer: str | None,
    expected: str | None,
) -> None:
    ws.spreadsheets.return_value = sheets
    picker.answers = [answer]
    assert cli.pick_spreadsheet(ws) == expected


@pytest.mark.parametrize(
    ("age", "expected"),
    [
        (timedelta(minutes=5), "Budget  (just now)"),
        (timedelta(hours=3, minutes=5), "Budget  (3h ago)"),
        (timedelta(days=29, hours=1), "Budget  (29d ago)"),
    ],
)
def test_sheet_label_says_how_stale_it_is(age: timedelta, expected: str) -> None:
    modified = (datetime.now(UTC) - age).isoformat().replace("+00:00", "Z")
    assert cli._sheet_label({"name": "Budget", "modifiedTime": modified}) == expected


def test_sheet_label_gives_the_date_once_it_is_old() -> None:
    label = cli._sheet_label({"name": "B", "modifiedTime": "2020-02-03T04:05:06Z"})
    assert label == "B  (2020-02-03)"


@pytest.mark.parametrize(
    ("tabs", "answers", "expected"),
    [
        (["Q1", "Q2"], ["Q2"], "Q2"),
        (["Only"], [], "Only"),
        ([], [], None),
    ],
    ids=["asks", "one-tab-needs-no-question", "empty"],
)
def test_pick_range(
    picker: Picker,
    ws: MagicMock,
    tabs: list[str],
    answers: list[str | None],
    expected: str | None,
) -> None:
    ws.sheet_tabs.return_value = tabs
    picker.answers = answers
    assert cli.pick_range(ws, "s1") == expected
    assert picker.answers == []


@pytest.mark.parametrize(
    "ask",
    [cli.pick_file, cli.pick_spreadsheet, lambda ws: cli.pick_range(ws, "s1")],
    ids=["file", "spreadsheet", "range"],
)
def test_no_picker_without_a_terminal(
    monkeypatch: pytest.MonkeyPatch, ws: MagicMock, ask: Callable[[MagicMock], object]
) -> None:
    monkeypatch.setattr(cli, "can_browse", lambda: False)
    assert ask(ws) is None
    assert ws.mock_calls == []


# ── pick_destination ─────────────────────────────────────────────────────


@pytest.fixture
def folders(ws: MagicMock) -> MagicMock:
    tree = {
        "root": [{"id": "a", "name": "Alpha", "mimeType": FOLDER_MIME}, NOTES],
        "a": [{"id": "b", "name": "Beta", "mimeType": FOLDER_MIME}],
        "b": [],
    }
    ws.children.side_effect = lambda folder_id, **_kw: tree[folder_id]
    return ws


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        ([cli.SELECT_HERE], ("root", "My Drive")),
        (["Alpha/", "Beta/", cli.SELECT_HERE], ("b", "My Drive/Alpha/Beta")),
        (["Alpha/", "Beta/", cli.UP, cli.SELECT_HERE], ("a", "My Drive/Alpha")),
        (["Alpha/", None], None),
    ],
    ids=["here", "drill-in", "climb-back", "escaped"],
)
def test_pick_destination(
    picker: Picker,
    folders: MagicMock,
    answers: list[str | None],
    expected: tuple[str, str] | None,
) -> None:
    picker.answers = answers
    assert cli.pick_destination(folders) == expected
    root = picker.offered[0]
    assert cli.UP not in root
    assert not any("Notes" in line for line in root), "only folders can hold a file"


# ── commands that open a picker or a TUI ─────────────────────────────────


@pytest.mark.parametrize(
    ("command", "extra"),
    [
        (cli.cmd_bounce, {"file_id": None, "fmt": None, "tab": None}),
        (cli.cmd_drop, {"files": [Path(__file__)], "to": None}),
        (cli.cmd_vibe, {"target": None, "cell_range": None}),
    ],
    ids=["bounce", "drop", "vibe"],
)
def test_escaping_the_picker_ends_the_command_quietly(
    picker: Picker,
    ws: MagicMock,
    command: Callable[[argparse.Namespace], int],
    extra: dict[str, object],
) -> None:
    ws.recent.return_value = [NOTES]
    ws.spreadsheets.return_value = [BUDGET]
    ws.children.return_value = []
    picker.answers = [None]
    assert command(argparse.Namespace(output=None, **extra)) == 0
    assert picker.answers == []
    ws.export.assert_not_called()
    ws.upload.assert_not_called()


def test_bounce_exports_the_picked_file(
    picker: Picker, ws: MagicMock, tmp_path: Path
) -> None:
    ws.recent.return_value = [NOTES, BUDGET]
    ws.export.return_value = b"hello"
    picker.answers = ["Notes"]
    out = tmp_path / "notes.txt"
    args = argparse.Namespace(file_id=None, fmt="txt", tab=None, output=out)
    assert cli.cmd_bounce(args) == 0
    ws.export.assert_called_once_with("d1", "text/plain")
    ws.file_meta.assert_not_called()
    assert out.read_bytes() == b"hello"


class FakeApp:
    """Records how a TUI was opened, in place of taking over the terminal."""

    opened: list[tuple[tuple[Any, ...], dict[str, Any]]]

    def __init__(self, *args: object, **kwargs: object) -> None:
        self.call = (args, kwargs)

    def run(self) -> None:
        self.opened.append(self.call)


@pytest.fixture
def tui(monkeypatch: pytest.MonkeyPatch) -> type[FakeApp]:
    FakeApp.opened = []
    monkeypatch.setattr(holla_tui, "HollaApp", FakeApp)
    monkeypatch.setattr(snoop_tui, "SnoopApp", FakeApp)
    monkeypatch.setattr(vibe, "VibeApp", FakeApp)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    return FakeApp


@pytest.mark.usefixtures("picker")
@pytest.mark.parametrize(
    ("target", "start"),
    [
        (None, {"start_id": "root", "start_name": "My Drive", "limit": 200}),
        ("a", {"start_id": "a", "start_name": "Alpha", "limit": 200}),
    ],
    ids=["top", "a-folder"],
)
def test_snoop_opens_the_browser_where_it_was_pointed(
    ws: MagicMock, tui: type[FakeApp], target: str | None, start: dict[str, object]
) -> None:
    ws.file_meta.return_value = {"id": "a", "name": "Alpha", "mimeType": FOLDER_MIME}
    args = argparse.Namespace(target=target, limit=None, open=False)
    assert cli.cmd_snoop(args) == 0
    assert tui.opened == [((ws,), start)]


def test_holla_opens_on_the_labels(ws: MagicMock, tui: type[FakeApp]) -> None:
    ws.gmail_labels.return_value = [{"id": "INBOX"}]
    args = argparse.Namespace(json=False, label=None, term=None, limit=50)
    assert cli.cmd_holla(args) == 0
    assert tui.opened == [(([{"id": "INBOX"}], ws), {})]
    ws.gmail_messages.assert_not_called()


def test_vibe_opens_the_rows_and_echoes_the_command(
    ws: MagicMock, tui: type[FakeApp], capsys: pytest.CaptureFixture[str]
) -> None:
    ws.file_meta.return_value = BUDGET
    ws.sample.return_value = [{"A": "1"}]
    args = argparse.Namespace(target="s1", cell_range="Q1", limit=None)
    assert cli.cmd_vibe(args) == 0
    assert tui.opened == [(([{"A": "1"}],), {})]
    assert "gfunk snoop s1 Q1" in capsys.readouterr().err


# ── the terminal itself ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("key", "expected"), [(b"y", True), (b"Y", True), (b"n", False)]
)
def test_confirm_reads_one_key_without_enter(
    monkeypatch: pytest.MonkeyPatch, key: bytes, *, expected: bool
) -> None:
    ours, theirs = pty.openpty()

    def line_mode() -> bool:
        return bool(termios.tcgetattr(ours)[3] & termios.ICANON)

    def press_once_listening() -> None:
        # Leaving line mode discards pending input, so an earlier key is lost.
        deadline = time.monotonic() + 10
        while line_mode() and time.monotonic() < deadline:
            time.sleep(0.005)
        os.write(ours, key if not line_mode() else b"\n")

    user = threading.Thread(target=press_once_listening)
    try:
        with os.fdopen(theirs, "r") as terminal:
            monkeypatch.setattr(sys, "stdin", terminal)
            user.start()
            assert cli.confirm_yn("Trash it?") is expected
            assert line_mode(), "the terminal must be put back afterwards"
    finally:
        user.join()
        os.close(ours)


def test_confirm_refuses_to_guess_without_a_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    with pytest.raises(SystemExit, match="Not a TTY"):
        cli.confirm_yn("Trash it?")


@pytest.mark.parametrize(
    ("found", "answers", "expected"),
    [
        (2, ["", "2"], "client_secret_0.json"),
        (1, ["", "/elsewhere/c.json"], "/elsewhere/c.json"),
        (1, ["", ""], None),
        (0, ["", "/typed/c.json"], "/typed/c.json"),
        (0, ["", ""], None),
    ],
    ids=["by-number", "by-path", "declined", "none-found", "none-found-declined"],
)
def test_choosing_a_download_without_fzf(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    found: int,
    answers: list[str],
    expected: str | None,
) -> None:
    for i in range(found):
        path = tmp_path / f"client_secret_{i}.json"
        path.write_text("{}")
        os.utime(path, (i + 1, i + 1))
    monkeypatch.setattr("gfunk.bootstrap.default_download_dirs", lambda: [tmp_path])
    monkeypatch.setattr(cli, "fzf_pick", lambda *_a, **_kw: None)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _prompt: answers.pop(0))
    chosen = cli.choose_download()
    assert chosen == (None if expected is None else tmp_path / expected)
    assert answers == []
