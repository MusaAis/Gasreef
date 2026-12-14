import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_docs", ROOT / "scripts" / "check_docs.py")
cd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cd)


def test_matching_web_count_passes():
    assert cd.check_web_count({"Web tests": "87"}, 87) == []


def test_wrong_or_missing_web_count_fails():
    assert cd.check_web_count({"Web tests": "86"}, 87)
    assert cd.check_web_count({}, 87)


def test_no_node_leaves_the_row_unchecked(monkeypatch):
    monkeypatch.setattr(cd.shutil, "which", lambda name: None)
    assert cd.collect_web_count(ROOT) is None


def test_a_tree_without_web_tests_is_skipped(tmp_path):
    assert cd.collect_web_count(tmp_path) is None
