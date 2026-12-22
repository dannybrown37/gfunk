import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult

from gfunk.cache import Cache
from gfunk.mothership import TOOL_PREFIX, build_server, run
from conftest import build_drive, build_sheets

from gfunk.workspace import DOC_MIME, Workspace


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    return Workspace(
        drive=build_drive([{"files": [{"id": "1", "name": "Q3"}]}]),
        sheets=build_sheets([["Name"], ["Ada"]]),
        cache=Cache(tmp_path / "c.db"),
    )


def test_building_the_server_does_not_require_credentials() -> None:
    def explode() -> Workspace:
        raise AssertionError("the factory must not run until a tool is called")

    build_server(explode)


def test_every_tool_is_namespaced(workspace: Workspace) -> None:
    server = build_server(lambda: workspace)
    tools = asyncio.run(server.list_tools())
    assert tools
    assert all(t.name.startswith(TOOL_PREFIX) for t in tools)


@pytest.mark.parametrize(
    "verb",
    [
        f"{TOOL_PREFIX}snoop",
        f"{TOOL_PREFIX}sample",
        f"{TOOL_PREFIX}regulate",
        f"{TOOL_PREFIX}peep",
    ],
)
def test_the_expected_verbs_are_registered(workspace: Workspace, verb: str) -> None:
    server = build_server(lambda: workspace)
    tools = asyncio.run(server.list_tools())
    assert verb in {t.name for t in tools}


def test_every_tool_documents_itself(workspace: Workspace) -> None:
    server = build_server(lambda: workspace)
    tools = asyncio.run(server.list_tools())
    assert all(t.description for t in tools)


def test_snoop_tool_reaches_the_workspace(workspace: Workspace) -> None:
    server = build_server(lambda: workspace)
    result = asyncio.run(server.call_tool(f"{TOOL_PREFIX}snoop", {"term": "Q3"}))
    assert "Q3" in str(result)


def test_tools_filter_limits_registered_tools(workspace: Workspace) -> None:
    server = build_server(lambda: workspace, tools={"snoop", "peep"})
    tools = asyncio.run(server.list_tools())
    names = {t.name for t in tools}
    assert names == {f"{TOOL_PREFIX}snoop", f"{TOOL_PREFIX}peep"}


def test_tools_filter_none_registers_all(workspace: Workspace) -> None:
    all_server = build_server(lambda: workspace)
    filtered_server = build_server(lambda: workspace, tools=None)
    all_tools = asyncio.run(all_server.list_tools())
    filtered_tools = asyncio.run(filtered_server.list_tools())
    assert {t.name for t in all_tools} == {t.name for t in filtered_tools}


def test_tools_filter_unknown_name_raises() -> None:
    with pytest.raises(ValueError, match="bogus"):
        build_server(tools={"bogus"})


def test_the_workspace_is_connected_once_and_reused(workspace: Workspace) -> None:
    calls = []

    def factory() -> Workspace:
        calls.append(1)
        return workspace

    server = build_server(factory)
    asyncio.run(server.call_tool(f"{TOOL_PREFIX}snoop", {"term": "a"}))
    asyncio.run(server.call_tool(f"{TOOL_PREFIX}snoop", {"term": "b"}))
    assert len(calls) == 1


def _call(ws: MagicMock, verb: str, args: dict[str, Any]) -> str:
    server = build_server(lambda: ws)
    return str(asyncio.run(server.call_tool(f"{TOOL_PREFIX}{verb}", args)))


def test_sample_tool_returns_rows_as_records() -> None:
    ws = MagicMock()
    ws.sample.return_value = [{"Name": "Ada"}]
    result = _call(
        ws, "sample", {"spreadsheet_id": "s1", "cell_range": "A1:B2", "limit": 5}
    )
    assert "Ada" in result
    ws.sample.assert_called_once_with("s1", "A1:B2", limit=5)


@pytest.mark.parametrize(
    ("shared_only", "private_listed"), [(True, False), (False, True)]
)
def test_regulate_tool_hides_private_files_unless_asked(
    *, shared_only: bool, private_listed: bool
) -> None:
    owner = {"id": "p0", "type": "user", "role": "owner", "emailAddress": "me@x.com"}
    ws = MagicMock()
    ws.sharing.return_value = [
        {"id": "1", "name": "Diary", "permissions": [owner]},
        {
            "id": "2",
            "name": "Flyer",
            "permissions": [owner, {"id": "p1", "type": "anyone", "role": "reader"}],
        },
    ]
    result = _call(ws, "regulate", {"limit": 7, "shared_only": shared_only})
    assert "Flyer" in result
    assert ("Diary" in result) is private_listed
    ws.sharing.assert_called_once_with(limit=7)


def test_dubs_tool_separates_proven_from_possible_duplicates() -> None:
    def pdf(file_id: str, name: str, md5: str) -> dict[str, Any]:
        mime = "application/pdf"
        return {"id": file_id, "name": name, "mimeType": mime, "md5Checksum": md5}

    def doc(file_id: str) -> dict[str, Any]:
        return {"id": file_id, "name": "Untitled", "mimeType": DOC_MIME}

    ws = MagicMock()
    ws.dubs.return_value = [
        pdf("e1", "a.pdf", "same"),
        pdf("e2", "b.pdf", "same"),
        pdf("e3", "a.pdf", "different"),
        doc("p1"),
        doc("p2"),
    ]
    server = build_server(lambda: ws)
    result = asyncio.run(server.call_tool(f"{TOOL_PREFIX}dubs", {}))
    assert isinstance(result, CallToolResult)
    found = result.structured_content
    assert found is not None
    ids = {
        kind: [[f["id"] for f in group] for group in groups]
        for kind, groups in found.items()
    }
    assert ids == {"exact": [["e1", "e2"]], "possible": [["p1", "p2"]]}


def test_peep_tool_returns_the_files_metadata() -> None:
    ws = MagicMock()
    ws.file_meta.return_value = {"id": "1", "webViewLink": "https://x/1"}
    assert "https://x/1" in _call(ws, "peep", {"file_id": "1"})
    ws.file_meta.assert_called_once_with("1")


def test_run_serves_only_the_chosen_tools_over_stdio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served: list[tuple[set[str], str]] = []

    def fake_run(server: MCPServer, transport: str) -> None:
        names = {t.name for t in asyncio.run(server.list_tools())}
        served.append((names, transport))

    monkeypatch.setattr(MCPServer, "run", fake_run)
    run({"peep"})
    assert served == [({f"{TOOL_PREFIX}peep"}, "stdio")]
