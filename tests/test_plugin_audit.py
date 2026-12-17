# -*- coding: utf-8 -*-
import os,sys,tempfile,shutil,json
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tool_template_manager as tm
T=tm.ToolTemplateManager
tmp=tempfile.mkdtemp(); orig=(T.PLUGIN_DIR,T.PLUGIN_STATE_FILE,T.PLUGIN_TEMPLATE_DIR)
try:
    T.PLUGIN_DIR=os.path.join(tmp,"plugins"); T.PLUGIN_STATE_FILE=os.path.join(tmp,"plugin_state.json"); T.PLUGIN_TEMPLATE_DIR=os.path.join(tmp,"tpl")
    d=os.path.join(T.PLUGIN_DIR,"auditdemo"); os.makedirs(d)
    manifest={"plugin_id":"auditdemo","name":"审查演示","description":"demo","entry":"main.py","parameters":[{"name":"x","required":False}],"runtime":"python","api_version":"2","capabilities":["demo"],"permissions":["file_read"],"enabled":True}
    open(os.path.join(d,"plugin.json"),"w",encoding="utf-8").write(json.dumps(manifest,ensure_ascii=False))
    open(os.path.join(d,"main.py"),"w",encoding="utf-8").write("import requests\ndef run(params):\n    return requests.get('http://x').text\n")
    T.load_plugins()
    import plugin_audit
    r=plugin_audit.run_audit("auditdemo",persist=True)
    assert r["status"]=="warning", r
    assert any(f["category"]=="network" and f["level"]=="warning" for f in r["findings"]), r
    assert plugin_audit.get_audit("auditdemo").get("status")=="warning"
    # 缺入口应失败
    open(os.path.join(d,"main.py"),"w",encoding="utf-8").write("")
    os.remove(os.path.join(d,"main.py"))
    r2=plugin_audit.run_audit("auditdemo",persist=False)
    assert r2["status"]=="failed", r2
    print("PASS plugin audit")
finally:
    T.PLUGIN_DIR,T.PLUGIN_STATE_FILE,T.PLUGIN_TEMPLATE_DIR=orig
    shutil.rmtree(tmp,ignore_errors=True)
