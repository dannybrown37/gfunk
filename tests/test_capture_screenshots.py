import asyncio
import html
import importlib.util
import re
from collections.abc import Callable, Coroutine
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "capture_screenshots.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("capture_screenshots", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


capture = _load()


@pytest.mark.parametrize(
    ("svg", "expected"),
    [
        ("<svg>  \n</svg>\t", "<svg>\n</svg>\n"),
        ("<svg/>", "<svg/>\n"),
        ("a \r\nb ", "a\nb\n"),
    ],
)
def test_save_strips_trailing_whitespace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, svg: str, expected: str
) -> None:
    monkeypatch.setattr(capture, "SCREENSHOT_DIR", tmp_path)
    capture._save("x.svg", svg)
    assert (tmp_path / "x.svg").read_text() == expected


COMMITTED = SCRIPT.parent.parent / "docs" / "screenshots"
VIEWS = ["holla", "grind", "snoop", "dubs", "regulate", "vibe"]


def visible_text(svg: str) -> str:
    """What the screenshot shows, without its title, CSS or font names."""
    screen = svg[svg.index('<g class="') :]
    cells = re.findall(r"<text [^>]*>([^<]*)</text>", screen)
    return html.unescape("\n".join(cells)).replace("\xa0", " ")


# Per screenshot: text it shows, top to bottom, and text it must not show.
SHOWS: dict[str, tuple[list[str], list[str]]] = {
    "holla_labels.svg": (["INBOX (7", "Beat Tapes"], ["Warren G"]),
    "holla_messages.svg": (["Warren G", "Kurupt <", "Suga Free"], ["Beat Tapes"]),
    "holla_preview.svg": (["Warren G", "Minimoog"], []),
    "holla_filter.svg": (["warren", "Warren G <"], ["Kurupt <", "Suga Free"]),
    "holla_sorted.svg": (["Kurupt <", "Battlecat <", "Warren G <"], []),
    "grind_week.svg": (["Mon Aug 26", "Mix review", "Sun Sep 01"], []),
    "grind_expanded.svg": (["Mon Aug 26", "Mix review", "Sun Sep 01"], []),
    "snoop_browse.svg": (["Contracts/", "google-apps.folder", "Tour Rider"], []),
    "snoop_preview.svg": (["Sample Library", "google-apps.folder", "Tour"], []),
    "dubs_groups.svg": (["478.5KB reclaimable", "808_kick", "Possible"], []),
    "regulate_audit.svg": (["Contracts (3)", "PUBLIC", "INTERNAL"], []),
    "vibe_table.svg": (["Regulate", "DJ Quik", "Battlecat"], []),
    "vibe_search.svg": (["quik", "DJ Quik"], ["Battlecat", "Warren G"]),
}


@pytest.mark.parametrize("view", VIEWS)
def test_each_view_writes_the_screenshots_the_docs_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, view: str
) -> None:
    monkeypatch.setattr(capture, "SCREENSHOT_DIR", tmp_path)
    asyncio.run(getattr(capture, f"capture_{view}")())

    written = {p.name: visible_text(p.read_text()) for p in tmp_path.iterdir()}
    assert set(written) == {name for name in SHOWS if name.startswith(view)}
    assert set(written) == {p.name for p in COMMITTED.glob(f"{view}_*.svg")}
    for name, text in written.items():
        shown, hidden = SHOWS[name]
        position = 0
        for wanted in shown:
            position = text.find(wanted, position)
            assert position >= 0, f"{name}: no {wanted!r} where expected"
        assert [h for h in hidden if h in text] == [], name


def test_main_captures_every_view(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "docs" / "screenshots"
    monkeypatch.setattr(capture, "SCREENSHOT_DIR", out)

    def stub(view: str) -> Callable[[], Coroutine[None, None, None]]:
        async def write() -> None:
            capture._save(f"{view}_x.svg", "<svg/>")

        return write

    for view in VIEWS:
        monkeypatch.setattr(capture, f"capture_{view}", stub(view))
    capture.main()

    assert {path.name for path in out.iterdir()} == {f"{v}_x.svg" for v in VIEWS}
    assert {path.name.split("_")[0] for path in COMMITTED.iterdir()} == set(VIEWS)
