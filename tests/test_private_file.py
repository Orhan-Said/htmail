"""write_private leaves nothing behind when it is stopped part way."""
import pytest

from htmail.mail import private_file


def test_an_interrupt_mid_write_leaves_no_temporary_file(tmp_path):
    target = tmp_path / "accounts.json"
    target.write_bytes(b"old")

    def interrupt(fd, data):
        raise KeyboardInterrupt

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(private_file.os, "write", interrupt)
        with pytest.raises(KeyboardInterrupt):
            private_file.write_private(target, b"new")
    assert target.read_bytes() == b"old"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["accounts.json"]


def test_an_interrupt_after_the_rename_keeps_the_new_file(tmp_path):
    target = tmp_path / "accounts.json"
    target.write_bytes(b"old")

    def interrupt(directory):
        raise KeyboardInterrupt

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(private_file, "_sync_directory", interrupt)
        with pytest.raises(KeyboardInterrupt):
            private_file.write_private(target, b"new")
    assert target.read_bytes() == b"new"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["accounts.json"]
