# -*- coding: utf-8 -*-
import os,sys,tempfile,shutil,json,subprocess
sys.path.insert(0, r"D:\AI仓库文件夹\AI智能助手")
import tool_template_manager as tm
T=tm.ToolTemplateManager
tmp=tempfile.mkdtemp(); orig=(T.PLUGIN_DIR,T.PLUGIN_STATE_FILE,T.PLUGIN_TEMPLATE_DIR)
try:
    repo=os.path.join(tmp,"repo"); os.makedirs(os.path.join(repo,"demo"))
    open(os.path.join(repo,"demo","plugin.json"),"w",encoding="utf-8").write(json.dumps({"plugin_id":"gitdemo","name":"Git演示","description":"git","entry":"main.py","parameters":[{"name":"x","required":False}],"runtime":"python","api_version":"2","capabilities":["demo.git"]},ensure_ascii=False))
    open(os.path.join(repo,"demo","main.py"),"w",encoding="utf-8").write("def run(params):\n    return 'git-ok'\n")
    subprocess.run(["git","init"],cwd=repo,capture_output=True)
    subprocess.run(["git","add","."],cwd=repo,capture_output=True)
    subprocess.run(["git","-c","user.email=t@t","-c","user.name=t","commit","-m","init"],cwd=repo,capture_output=True)
    T.PLUGIN_DIR=os.path.join(tmp,"plugins"); T.PLUGIN_STATE_FILE=os.path.join(tmp,"state.json"); T.PLUGIN_TEMPLATE_DIR=os.path.join(tmp,"tpl")
    import plugin_tools
    url="file:///"+repo.replace("\\","/")
    out=plugin_tools.install_git(url,subdir="demo")
    print(out)
    assert "已从 Git 安装" in out, out
    print("PASS plugin git install")
finally:
    T.PLUGIN_DIR,T.PLUGIN_STATE_FILE,T.PLUGIN_TEMPLATE_DIR=orig
    shutil.rmtree(tmp,ignore_errors=True)
