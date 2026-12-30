import hashlib
import subprocess

import pytest

from nslib import hashing


def sha(b):
    return hashlib.sha256(b).hexdigest()


def test_digest_plain_text():
    assert hashing.digest("abc\n") == sha(b"abc\n")


def test_str_and_bytes_agree():
    assert hashing.digest("héllo\n") == hashing.digest("héllo\n".encode())


@pytest.mark.parametrize(
    "variant",
    [b"a\r\nb\r\n", b"a\rb\r", b"a\nb", b"a\nb\n\n\n", b"\xef\xbb\xbfa\nb\n", "\ufeffa\r\nb".encode()],
)
def test_normalization_gives_one_hash(variant):
    assert hashing.digest(variant) == sha(b"a\nb\n")


def test_content_changes_change_hash():
    assert hashing.digest("a\nb\n") != hashing.digest("a\nc\n")
    assert hashing.digest("a b\n") != hashing.digest("a  b\n")  # inner whitespace kept
    assert hashing.digest("a \n") != hashing.digest("a\n")  # trailing spaces kept


def test_empty_and_newlines_only():
    assert hashing.digest(b"") == sha(b"")
    assert hashing.digest(b"\n\n") == sha(b"")


def test_binary_is_not_normalized():
    data = b"\xff\xfe\r\n\x00"
    assert hashing.digest(data) == sha(data)


def test_matches_sha256sum(tmp_path):
    p = tmp_path / "f.md"
    p.write_bytes(b"line one\nline two\n")  # already normalized
    out = subprocess.run(["sha256sum", str(p)], capture_output=True, text=True, check=True).stdout
    assert hashing.digest_file(p) == out.split()[0]


def make_tree(root, files):
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


def test_tree_hash_stable_and_sensitive(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    make_tree(a, {"type.yaml": b"x: 1\n", "roles/lead.md": b"lead\n"})
    make_tree(b, {"roles/lead.md": b"lead\r\n", "type.yaml": b"x: 1"})  # other order, other line endings
    assert hashing.digest_tree(a) == hashing.digest_tree(b)

    (b / "roles" / "lead.md").write_bytes(b"lead2\n")
    assert hashing.digest_tree(a) != hashing.digest_tree(b)


def test_tree_hash_sees_renames_and_new_files(tmp_path):
    root = tmp_path / "t"
    make_tree(root, {"one.md": b"x\n"})
    before = hashing.digest_tree(root)
    (root / "one.md").rename(root / "two.md")
    assert hashing.digest_tree(root) != before
    renamed = hashing.digest_tree(root)
    make_tree(root, {"three.md": b""})
    assert hashing.digest_tree(root) != renamed


def test_tree_hash_includes_hidden(tmp_path):
    root = tmp_path / "t"
    make_tree(root, {"one.md": b"x\n"})
    before = hashing.digest_tree(root)
    make_tree(root, {".hidden/extra.md": b"sneaky\n"})
    with_dir = hashing.digest_tree(root)
    assert with_dir != before
    make_tree(root, {".env": b"X=1\n"})
    assert hashing.digest_tree(root) not in (before, with_dir)


def test_tree_hash_needs_a_folder(tmp_path):
    with pytest.raises(NotADirectoryError):
        hashing.digest_tree(tmp_path / "missing")


def test_short_and_matches():
    full = hashing.digest("x\n")
    assert hashing.short(full) == full[:4]
    assert hashing.matches(full, full[:4].upper())
    assert hashing.matches(full, full)
    assert not hashing.matches(full, full[:3])
    assert not hashing.matches(full, "zzzz")
    with pytest.raises(ValueError):
        hashing.short("abc")
