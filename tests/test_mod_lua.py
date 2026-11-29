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


def test_lua_sources_compile() -> None:
    lua = lupa.LuaRuntime(unpack_returned_tuples=True)
    for path in (
        "mod/timebox/state.lua",
        "mod/timebox/api.lua",
        "mod/timebox/ui.lua",
        "mod/timebox/init.lua",
    ):
        lua.execute(f'assert(loadfile("{ROOT / path}"))')


def test_lifecycle_lua() -> None:
    _run("tests/mod/test_lifecycle.lua")


def test_ui_lua() -> None:
    _run("tests/mod/test_ui.lua")



