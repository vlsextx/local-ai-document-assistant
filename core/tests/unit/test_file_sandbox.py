"""File sandbox, per docs/specs/file-sandbox.md."""

import os
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from docassist.adapters.files import AccessDeniedError, DenyReason, FileSandbox

OUTSIDE_SECRET = b"DOCASSIST_LLAMA_API_KEY=sk-outside-secret"
OUTSIDE_DATA = b"outside data"


@dataclass(frozen=True)
class Tree:
    root: Path
    outside: Path


def make_tree(base: Path) -> Tree:
    """`base/root` is the document location; `base/outside` is a sibling folder with a secret."""
    root = base / "root"
    (root / "sub").mkdir(parents=True)
    (root / "notes.md").write_bytes(b"notes")
    (root / "sub" / "guide.md").write_bytes(b"guide")
    outside = base / "outside"
    outside.mkdir()
    (outside / ".env").write_bytes(OUTSIDE_SECRET)
    (outside / "data.md").write_bytes(OUTSIDE_DATA)
    return Tree(root.resolve(), outside.resolve())


@pytest.fixture
def tree(tmp_path: Path) -> Tree:
    return make_tree(tmp_path)


def denied(sandbox: FileSandbox, path: Path | str) -> DenyReason:
    with pytest.raises(AccessDeniedError) as excinfo:
        sandbox.read_bytes(path)
    return excinfo.value.reason


