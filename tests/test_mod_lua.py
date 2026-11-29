from __future__ import annotations

import os
from pathlib import Path

import lupa

ROOT = Path(__file__).resolve().parents[1]


def _run(script: str) -> None:
    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    previous = os.getcwd()
    os.chdir(ROOT)
    try:
        lua.execute(f'package.path = "{ROOT}/?.lua;" .. package.path')
        lua.execute(f'dofile("{ROOT / script}")')
    finally:
        os.chdir(previous)


def test_state_lua() -> None:
    _run("tests/mod/test_state.lua")


def test_api_lua() -> None:
    _run("tests/mod/test_api.lua")
