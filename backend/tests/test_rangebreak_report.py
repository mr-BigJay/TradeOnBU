from pathlib import Path
import json
import pytest

from app.routes.rangebreak_report import load_report


def test_missing_snapshot(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_report(tmp_path/"missing.json")


def test_rejects_bad_snapshot(tmp_path):
    p=tmp_path/"status.json"
    p.write_text(json.dumps({"state":"ok","secret":"not exposed"}))
    with pytest.raises(ValueError):
        load_report(p)
    p.write_bytes(b"x"*(1024*1024+1))
    with pytest.raises(ValueError):
        load_report(p)


def test_rejects_symlink(tmp_path):
    real=tmp_path/"other.json"
    real.write_text("{}")
    p=tmp_path/"status.json"
    p.symlink_to(real)
    with pytest.raises(OSError):
        load_report(p)
