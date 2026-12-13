#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""提示词同步脚本

扫描本目录下 `数字+名称.md` 角色提示词文件，将编号 N 映射到 models 数组 slot==N，
写入 persona_name / persona_prompt；将工具调用规则.md 全文写入所有槽位 fixed_prompt_1。
安全网:写前备份两个 json → 写后 json.load 校验 → 失败自动回滚。
支持 --dry-run:只打印计划，不实际写入。

用法:
  python 同步提示词.py            # 实际写入
  python 同步提示词.py --dry-run  # 预演
"""

import argparse
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_DIR = Path(__file__).resolve().parent
CONFIG_FILES = [
    PROJECT_ROOT / 'models_config.json',
    PROJECT_ROOT / 'models_config.example.json',
]
RULES_FILE = SCRIPT_DIR / '工具调用规则.md'
BASE_FILE = SCRIPT_DIR / '基座提示词.md'
SUB_FILE = SCRIPT_DIR / '基座_次级交互.md'
# 【2026-12-06】按槽位注入作业手册 → fixed_prompt_3（静态内容，可被缓存）
#   手册单独成文件，便于独立修改，不挤占人设字数
HANDBOOK_MAP = {
    1: '手册/主控速查.md',
    2: '手册/开发作业手册.md',
    3: '手册/审查作业手册.md',
}
FILE_PATTERN = re.compile(r'^(\d)(.+)\.md$')


def scan_persona_files():
    """扫描同目录下匹配 `数字+名称.md` 的文件，跳过工具调用规则

    返回 [(slot_no, persona_name, md_path), ...]
    """
    results = []
    for f in sorted(SCRIPT_DIR.glob('*.md')):
        m = FILE_PATTERN.match(f.name)
        if not m:
            continue
        slot_no = int(m.group(1))
        persona = m.group(2)
        if persona == '工具调用规则':
            continue
        results.append((slot_no, persona, f))
    return results

def load_json(path):
    """读取并解析 JSON 文件"""
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def make_backup(path):
    """备份文件到同目录 .bak_YYYYMMDD_HHMMSS，返回备份路径"""
    bak = path.with_name(f'{path.name}.bak_{datetime.now().strftime("%Y%m%d_%H%M%S")}')
    shutil.copy2(path, bak)
    return bak


def restore_backup(path, bak_path):
    """用备份回滚原文件"""
    shutil.copy2(bak_path, path)


def write_json(path, data):
    """将 data 写入 path（UTF-8、ensure_ascii=False、4 空格缩进）"""
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

def apply_changes(data, persona_files, rules_text, dry_run):
    """按扫描结果修改 models 数组

    只改 persona_name / persona_prompt / fixed_prompt_1 三个字段。
    返回 (changed, warnings)
    """
    models = data.get('models', [])
    by_slot = {m.get('slot'): m for m in models}
    changed = []
    warnings = []

    for slot_no, persona, md_path in persona_files:
        if slot_no not in by_slot:
            warnings.append(f'槽位不存在:slot={slot_no}（{md_path.name}）')
            continue
        text = md_path.read_text(encoding='utf-8').strip()
        def _strip_head(raw: str) -> str:
            """去掉文件开头的 # 标题与 > 说明，只保留从第一个 ## 开始的正文"""
            idx = raw.find('\n## ')
            return (raw[idx + 1:] if idx >= 0 else raw).strip()

        try:
            if md_path.name != '基座提示词.md':
                _base = _strip_head(BASE_FILE.read_text(encoding='utf-8'))
                _parts = [_base]
                if int(slot_no) != 1:
                    _parts.append(_strip_head(SUB_FILE.read_text(encoding='utf-8')))
                text = '\n\n---\n\n'.join(_parts) + '\n\n---\n\n' + text
        except Exception:
            pass
        if not text:
            warnings.append(f'空文件跳过:{md_path.name}')
            continue
        changed.append({'slot': slot_no, 'persona_name': persona,
                        'persona_prompt_chars': len(text)})
        if not dry_run:
            obj = by_slot[slot_no]
            obj['persona_name'] = persona
            obj['persona_prompt'] = text

    # 【2026-12-12】项目主线模板 → 主控槽位 fixed_prompt_2
    try:
        _ml_tpl = (SCRIPT_DIR / '项目主线模板.md').read_text(encoding='utf-8').strip()
        if 1 in by_slot:
            by_slot[1]['fixed_prompt_2'] = _ml_tpl
    except Exception as _ml_e:
        warnings.append(f'主线模板注入失败:{_ml_e}')

    if rules_text.strip():
        if dry_run:
            print(f'[DRY-RUN] 所有槽位 fixed_prompt_1 将写入工具调用规则全文（{len(rules_text)} 字符）')
        else:
            for m in models:
                m['fixed_prompt_1'] = rules_text

    # 【2026-12-06】作业手册 → fixed_prompt_3（按槽位注入，静态内容可缓存）
    for slot_no, rel in HANDBOOK_MAP.items():
        try:
            hp = SCRIPT_DIR / rel
            if not hp.exists():
                warnings.append(f'手册缺失:{rel}')
                continue
            htext = hp.read_text(encoding='utf-8').strip()
            if not htext:
                warnings.append(f'手册为空:{rel}')
                continue
            if slot_no not in by_slot:
                warnings.append(f'手册槽位不存在:slot={slot_no}（{rel}）')
                continue
            changed.append({'slot': slot_no, 'handbook': rel,
                            'fixed_prompt_3_chars': len(htext)})
            if dry_run:
                print(f'[DRY-RUN] 槽位{slot_no} fixed_prompt_3 将写入 {rel}（{len(htext)} 字符）')
            else:
                by_slot[slot_no]['fixed_prompt_3'] = htext
        except Exception as e:
            warnings.append(f'手册写入失败 {rel}: {e}')

    return changed, warnings

