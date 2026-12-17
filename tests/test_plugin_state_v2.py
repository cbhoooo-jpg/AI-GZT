# -*- coding: utf-8 -*-
import os, sys, tempfile, shutil, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tool_template_manager as _Tmod
T = _Tmod.ToolTemplateManager
tmp = tempfile.mkdtemp()
orig = (T.PLUGIN_DIR, T.PLUGIN_STATE_FILE, T.PLUGIN_TEMPLATE_DIR)
try:
    T.PLUGIN_DIR = os.path.join(tmp, "plugins")
    T.PLUGIN_STATE_FILE = os.path.join(tmp, "plugin_state.json")
    T.PLUGIN_TEMPLATE_DIR = os.path.join(tmp, "plugin_templates")
    os.makedirs(os.path.join(T.PLUGIN_DIR, "demo"), exist_ok=True)
    manifest = {
        "plugin_id": "demo", "name": "演示", "description": "demo",
        "entry": "main.py", "parameters": [{"name": "x", "required": False}],
        "api_version": "2", "runtime": "python", "capabilities": ["demo.echo"],
        "enabled": True,
    }
    open(os.path.join(T.PLUGIN_DIR, "demo", "plugin.json"), "w", encoding="utf-8").write(json.dumps(manifest, ensure_ascii=False))
    open(os.path.join(T.PLUGIN_DIR, "demo", "main.py"), "w", encoding="utf-8").write("def run(params):\n    return 'ok'\n")
    T.load_plugins()
    assert T.is_enabled("demo"), "default enabled"
    c = T.get_plugin_config("demo")
    assert c["runtime"] == "python" and c["api_version"] == "2" and c["capabilities"] == ["demo.echo"]
    T.set_plugin_enabled("demo", False)
    T.load_plugins()
    assert not T.is_enabled("demo"), "disabled should persist after reload"
    import plugin_tools
    r = plugin_tools.set_enabled("demo", True)
    assert "启用" in r and T.is_enabled("demo")
    print("PASS plugin manifest v2 + persistent state")
finally:
    T.PLUGIN_DIR, T.PLUGIN_STATE_FILE, T.PLUGIN_TEMPLATE_DIR = orig
    shutil.rmtree(tmp, ignore_errors=True)
