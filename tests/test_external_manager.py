# -*- coding: utf-8 -*-
import os,sys,tempfile,shutil,json
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tool_template_manager as tm
T=tm.ToolTemplateManager
tmp=tempfile.mkdtemp(); orig=(T.PLUGIN_DIR,T.PLUGIN_STATE_FILE,T.PLUGIN_TEMPLATE_DIR)
try:
    T.PLUGIN_DIR=os.path.join(tmp,"plugins"); T.PLUGIN_STATE_FILE=os.path.join(tmp,"plugin_state.json"); T.PLUGIN_TEMPLATE_DIR=os.path.join(tmp,"tpl")
    os.makedirs(T.PLUGIN_DIR)
    state={"ok":True,"name":"test-manager","version":"0.0.1","tool_count":1,"tools":["echo__echo_text"],"providers":[{"id":"echo","running":True,"tools":["echo_text"],"error":""}]}
    open(os.path.join(tmp,"state.json"),"w",encoding="utf-8").write(json.dumps(state,ensure_ascii=False))
    cfg={"enabled":True,"state_path":os.path.join(tmp,"state.json")}
    open(os.path.join(tmp,"plugin_manager.json"),"w",encoding="utf-8").write(json.dumps(cfg,ensure_ascii=False))
    os.environ["GZT_PLUGIN_MANAGER_CONFIG"]=os.path.join(tmp,"plugin_manager.json")
    import external_manager
    s=external_manager.get_summary()
    assert s["enabled"] and s["ok"] and s["tool_count"]==1, s
    assert s["providers"][0]["id"]=="echo"
    assert s["plugins"][0]["plugin_id"]=="echo"
    print("PASS external manager summary")
finally:
    os.environ.pop("GZT_PLUGIN_MANAGER_CONFIG",None)
    T.PLUGIN_DIR,T.PLUGIN_STATE_FILE,T.PLUGIN_TEMPLATE_DIR=orig
    shutil.rmtree(tmp,ignore_errors=True)
