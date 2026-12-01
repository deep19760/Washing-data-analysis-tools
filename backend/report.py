# 批量能效分析 → 填「新国标能效计算公式.xlsx」
# 流程：解压 zip → 按文件夹名分类（机号/负载/周期）→ 逐个分析 数据.xls → 填入模板副本
# 填表铁律：公式格不碰、已有内容不覆盖、数据缺失不填
import io
import os
import re
import shutil
import tempfile
import zipfile
from datetime import datetime

import openpyxl

from parser import parse_file
from efficiency import detect_nodes, calc_params

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_PATH = os.path.normpath(os.path.join(HERE, '..', 'templates', '新国标能效计算公式.xlsx'))

SHEET_NAME = 'Sheet1'
BLOCK_START = {1: 16, 2: 37, 3: 58}                       # 各机位数据块的首行
COL = {('全载', 1): 'E', ('全载', 2): 'F', ('全载', 3): 'G',
       ('半载', 1): 'H', ('半载', 2): 'I', ('半载', 3): 'J'}

# 行偏移 → (数值键, 项目名, 保留小数位)
FIELDS = [
    (0, 'totalWh', '总用电量(wh)', 1),
    (1, 'totalWater', '总用水量(L)', 2),
    (2, 'eMain', '洗涤用电(kwh)', 4),
    (3, 'mainWater', '洗涤用水(L)', 2),
    (4, 'mainDurMin', '洗涤时间(min)', 1),
    (5, 'heatMin', '加热时间(min)', 1),
    (6, 'rinseW1', '漂洗用水1(L)', 2),
    (7, 'rinseW2', '漂洗用水2(L)', 2),
    (8, 'rinseW3', '漂洗用水3(L)', 2),
    (10, 'totalMin', '运行时间(min)', 1),
]

DATA_NAMES = ('数据.xls', '数据.xlsx', '数据.tsv', '数据.csv', '数据.txt')
LOAD_KEYS = ('四分之一载', '四分之一', '全载', '半载')


# ---------- zip 解压 ----------

def _decode_name(info):
    """Windows 打的 zip 中文名用 GBK 且不带 UTF-8 标志，需回转，否则乱码。"""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode('cp437').decode('gbk')
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


def extract_zip(data, dest):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = _decode_name(info).replace('\\', '/')
            parts = [p for p in name.split('/') if p not in ('', '.', '..')]
            if not parts:
                continue
            target = os.path.join(dest, *parts)
            # 防目录穿越
            if not os.path.abspath(target).startswith(os.path.abspath(dest) + os.sep):
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(info) as src, open(target, 'wb') as out:
                shutil.copyfileobj(src, out)


def find_data_files(root):
    found = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            if fn.lower() in DATA_NAMES:
                found.append(os.path.join(dirpath, fn))
                break
    return sorted(found)


# ---------- 文件夹名解析 ----------

def parse_folder_name(name):
    """返回 (机号, 负载, 周期)，识别不出的项为 None。"""
    m = re.search(r'(\d+)\s*#', name)
    machine = int(m.group(1)) if m else None

    load_kw = None
    for kw in LOAD_KEYS:
        if kw in name:
            load_kw = kw
            break
    load = '四分之一' if (load_kw and load_kw.startswith('四分之一')) else load_kw

    cycle = None
    if load_kw:
        tail = name[name.index(load_kw) + len(load_kw):]
        m2 = re.match(r'\s*(\d+)', tail)
        if m2:
            cycle = int(m2.group(1))
    return machine, load, cycle


# ---------- 单个文件分析 ----------

def analyze_one(path):
    with open(path, 'rb') as f:
        d = parse_file(f.read(), os.path.basename(path))
    nd = detect_nodes(d)
    if nd['opEnd'] < 0:
        return None, '未能识别运行结束节点（可能不是能效数据）'
    g = calc_params(d, nd)

    def nth(arr, i):
        return arr[i] if len(arr) > i else None

    vals = {
        'totalWh': (g['elecEnd'] - d['el'][0]) * 1000,
        'totalWater': g['totalWater'],
        'eMain': g['eMain'],
        'mainWater': g['mainWater'],
        'mainDurMin': g['mainDur'] / 60,
        'heatMin': g['heatMin'],
        'rinseW1': nth(g['rinseW'], 0),
        'rinseW2': nth(g['rinseW'], 1),
        'rinseW3': nth(g['rinseW'], 2),
        'totalMin': g['totalSec'] / 60,
    }
    extra = {
        'samples': d['n'],
        '洗表': d['wname'],
        '运行时间': round(g['totalSec'] / 60, 1),
        '总用水量': round(g['totalWater'], 2),
        '总电量': round(g['elecEnd'] - d['el'][0], 4),
    }
    return vals, extra


