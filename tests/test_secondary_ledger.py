# -*- coding: utf-8 -*-
import os, sys, tempfile, json, shutil
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import orchestrator as O, msg_ledger as ml
tmp = tempfile.mkdtemp()
old_ld, old_sp = ml._LEDGER_DIR, O.secondary_history_path
ml._LEDGER_DIR = os.path.join(tmp, "ledger")
legacy = os.path.join(tmp, "latest_secondary_history_test_开发.json")
O.secondary_history_path = lambda slot, project="": legacy
try:
    O._save_secondary_state(2, "测试项目", [{"content": "用户问:hi\n回答:hello", "timestamp": 123}], "摘要A")
    assert O._load_secondary_digest(2, "测试项目") == "摘要A"
    assert O._load_secondary_history(2, "测试项目")[0]["content"].endswith("hello")
    open(legacy, "w", encoding="utf-8").write(json.dumps({"digest": "D", "messages": [{"content": "用户问:old\n回答:r", "timestamp": 1}]}, ensure_ascii=False))
    ml._LEDGER_DIR = os.path.join(tmp, "ledger2")
    assert O._load_secondary_digest(2, "测试项目2") == "D"
    assert O._load_secondary_history(2, "测试项目2")[0]["content"].endswith("r")
    assert not os.path.exists(legacy) and os.path.exists(legacy + ".migrated")
    print("PASS secondary ledger")
finally:
    ml._LEDGER_DIR = old_ld; O.secondary_history_path = old_sp
    shutil.rmtree(tmp, ignore_errors=True)
