"""What each file action does to Drive, driven by its keys."""

import contextlib
from collections.abc import AsyncGenerator
from typing import Any

import pytest
from textual.containers import VerticalScroll
from textual.pilot import Pilot
from textual.widgets import ListView, Static

from gfunk import snoop_tui, vibe
from gfunk.snoop_tui import ActionMenuScreen, FileRowItem, FolderItem, SnoopApp
from gfunk.workspace import DOC_MIME, FOLDER_MIME, SHEET_MIME

pytestmark = pytest.mark.anyio


def entry(file_id: str, name: str, mime: str, parent: str = "root") -> dict[str, Any]:
    return {"id": file_id, "name": name, "mimeType": mime, "parents": [parent]}


class FakeDrive:
    """Files by id; moves and trashes change what the next listing returns."""

    def __init__(self) -> None:
        self.files = {
            f["id"]: f
            for f in (
                entry("f10", "10 Later", FOLDER_MIME),
                entry("f2", "2 Sooner", FOLDER_MIME),
                entry("deep", "Deep", FOLDER_MIME, "f2"),
                entry("doc", "Notes", DOC_MIME),
                entry("sheet", "Budget", SHEET_MIME),
                entry("text", "raw.txt", "text/plain"),
            )
        }

    def children(self, folder_id: str, **_kw: object) -> list[dict[str, Any]]:
        return [f for f in self.files.values() if f["parents"] == [folder_id]]

    def move(self, file_id: str, *, add_parent: str, remove_parent: str) -> None:
        assert self.files[file_id]["parents"] == [remove_parent]
        self.files[file_id]["parents"] = [add_parent]

    def trash(self, file_id: str) -> None:
        del self.files[file_id]

    def folder_names(self, ids: set[str]) -> dict[str, str]:
        return {i: self.files[i]["name"] for i in ids if i in self.files}

    def export(self, file_id: str, mime: str) -> bytes:
        return f"{file_id} as {mime}".encode()

    def sheet_tabs(self, _file_id: str) -> list[str]:
        return ["Q3"]

    def sample(self, file_id: str, tab: str, **_kw: object) -> list[dict[str, str]]:
        return [{"from": f"{file_id}!{tab}"}]


class Snoop:
    def __init__(self, app: SnoopApp, pilot: Pilot[None]) -> None:
        self.app = app
        self.pilot = pilot

    async def press(self, *keys: str) -> None:
        for key in keys:
            await self.pilot.press(key)
            await self.pilot.pause()

    def names(self) -> list[str]:
        rows = self.app.query_one(ListView).query(FileRowItem)
        return [row.item["name"] for row in rows if row.item is not None]

    async def highlight(self, index: int) -> None:
        self.app.screen.query_one(ListView).index = index
        await self.pilot.pause()

    async def act(self, name: str, action: str) -> None:
        """Open the file's action menu and choose `action` from it."""
        await self.highlight(self.names().index(name))
        await self.press("enter")
        menu = self.app.screen
        assert isinstance(menu, ActionMenuScreen)
        options = [str(s.content) for s in menu.query_one(ListView).query(Static)]
        await self.highlight(options.index(action))
        await self.press("enter")

    def folders(self) -> list[str]:
        rows = self.app.screen.query_one(ListView).query(FolderItem)
        return [row.folder["name"] for row in rows]

    async def pick_folder(self, name: str) -> None:
        await self.highlight(self.folders().index(name))
        await self.press("enter")

    def toasts(self) -> list[str]:
        return [n.message for n in self.app._notifications]


@pytest.fixture
def drive() -> FakeDrive:
    return FakeDrive()


@contextlib.asynccontextmanager
async def open_snoop(drive: FakeDrive) -> AsyncGenerator[Snoop]:
    app = SnoopApp(drive)  # ty: ignore[invalid-argument-type]
    async with app.run_test() as pilot:
        await pilot.pause()
        yield Snoop(app, pilot)


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """A headless app cannot hand its terminal over; pretend it did."""
    monkeypatch.setattr(SnoopApp, "suspend", lambda _app: contextlib.nullcontext())


async def test_moving_a_file_takes_it_out_of_the_listing(drive: FakeDrive) -> None:
    async with open_snoop(drive) as snoop:
        await snoop.act("Notes", "Move")
        await snoop.pick_folder("2 Sooner")
        await snoop.pick_folder("Deep")
        await snoop.pick_folder("· move here ·")
        assert "Notes" not in snoop.names()
        assert snoop.toasts() == ["Moved Notes → Deep"]
    assert drive.files["doc"]["parents"] == ["deep"]