# ---------- 预览 ----------

def build_preview(zip_bytes):
    tmp = tempfile.mkdtemp(prefix='wash-batch-')
    try:
        extract_zip(zip_bytes, tmp)
        files = find_data_files(tmp)
        if not files:
            raise ValueError('压缩包里没有找到「数据.xls」')

        items = []
        used = {}
        for fp in files:
            folder = os.path.basename(os.path.dirname(fp))
            machine, load, cycle = parse_folder_name(folder)
            item = {'folder': folder, 'machine': machine, 'load': load, 'cycle': cycle,
                    'status': 'skip', 'reason': '', 'cells': [], 'extra': None}

            if machine is None:
                item['reason'] = '文件夹名未识别到机号（形如 1#）'
            elif machine not in BLOCK_START:
                item['reason'] = '机号 %d 超出模板范围（仅 1#/2#/3#）' % machine
            elif load is None:
                item['reason'] = '未识别到负载类型（全载/半载）'
            elif load == '四分之一':
                item['reason'] = '模板无四分之一载区域，跳过'
            elif cycle is None:
                item['reason'] = '未识别到周期序号'
            elif (load, cycle) not in COL:
                item['reason'] = '%s第 %d 周期超出模板范围（每类仅 3 个周期）' % (load, cycle)
            else:
                vals, extra = analyze_one(fp)
                if vals is None:
                    item['reason'] = extra
                else:
                    item['extra'] = extra
                    r0 = BLOCK_START[machine]
                    col = COL[(load, cycle)]
                    conflict = None
                    cells = []
                    for off, key, label, prec in FIELDS:
                        v = vals.get(key)
                        if v is None:
                            # 无加热段时，加热时间填 "-"（其余缺失项留空）
                            if key != 'heatMin':
                                continue
                            v = '-'
                        cell = '%s%d' % (col, r0 + off)
                        if cell in used:
                            conflict = '单元格 %s 已被「%s」占用' % (cell, used[cell])
                            break
                        cells.append({'cell': cell, 'label': label,
                                      'value': v if v == '-' else round(v, prec)})
                    if conflict:
                        item['reason'] = conflict
                    elif not cells:
                        item['reason'] = '没有可填的数值'
                    else:
                        item['status'] = 'ok'
                        item['cells'] = cells
                        for c in cells:
                            used[c['cell']] = folder

            items.append(item)
        return {'items': items, 'templateReady': os.path.exists(TEMPLATE_PATH)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------- 填表 ----------

def _safe_name(name):
    """压缩包名 → 安全的报告文件名前缀。"""
    base = os.path.splitext(os.path.basename(name or ''))[0]
    base = re.sub(r'[\\/:*?"<>|]', '_', base).strip()
    return base or '能效数据'


def generate_report(zip_bytes, zip_name=''):
    if not os.path.exists(TEMPLATE_PATH):
        raise ValueError('模板不存在：%s' % TEMPLATE_PATH)
    preview = build_preview(zip_bytes)
    ok_items = [it for it in preview['items'] if it['status'] == 'ok']
    if not ok_items:
        raise ValueError('没有可填入的数据，请检查压缩包内的文件夹命名')

    wb = openpyxl.load_workbook(TEMPLATE_PATH, data_only=False)   # 保留公式
    ws = wb[SHEET_NAME]

    filled, skipped = [], []
    for it in ok_items:
        for c in it['cells']:
            cell = ws[c['cell']]
            if cell.data_type == 'f':
                skipped.append({'cell': c['cell'], 'folder': it['folder'], 'reason': '模板公式格'})
                continue
            if cell.value is not None and str(cell.value).strip():
                skipped.append({'cell': c['cell'], 'folder': it['folder'], 'reason': '模板已有内容'})
                continue
            cell.value = c['value']
            filled.append({'cell': c['cell'], 'folder': it['folder'],
                           'label': c['label'], 'value': c['value']})

    # 直接在内存生成，不落盘：下载后无需清理，服务器不留任何报告副本
    bio = io.BytesIO()
    wb.save(bio)
    name = '%s_能效报告_%s.xlsx' % (_safe_name(zip_name), datetime.now().strftime('%Y%m%d_%H%M%S'))
    return {'filename': name, 'content': bio.getvalue(),
            'filled': len(filled), 'skipped': skipped}
