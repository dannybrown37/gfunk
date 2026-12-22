"""Keys the list screens share: moving, filtering, opening, backing out."""

from collections.abc import Callable
from datetime import date
from typing import Any
from unittest.mock import MagicMock

import pytest
from textual.app import App
from textual.containers import VerticalScroll
from textual.widgets import Input, ListView, OptionList, Static

from gfunk import browser, grind_tui, holla_tui
from gfunk.demo_data import DEMO_DUBS_ROWS, DEMO_REGULATE_ROWS
from gfunk.dubs_tui import DubsApp
from gfunk.grind_tui import GrindApp
from gfunk.holla_tui import HollaApp, LabelItem, MessageItem
from gfunk.regulate_tui import RegulateApp

pytestmark = pytest.mark.anyio


def dubs() -> App[Any]:
    return DubsApp(list(DEMO_DUBS_ROWS), workspace=MagicMock())


def regulate() -> App[Any]:
    return RegulateApp(list(DEMO_REGULATE_ROWS), workspace=MagicMock())


GROUPED = pytest.mark.parametrize("make", [dubs, regulate], ids=["dubs", "regulate"])


@GROUPED
async def test_j_and_k_skip_the_group_headers(make: Callable[[], App[Any]]) -> None:
    app = make()
    async with app.run_test() as pilot:
        rows = app.query_one(ListView)
        await pilot.press("g", "g")
        selectable = [i for i, row in enumerate(rows.children) if not row.disabled]
        await pilot.press("j")
        assert rows.index == selectable[1]
        await pilot.press("k")
        assert rows.index == selectable[0]


@GROUPED
async def test_enter_leaves_the_filter_and_escape_drops_it(
    make: Callable[[], App[Any]],
) -> None:
    app = make()
    async with app.run_test() as pilot:
        await pilot.pause()
        rows = app.query_one(ListView)
        everything = len(rows.children)
        await pilot.press("/", *"zzz")
        await pilot.pause()
        assert len(rows.children) == 0
        await pilot.press("enter")
        await pilot.pause()
        assert rows.has_focus
        await pilot.press("escape")
        await pilot.pause()
        assert len(rows.children) == everything
        assert app.query_one("#filter-input", Input).value == ""
        assert app.is_running


@GROUPED
async def test_backing_out_of_the_action_menu_changes_nothing(
    make: Callable[[], App[Any]],
) -> None:
    app = make()
    async with app.run_test() as pilot:
        await pilot.press("g", "g", "enter")
        await pilot.pause()
        app.screen.query_one(OptionList)
        before = len(app.screen_stack)
        await pilot.press("escape")
        await pilot.pause()
        assert len(app.screen_stack) == before - 1
        assert app.is_running
        assert not app._notifications


# ── grind ────────────────────────────────────────────────────────────────


MEETING = {
    "summary": "Standup",
    "start": {"dateTime": "2024-08-26T09:00:00+00:00"},
    "end": {"dateTime": "2024-08-26T09:30:00+00:00"},
    "htmlLink": "https://calendar.google.com/event?eid=1",
}


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    urls: list[str] = []
    monkeypatch.setattr(browser, "register", lambda: None)
    monkeypatch.setattr(grind_tui.webbrowser, "open", urls.append)
    return urls


@pytest.mark.parametrize(
    ("keys", "event", "expected"),
    [
        (["j"], MEETING, [MEETING["htmlLink"]]),
        (["j", "k"], MEETING, []),
        (["j"], {k: v for k, v in MEETING.items() if k != "htmlLink"}, []),
    ],
    ids=["event", "day-header", "event-with-no-link"],
)
async def test_grind_opens_only_an_event_that_has_a_link(
    opened: list[str], keys: list[str], event: dict[str, Any], expected: list[str]
) -> None:
    app = GrindApp([event], start_date=date(2024, 8, 26), num_days=1)
    async with app.run_test() as pilot:
        app.query_one(ListView).index = 0
        await pilot.press(*keys, "O")
        await pilot.pause()
    assert opened == expected


async def test_grind_expands_and_collapses_an_event() -> None:
    app = GrindApp([MEETING], start_date=date(2024, 8, 26), num_days=1)
    async with app.run_test() as pilot:
        app.query_one(ListView).index = 0
        await pilot.press("j", "E")
        text = app.query_one(ListView).children[1].query_one(Static)
        assert "Duration: 30min" in str(text.content)
        await pilot.press("E")
        assert "Duration" not in str(text.content)


# ── holla ────────────────────────────────────────────────────────────────


INBOX = {
    "id": "INBOX",
    "name": "INBOX",
    "type": "system",
    "messages_total": 2,
    "messages_unread": 0,
}
WORK = {**INBOX, "id": "L1", "name": "Work", "type": "user", "messages_total": 1}