def symlink_or_skip(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError as error:  # Windows without Developer Mode
        pytest.skip(f"cannot create symbolic links here: {error}")


# Normal cases


def test_reads_a_file_by_relative_path(tree: Tree) -> None:
    assert FileSandbox(tree.root).read_bytes("notes.md") == b"notes"


def test_reads_a_file_in_a_subfolder(tree: Tree) -> None:
    assert FileSandbox(tree.root).read_bytes(Path("sub") / "guide.md") == b"guide"


def test_reads_a_file_by_absolute_path_inside_the_root(tree: Tree) -> None:
    assert FileSandbox(tree.root).read_bytes(tree.root / "sub" / "guide.md") == b"guide"


def test_allows_dot_dot_that_stays_inside_the_root(tree: Tree) -> None:
    assert FileSandbox(tree.root).read_bytes("sub/../notes.md") == b"notes"


@pytest.mark.parametrize(
    "name", ["env.md", "keys.md", "my.env.md", "keynote.txt", "npmrc.md", "kdbx.md"]
)
def test_reads_files_whose_names_only_resemble_secrets(tree: Tree, name: str) -> None:
    (tree.root / name).write_bytes(b"harmless")

    assert FileSandbox(tree.root).read_bytes(name) == b"harmless"


# Attacks: paths that leave the root


def test_denies_dot_dot_to_a_secret_outside(tree: Tree) -> None:
    assert denied(FileSandbox(tree.root), "../outside/.env") == DenyReason.OUTSIDE_ROOT


def test_denies_dot_dot_to_a_missing_file_outside(tree: Tree) -> None:
    # OUTSIDE_ROOT, not FileNotFoundError: the sandbox does not tell what exists outside.
    assert denied(FileSandbox(tree.root), "../.env") == DenyReason.OUTSIDE_ROOT


def test_denies_dot_dot_after_a_subfolder(tree: Tree) -> None:
    assert denied(FileSandbox(tree.root), "sub/../../outside/data.md") == DenyReason.OUTSIDE_ROOT


def test_denies_an_absolute_path_outside(tree: Tree) -> None:
    assert denied(FileSandbox(tree.root), tree.outside / "data.md") == DenyReason.OUTSIDE_ROOT


def test_denies_a_system_file(tree: Tree) -> None:
    system_file = r"C:\Windows\win.ini" if sys.platform == "win32" else "/etc/passwd"

    assert denied(FileSandbox(tree.root), system_file) == DenyReason.OUTSIDE_ROOT


def test_denies_a_symlink_to_a_file_outside(tree: Tree) -> None:
    symlink_or_skip(tree.root / "innocent.md", tree.outside / ".env")

    assert denied(FileSandbox(tree.root), "innocent.md") == DenyReason.OUTSIDE_ROOT


def test_denies_a_symlink_to_a_folder_outside(tree: Tree) -> None:
    symlink_or_skip(tree.root / "linked", tree.outside)

    assert denied(FileSandbox(tree.root), "linked/data.md") == DenyReason.OUTSIDE_ROOT


def test_denies_a_junction_to_a_folder_outside(tree: Tree) -> None:
    if sys.platform != "win32":  # a check in the body, so pyright on Linux skips the rest
        pytest.skip("junctions exist only on Windows")
    import _winapi  # Windows only; creating a junction needs no privileges

    _winapi.CreateJunction(str(tree.outside), str(tree.root / "junction"))

    assert denied(FileSandbox(tree.root), "junction/data.md") == DenyReason.OUTSIDE_ROOT


def test_error_message_is_the_reason_without_the_path(tree: Tree) -> None:
    with pytest.raises(AccessDeniedError) as excinfo:
        FileSandbox(tree.root).read_bytes("../outside/.env")

    assert str(excinfo.value) == "outside_root"


# Secrets inside the root


@pytest.mark.parametrize(
    "name",
    [
        ".env",
        ".ENV",
        ".env.local",
        "server.pem",
        "tls.key",
        "cert.p12",
        "cert.pfx",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519.pub",
        ".netrc",
        ".git-credentials",
        ".npmrc",
        ".pypirc",
        "passwords.kdbx",
    ],
)
def test_denies_secret_files_inside_the_root(tree: Tree, name: str) -> None:
    (tree.root / name).write_bytes(b"secret")

    assert denied(FileSandbox(tree.root), name) == DenyReason.SENSITIVE_FILE


def test_denies_a_secret_file_in_a_subfolder(tree: Tree) -> None:
    (tree.root / "sub" / ".env").write_bytes(b"secret")

    assert denied(FileSandbox(tree.root), "sub/.env") == DenyReason.SENSITIVE_FILE


def test_denies_a_harmless_named_symlink_to_a_secret_inside(tree: Tree) -> None:
    (tree.root / ".env").write_bytes(b"secret")
    symlink_or_skip(tree.root / "readme.md", tree.root / ".env")

    assert denied(FileSandbox(tree.root), "readme.md") == DenyReason.SENSITIVE_FILE


# Invalid input


def test_rejects_a_missing_root(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        FileSandbox(tmp_path / "missing")


def test_rejects_a_file_as_the_root(tree: Tree) -> None:
    with pytest.raises(NotADirectoryError):
        FileSandbox(tree.root / "notes.md")


def test_missing_file_inside_the_root_raises_file_not_found(tree: Tree) -> None:
    with pytest.raises(FileNotFoundError):
        FileSandbox(tree.root).read_bytes("missing.md")


def test_reading_a_folder_raises_an_os_error(tree: Tree) -> None:
    # IsADirectoryError on POSIX, PermissionError on Windows.
    with pytest.raises((IsADirectoryError, PermissionError)):
        FileSandbox(tree.root).read_bytes("sub")


# Listing (rule 6)

MARKDOWN = {".md"}


def junction_or_skip(target: Path, junction: Path) -> None:
    if sys.platform != "win32":  # a check in the body, so pyright on Linux skips the rest
        pytest.skip("junctions exist only on Windows")
    import _winapi  # Windows only; creating a junction needs no privileges

    _winapi.CreateJunction(str(target), str(junction))


def test_lists_the_files_of_the_root_sorted_with_slashes(tree: Tree) -> None:
    (tree.root / "sub" / "deeper").mkdir()
    (tree.root / "sub" / "deeper" / "a.md").write_bytes(b"a")

    assert FileSandbox(tree.root).list_files(suffixes=MARKDOWN) == [
        "notes.md",
        "sub/deeper/a.md",
        "sub/guide.md",
    ]


def test_lists_the_files_of_a_subfolder(tree: Tree) -> None:
    assert FileSandbox(tree.root).list_files("sub", suffixes=MARKDOWN) == ["sub/guide.md"]


def test_filters_by_suffix_ignoring_case(tree: Tree) -> None:
    (tree.root / "README.MD").write_bytes(b"readme")
    (tree.root / "data.txt").write_bytes(b"text")
    (tree.root / "md").write_bytes(b"no suffix")

    assert FileSandbox(tree.root).list_files(suffixes=MARKDOWN) == [
        "README.MD",
        "notes.md",
        "sub/guide.md",
    ]


def test_leaves_out_sensitive_names(tree: Tree) -> None:
    (tree.root / "id_rsa.md").write_bytes(b"secret")
    (tree.root / "sub" / ".env.md").write_bytes(b"secret")

    assert FileSandbox(tree.root).list_files(suffixes=MARKDOWN) == ["notes.md", "sub/guide.md"]


def test_leaves_out_a_link_to_a_file_outside(tree: Tree) -> None:
    symlink_or_skip(tree.root / "linked.md", tree.outside / "data.md")

    assert FileSandbox(tree.root).list_files(suffixes=MARKDOWN) == ["notes.md", "sub/guide.md"]


def test_does_not_follow_a_link_to_a_folder_outside(tree: Tree) -> None:
    symlink_or_skip(tree.root / "linked", tree.outside)

    assert FileSandbox(tree.root).list_files(suffixes=MARKDOWN) == ["notes.md", "sub/guide.md"]


def test_does_not_follow_a_junction_to_a_folder_outside(tree: Tree) -> None:
    junction_or_skip(tree.outside, tree.root / "junction")

    assert FileSandbox(tree.root).list_files(suffixes=MARKDOWN) == ["notes.md", "sub/guide.md"]


def test_does_not_loop_on_a_junction_to_the_root(tree: Tree) -> None:
    junction_or_skip(tree.root, tree.root / "sub" / "loop")

    assert FileSandbox(tree.root).list_files(suffixes=MARKDOWN) == ["notes.md", "sub/guide.md"]


def test_lists_an_empty_folder(tree: Tree) -> None:
    (tree.root / "empty").mkdir()

    assert FileSandbox(tree.root).list_files("empty", suffixes=MARKDOWN) == []


def test_denies_listing_a_folder_outside(tree: Tree) -> None:
    with pytest.raises(AccessDeniedError) as excinfo:
        FileSandbox(tree.root).list_files("..", suffixes=MARKDOWN)

    assert excinfo.value.reason == DenyReason.OUTSIDE_ROOT


def test_listing_a_file_raises_not_a_directory(tree: Tree) -> None:
    with pytest.raises(NotADirectoryError):
        FileSandbox(tree.root).list_files("notes.md", suffixes=MARKDOWN)


# Property: no path made of `..`, `.` and names of the tree leaks the outside files


@pytest.fixture(scope="module")
def shared_tree(tmp_path_factory: pytest.TempPathFactory) -> Tree:
    tree = make_tree(tmp_path_factory.mktemp("sandbox"))
    (tree.root / ".env").write_bytes(b"inside secret")
    return tree


SEGMENTS = ["..", ".", "root", "sub", "outside", "notes.md", "guide.md", "data.md", ".env"]
INSIDE_CONTENTS = {b"notes", b"guide"}


@given(segments=st.lists(st.sampled_from(SEGMENTS), min_size=1, max_size=6))
def test_no_path_leaves_the_root(shared_tree: Tree, segments: list[str]) -> None:
    relative = "/".join(segments)
    # The test tree has no links, so lexical normalization gives the resolved path.
    target = Path(os.path.normpath(shared_tree.root / relative))
    sandbox = FileSandbox(shared_tree.root)

    if not target.is_relative_to(shared_tree.root):
        assert denied(sandbox, relative) == DenyReason.OUTSIDE_ROOT
    elif target.name == ".env":
        assert denied(sandbox, relative) == DenyReason.SENSITIVE_FILE
    else:
        try:
            content = sandbox.read_bytes(relative)
        except FileNotFoundError, IsADirectoryError, NotADirectoryError, PermissionError:
            return
        assert content in INSIDE_CONTENTS