async def test_the_folder_picker_sorts_by_number_and_climbs_back(
    drive: FakeDrive,
) -> None:
    async with open_snoop(drive) as snoop:
        await snoop.act("Notes", "Move")
        top = ["· move here ·", "2 Sooner", "10 Later"]
        assert snoop.folders() == top
        await snoop.press("j", "j", "k", "enter")
        assert snoop.folders() == ["· move here ·", ".. (up)", "Deep"]
        await snoop.pick_folder(".. (up)")
        assert snoop.folders() == top
        await snoop.press("escape")
        assert "Notes" in snoop.names()
    assert drive.files["doc"]["parents"] == ["root"]


@pytest.mark.parametrize(("answer", "trashed"), [("y", True), ("n", False)])
async def test_delete_asks_first(
    drive: FakeDrive, answer: str, *, trashed: bool
) -> None:
    async with open_snoop(drive) as snoop:
        await snoop.act("raw.txt", "Delete")
        await snoop.press(answer)
        assert ("raw.txt" not in snoop.names()) is trashed
        assert bool(snoop.toasts()) is trashed
    assert ("text" not in drive.files) is trashed


async def test_viewing_a_doc_shows_its_text(drive: FakeDrive) -> None:
    async with open_snoop(drive) as snoop:
        await snoop.act("Notes", "View")
        assert snoop.toasts() == ["doc as text/plain"]


@pytest.mark.usefixtures("terminal")
async def test_viewing_a_sheet_opens_its_first_tab_in_vibe(
    drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[list[dict[str, str]]] = []

    class FakeVibe:
        def __init__(self, rows: list[dict[str, str]]) -> None:
            self.rows = rows

        async def run_async(self) -> None:
            opened.append(self.rows)

    monkeypatch.setattr(vibe, "VibeApp", FakeVibe)
    async with open_snoop(drive) as snoop:
        await snoop.act("Budget", "View (Vibe TUI)")
        await snoop.app.workers.wait_for_complete()
    assert opened == [[{"from": "sheet!Q3"}]]


@pytest.mark.usefixtures("terminal")
@pytest.mark.parametrize(
    ("name", "printed", "toasts"),
    [
        ("Notes", "doc as text/plain", []),
        ("Budget", "", ["Budget is not a Doc — use View."]),
    ],
)
async def test_print_writes_docs_and_refuses_the_rest(
    drive: FakeDrive,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    printed: str,
    toasts: list[str],
) -> None:
    written: list[str] = []
    async with open_snoop(drive) as snoop:
        monkeypatch.setattr(snoop_tui.sys.stdout, "write", written.append)
        await snoop.act(name, "Print")
        assert snoop.toasts() == toasts
    assert "".join(written) == printed


async def test_the_up_row_leaves_the_folder(drive: FakeDrive) -> None:
    async with open_snoop(drive) as snoop:
        await snoop.highlight(snoop.names().index("2 Sooner"))
        await snoop.press("enter")
        assert snoop.names() == ["Deep"]
        await snoop.highlight(0)
        await snoop.press("enter")
        assert "Notes" in snoop.names()


async def test_j_and_k_move_the_list_or_scroll_the_preview(
    drive: FakeDrive, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = "\n".join(f"line {i}" for i in range(200))
    monkeypatch.setattr(drive, "export", lambda *_a: text.encode())
    monkeypatch.setattr(snoop_tui, "PREVIEW_DEBOUNCE_SECONDS", 0.01)
    async with open_snoop(drive) as snoop:
        rows = snoop.app.query_one(ListView)
        start = snoop.names().index("Notes")
        await snoop.highlight(start)
        preview_text = snoop.app.query_one("#preview-text", Static)
        for _ in range(500):
            if "line 199" in str(preview_text.content):
                break
            await snoop.pilot.pause(0.01)
        await snoop.press("j")
        assert rows.index == start + 1
        await snoop.press("k")
        assert rows.index == start

        preview = snoop.app.query_one("#preview", VerticalScroll)
        assert "line 199" in str(preview_text.content)
        await snoop.press("tab", "j", "j")
        await snoop.pilot.pause(0.3)
        assert preview.scroll_target_y == 2
        await snoop.press("k")
        assert preview.scroll_target_y == 1
        assert rows.index == start