def main():
    parser = argparse.ArgumentParser(description='同步提示词到 models_config')
    parser.add_argument('--dry-run', action='store_true', help='只打印计划，不实际写入')
    args = parser.parse_args()

    persona_files = scan_persona_files()
    if not persona_files:
        print('未找到编号文件，跳过')
        return

    rules_text = ''
    if RULES_FILE.exists():
        rules_text = RULES_FILE.read_text(encoding='utf-8')
    else:
        print(f'警告:未找到 {RULES_FILE.name}，fixed_prompt_1 将保持原值')

    for cfg_path in CONFIG_FILES:
        if not cfg_path.exists():
            print(f'跳过不存在的配置文件:{cfg_path.name}')
            continue

        data = load_json(cfg_path)
        if args.dry_run:
            changed, warnings = apply_changes(data, persona_files, rules_text, dry_run=True)
            for c in changed:
                print(f"[DRY-RUN] {cfg_path.name} 槽位 {c['slot']}: "
                      f"persona_name -> {c.get('persona_name','?')}（persona_prompt 全文 {c.get('persona_prompt_chars',0)} 字符）")
            for w in warnings:
                print(f'[DRY-RUN 警告] {w}')
        else:
            bak_path = make_backup(cfg_path)
            print(f'已备份:{bak_path.name}')
            changed, warnings = apply_changes(data, persona_files, rules_text, dry_run=False)
            try:
                write_json(cfg_path, data)
                load_json(cfg_path)  # 写后校验:能成功解析即 JSON 合法
            except Exception as e:
                print(f'写入校验失败，正在回滚:{e}')
                restore_backup(cfg_path, bak_path)
                print(f'已回滚:{cfg_path.name}')
                sys.exit(1)
            for c in changed:
                print(f"[写入] {cfg_path.name} 槽位 {c['slot']}: "
                      f"persona_name -> {c.get('persona_name','?')}（persona_prompt {c.get('persona_prompt_chars',0)} 字符）")
            for w in warnings:
                print(f'[警告] {w}')
            print(f'完成:{cfg_path.name}')


if __name__ == '__main__':
    main()