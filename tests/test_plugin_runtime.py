# -*- coding: utf-8 -*-
import os, sys, tempfile, shutil, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tool_template_manager as tm
T = tm.ToolTemplateManager
tmp = tempfile.mkdtemp()
orig = (T.PLUGIN_DIR, T.PLUGIN_STATE_FILE, T.PLUGIN_TEMPLATE_DIR)
try:
    T.PLUGIN_DIR = os.path.join(tmp, "plugins")
    T.PLUGIN_STATE_FILE = os.path.join(tmp, "plugin_state.json")
    T.PLUGIN_TEMPLATE_DIR = os.path.join(tmp, "plugin_templates")
    d = os.path.join(T.PLUGIN_DIR, "clidemo")
    os.makedirs(d)
    manifest = {
        "plugin_id": "clidemo", "name": "CLI演示", "description": "cli",
        "entry": "main.py", "parameters": [{"name": "x", "required": False}],
        "runtime": "cli", "api_version": "2", "command": sys.executable,
        "args": ["-c", "import sys,json; print('CLI:'+json.load(sys.stdin)['x'])"],
    }
    open(os.path.join(d, "plugin.json"), "w", encoding="utf-8").write(json.dumps(manifest, ensure_ascii=False))
    T.load_plugins()
    import plugin_runtime
    out = plugin_runtime.execute_cli("clidemo", {"x": "ok"})
    assert out.strip() == "CLI:ok", out
    print("PASS plugin CLI runtime")
finally:
    T.PLUGIN_DIR, T.PLUGIN_STATE_FILE, T.PLUGIN_TEMPLATE_DIR = orig
    shutil.rmtree(tmp, ignore_errors=True)