def message(message_id: str, subject: str) -> dict[str, Any]:
    return {
        "id": message_id,
        "from": "ada@example.com",
        "subject": subject,
        "snippet": "",
        "labels": ["INBOX"],
        "date": "1704153600000",
        "size": 10,
    }


@pytest.fixture
def mail(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    monkeypatch.setattr(holla_tui, "PREVIEW_DEBOUNCE_SECONDS", 0.01)
    ws = MagicMock()
    ws.gmail_messages.return_value = [message("m1", "Invoice"), message("m2", "Lunch")]
    ws.gmail_preview.return_value = "\n".join(f"line {i}" for i in range(200))
    ws.children.return_value = []
    return ws


def subjects(app: HollaApp) -> list[str]:
    return [row.message["subject"] for row in app.query(MessageItem)]


async def test_holla_keys_move_the_list_or_scroll_the_preview(mail: MagicMock) -> None:
    app = HollaApp([INBOX, WORK], workspace=mail)
    async with app.run_test() as pilot:
        rows = app.query_one(ListView)
        await pilot.pause()
        await pilot.press("j")
        assert rows.index == 1
        await pilot.press("tab")
        assert rows.has_focus, "there is no preview to focus on the label list"
        await pilot.press("k", "enter")
        text = app.query_one("#preview-text", Static)
        for _ in range(500):
            if "line 199" in str(text.content):
                break
            await pilot.pause(0.01)
        assert "line 199" in str(text.content)

        preview = app.query_one("#preview", VerticalScroll)
        await pilot.press("tab", "j", "j")
        assert preview.scroll_target_y == 2
        await pilot.press("k")
        assert preview.scroll_target_y == 1
        assert rows.index == 0
        await pilot.press("tab")
        assert rows.has_focus


async def test_holla_escape_drops_the_filter_then_the_label_then_quits(
    mail: MagicMock,
) -> None:
    app = HollaApp([INBOX, WORK], workspace=mail)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("/")
        assert not app.query_one("#filter-input").has_class("visible")

        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("/", *"lunch", "enter")
        await pilot.pause()
        assert subjects(app) == ["Lunch"]
        assert app.query_one(ListView).has_focus

        await pilot.press("escape")
        await pilot.pause()
        assert subjects(app) == ["Invoice", "Lunch"]
        await pilot.press("escape")
        await pilot.pause()
        assert [r.label_row["id"] for r in app.query(LabelItem)] == ["INBOX", "L1"]
        assert app.is_running
        await pilot.press("escape")
        await pilot.pause()
        assert not app.is_running


async def test_holla_says_when_an_archive_fails(mail: MagicMock) -> None:
    mail.gmail_archive_message.side_effect = RuntimeError("quota exceeded")
    app = HollaApp([INBOX], workspace=mail)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("a")
        await app.workers.wait_for_complete()
        await pilot.pause()
        toasts = [n.message for n in app._notifications]
        assert toasts == ["Archive failed: quota exceeded"]
        assert len(app.screen_stack) == 1, "the busy screen must not be left up"
        assert subjects(app) == ["Invoice", "Lunch"]


async def test_holla_prints_the_link_when_no_browser_opens(
    mail: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(holla_tui, "register", lambda: None)
    monkeypatch.setattr(holla_tui.webbrowser, "open", lambda _url: False)
    app = HollaApp([INBOX], workspace=mail)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("o")
        assert not app._notifications, "a label is not a message"
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("o")
        await pilot.pause()
        [toast] = [n.message for n in app._notifications]
    assert holla_tui.gmail_web_url("m1") in toast


@pytest.mark.parametrize("key", ["d", "a", "A", "o"])
async def test_holla_actions_do_nothing_in_an_empty_label(
    mail: MagicMock, key: str
) -> None:
    mail.gmail_messages.return_value = []
    app = HollaApp([INBOX], workspace=mail)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press(key)
        await pilot.pause()
        assert len(app.screen_stack) == 1
        assert not app._notifications
    mail.gmail_trash_message.assert_not_called()
    mail.gmail_archive_message.assert_not_called()


@pytest.mark.parametrize("view", ["label", "message"])
async def test_holla_backing_out_of_the_folder_picker_archives_nothing(
    mail: MagicMock, view: str
) -> None:
    app = HollaApp([INBOX], workspace=mail)
    async with app.run_test() as pilot:
        await pilot.pause()
        if view == "message":
            await pilot.press("enter")
            await pilot.pause()
        await pilot.press("A")
        await pilot.pause()
        assert len(app.screen_stack) == 2
        await pilot.press("j", "k", "escape")
        await pilot.pause()
        assert len(app.screen_stack) == 1
    mail.gmail_archive_message.assert_not_called()
    mail.gmail_archive_label.assert_not_called()
