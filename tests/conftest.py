"""Shared fixtures."""
import os

import pytest
from fake_chain import FakeChain

from gasreef import cli
from gasreef.rpc import Rpc
from gasreef.runner import address_of


@pytest.fixture
def world(tmp_path, monkeypatch):
    ks = {x: "0x" + os.urandom(32).hex() for x in "ABC"}
    env = "".join(f"GASREEF_KEY_{x}={k}\n" for x, k in ks.items())
    (tmp_path / ".env").write_text(env)
    monkeypatch.chdir(tmp_path)
    addr = {x: address_of(k) for x, k in ks.items()}
    chain = FakeChain(addr.values(), {addr["A"]: 2 * 10**16, addr["B"]: 10**16})
    monkeypatch.setattr(
        cli,
        "make_rpc",
        lambda args, env: Rpc("http://fake", transport=chain.transport, sleep=lambda s: None),
    )
    monkeypatch.setattr("gasreef.runner.time.sleep", lambda s: None)
    return chain, addr, tmp_path
