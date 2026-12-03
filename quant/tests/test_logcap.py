import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import logcap


def test_below_cap_untouched(tmp_path):
    p = tmp_path / "a.log"; p.write_text("x" * 10)
    assert logcap.rotate_file(str(p), 100) is False
    assert p.read_text() == "x" * 10 and not (tmp_path / "a.log.1").exists()


def test_rotates_and_append_continues(tmp_path):
    p = tmp_path / "a.log"
    fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    os.write(fd, b"y" * 200)
    assert logcap.rotate_file(str(p), 100) is True
    assert (tmp_path / "a.log.1").read_bytes() == b"y" * 200
    assert p.stat().st_size == 0
    os.write(fd, b"new\n"); os.close(fd)
    assert p.read_bytes() == b"new\n"   # O_APPEND: no sparse hole after truncate


def test_missing_file(tmp_path):
    assert logcap.rotate_file(str(tmp_path / "nope.log"), 1) is False
