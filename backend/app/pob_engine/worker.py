"""Path of Building 2 calc worker (Windows).

Runs in its own process so a Lua error can never take the API server down.
It loads the user's installed PoB2 (its own LuaJIT ``lua51.dll`` and calc
modules) through ``headless.lua`` once, then answers JSON-line requests on
stdin:

    {"op": "load", "xml": "<PathOfBuilding2>...</PathOfBuilding2>"}
    {"op": "compare", "item": "Item Class: Bows\\n..."}

Every request gets exactly one JSON line back on stdout.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
from pathlib import Path

HEADLESS_LUA = Path(__file__).resolve().parent / "headless.lua"
LUA_GLOBALSINDEX = -10002


class LuaJit:
    def __init__(self, install_dir: Path) -> None:
        os.add_dll_directory(str(install_dir))
        lib = ctypes.CDLL(str(install_dir / "lua51.dll"))
        lib.luaL_newstate.restype = ctypes.c_void_p
        lib.luaL_openlibs.argtypes = [ctypes.c_void_p]
        lib.luaL_loadbuffer.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p]
        lib.lua_pcall.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        lib.lua_tolstring.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_size_t)]
        lib.lua_tolstring.restype = ctypes.c_char_p
        lib.lua_settop.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.lua_getfield.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p]
        lib.lua_pushlstring.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
        self.lib = lib
        self.state = lib.luaL_newstate()
        lib.luaL_openlibs(self.state)

    def _error(self) -> str:
        err = self.lib.lua_tolstring(self.state, -1, None)
        self.lib.lua_settop(self.state, 0)
        return err.decode("utf-8", errors="replace") if err else "unknown Lua error"

    def run(self, code: str) -> None:
        data = code.encode("utf-8")
        if self.lib.luaL_loadbuffer(self.state, data, len(data), b"poa") != 0:
            raise RuntimeError(self._error())
        if self.lib.lua_pcall(self.state, 0, 0, 0) != 0:
            raise RuntimeError(self._error())

    def call(self, function: str, arg: str) -> str:
        self.lib.lua_getfield(self.state, LUA_GLOBALSINDEX, function.encode("ascii"))
        data = arg.encode("utf-8")
        self.lib.lua_pushlstring(self.state, data, len(data))
        if self.lib.lua_pcall(self.state, 1, 1, 0) != 0:
            raise RuntimeError(self._error())
        out = self.lib.lua_tolstring(self.state, -1, None)
        self.lib.lua_settop(self.state, 0)
        return out.decode("utf-8", errors="replace") if out else "{}"


def boot(install_dir: Path) -> LuaJit:
    # PoB2 loads Data/, Modules/ and its C modules relative to its own folder.
    os.chdir(install_dir)
    lua = LuaJit(install_dir)
    user_path = tempfile.mkdtemp(prefix="poa-pob2-").replace("\\", "/") + "/"
    headless = str(HEADLESS_LUA).replace("\\", "/")
    lua.run(
        'package.path = "lua/?.lua;lua/?/init.lua;" .. package.path\n'
        'package.cpath = "./?.dll;" .. package.cpath\n'
        f"POA_USER_PATH = [[{user_path}]]\n"
        f"dofile([[{headless}]])\n"
    )
    return lua


def _reply(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def main() -> int:
    if len(sys.argv) < 2:
        _reply({"ok": False, "error": "usage: worker.py <PoB2 install dir>"})
        return 2
    try:
        lua = boot(Path(sys.argv[1]))
    except Exception as exc:  # noqa: BLE001 - report any boot failure to the parent
        _reply({"ok": False, "ready": False, "error": f"PoB2 failed to start: {exc}"})
        return 1
    _reply({"ok": True, "ready": True})

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            op = req.get("op")
            if op == "load":
                _reply(json.loads(lua.call("poa_load_build", str(req.get("xml") or ""))))
            elif op == "compare":
                _reply(json.loads(lua.call("poa_compare", str(req.get("item") or ""))))
            else:
                _reply({"ok": False, "error": f"unknown op: {op}"})
        except Exception as exc:  # noqa: BLE001 - one bad request must not kill the worker
            _reply({"ok": False, "error": str(exc)[:500]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
