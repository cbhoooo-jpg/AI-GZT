# -*- coding: utf-8 -*-
import os,sys,tempfile,shutil
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import base_tools as bt
tmp=tempfile.mkdtemp(); f=os.path.join(tmp,"a.txt")
try:
    bt.write_text_file(f,"a\n",False)
    bt.write_text_file(f,"b\n",True)
    assert open(f,encoding="utf-8").read()=="a\nb\n"
    bt.write_text_file(f,"c",False)
    bt.write_text_file(f,"d",True)
    assert open(f,encoding="utf-8").read()=="c\nd"
    bt.write_text_file(f,"e",False)
    print("PASS write append")
finally: shutil.rmtree(tmp,ignore_errors=True)
