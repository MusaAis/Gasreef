import json
import pathlib
import sys

from fakes_monitor import make_monitor

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "scripts"))
import record_watch  # noqa: E402


def test_watch_records_are_replayed_without_network(tmp_path):
    chain, _, _ = make_monitor(1000)
    assert record_watch.main(["--out", str(tmp_path)], transport=chain.transport) == 0
    for kind in ("challenge", "warmup", "core"):
        folder = tmp_path / kind
        rpc_record = json.loads((folder / "rpc.json").read_text())
        report = json.loads((folder / "report.json").read_text())
        assert rpc_record["request"]["block"] == 1000
        assert all(
            not any(tag in json.dumps(entry["params"]) for tag in ('"latest"', '"pending"'))
            for entry in rpc_record["entries"]
        )
        assert report["block"] == 1000
