import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "release.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release = _load()


@pytest.mark.parametrize("answer", ["y", "yes", " YES "])
def test_confirm_accepts_yes(monkeypatch: pytest.MonkeyPatch, answer: str) -> None:
    monkeypatch.setattr("builtins.input", lambda _prompt: answer)
    assert release.confirm("Go?") is True


@pytest.mark.parametrize("answer", ["n", "", "maybe"])
def test_confirm_rejects_other(monkeypatch: pytest.MonkeyPatch, answer: str) -> None:
    monkeypatch.setattr("builtins.input", lambda _prompt: answer)
    assert release.confirm("Go?") is False


def test_confirm_without_tty_declines(monkeypatch: pytest.MonkeyPatch) -> None:
    def eof(_prompt: str) -> str:
        raise EOFError

    monkeypatch.setattr("builtins.input", eof)
    assert release.confirm("Go?") is False


def test_abort_exits_nonzero() -> None:
    with pytest.raises(SystemExit) as exc:
        release.abort()
    assert exc.value.code == 1


def test_edit_changelog_skips_when_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kw: object) -> str:
        calls.append(cmd)
        return ""

    monkeypatch.setattr(release, "run", fake_run)
    release.edit_changelog(tmp_path, "1.0.0")
    assert calls == []


class Session:
    """A release run with the terminal and every command scripted."""

    def __init__(self, answers: list[str], *, dirty: bool = False) -> None:
        self.answers = answers
        self.dirty = dirty
        self.commands: list[str] = []

    def run(self, cmd: list[str], **_kw: object) -> str:
        line = " ".join(cmd)
        self.commands.append(line)
        if line == "git status --porcelain":
            return " M src/gfunk/cli.py" if self.dirty else ""
        return "1.2.0" if line.endswith("cz version") else ""

    def did(self, command: str) -> bool:
        return command in self.commands

    def play(self, monkeypatch: pytest.MonkeyPatch) -> int:
        monkeypatch.setattr(release, "run", self.run)
        monkeypatch.setattr("builtins.input", lambda _prompt: self.answers.pop(0))
        try:
            release.main()
        except SystemExit as stopped:
            return int(stopped.code or 0)
        return 0


BUMP = "uv run cz bump --yes"


@pytest.mark.parametrize(
    ("answers", "code", "built", "bumped", "pushed"),
    [
        (["n"], 1, False, False, False),
        (["y", "n"], 1, False, False, False),
        (["y", "y", "n"], 0, True, True, False),
        (["y", "y", "y"], 0, True, True, True),
    ],
    ids=["declined", "declined-after-checks", "kept-local", "released"],
)
def test_each_checkpoint_stops_everything_after_it(
    monkeypatch: pytest.MonkeyPatch,
    answers: list[str],
    code: int,
    *,
    built: bool,
    bumped: bool,
    pushed: bool,
) -> None:
    reached_checks = answers[0] == "y"
    session = Session(answers)
    assert session.play(monkeypatch) == code
    checks = "uv run pre-commit run --all-files"
    assert session.did(checks) is reached_checks
    assert session.did("uv build") is built
    assert session.did(BUMP) is bumped
    edited = [c for c in session.commands if c.endswith("CHANGELOG.md")]
    assert bool(edited) is bumped, "the notes are opened once there is a bump"
    assert session.did("git push") is pushed
    assert session.did("git push --tags") is pushed


def test_a_dirty_tree_never_gets_as_far_as_a_question(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session = Session([], dirty=True)
    assert session.play(monkeypatch) == 1
    assert session.commands == ["git status --porcelain"]
    assert "Working tree is dirty" in capsys.readouterr().out


@pytest.fixture
def bumped_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A real git repo, just after `cz bump`: a commit tagged v1.2.0."""
    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tname = Test\n\temail = test@example.com\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    (repo / "CHANGELOG.md").write_text("## v1.2.0\n")
    release.run(["git", "init", "-q"])
    release.run(["git", "add", "."])
    release.run(["git", "commit", "-qm", "bump: 1.2.0"])
    release.run(["git", "tag", "v1.2.0"])
    return repo


@pytest.mark.parametrize(
    ("script", "notes"),
    [
        ('echo "- A better note" >> "$1"', "## v1.2.0\n- A better note"),
        ("true", "## v1.2.0"),
    ],
    ids=["edited", "left-alone"],
)
def test_changelog_edits_land_in_the_tagged_commit(
    bumped_repo: Path, script: str, notes: str
) -> None:
    editor = bumped_repo.parent / "editor"
    editor.write_text(f"#!/bin/sh\n{script}\n")
    editor.chmod(0o755)
    release.run(["git", "config", "core.editor", str(editor)])

    release.edit_changelog(bumped_repo, "1.2.0")

    def git(*args: str) -> str:
        return str(release.run(["git", *args], capture=True))

    assert git("show", "v1.2.0:CHANGELOG.md") == notes
    assert git("rev-parse", "v1.2.0") == git("rev-parse", "HEAD")
    assert git("rev-list", "--count", "HEAD") == "1"
    assert git("status", "--porcelain") == ""
