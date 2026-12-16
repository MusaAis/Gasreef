import argparse

from fakes_monitor import make_monitor
from gasreef import watch_cli


def run_watch(chain, env, sponsor):
    parser = argparse.ArgumentParser()
    watch_cli.add_arguments(parser)
    args = parser.parse_args(["--window", "40", "--sponsor", sponsor, "--json",
                              "--allow-empty", "C"])
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = watch_cli.run(args, env, transport=chain.transport)
    import json
    return code, json.loads(out.getvalue())


def test_every_sponsor_kind_reports_a_status():
    for kind in ("warmup", "core", "challenge"):
        chain, addr, env = make_monitor(1000)
        code, report = run_watch(chain, env, kind)
        assert report["status"] in ("OK", "WARN")
