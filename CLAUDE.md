# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

洗衣机运行周期数据分析工具：前后端分离架构。上传洗衣机遥测数据，识别洗涤周期相位节点，计算能耗水耗并绘制时序图。支持「能效」「程序检查」「新国标批量」三种测试类型，带登录鉴权。

## 常用命令

无构建系统 / 测试框架；仅填表依赖 `openpyxl`，其余为标准库：

- 启动服务：`python backend/server.py`（端口 3000，浏览器打开 http://localhost:3000）
- 覆盖账号：`AUTH_USER=xxx AUTH_PASS=yyy python backend/server.py`

## 核心架构

前后端分离，接口按 `testType` 分发：

- `POST /analyze`：单文件分析（`{ filename, content(base64), testType }`）
- `POST /batch/preview`、`POST /batch/report`：新国标批量（接收 zip 的 base64 + filename）

- **后端 `backend/`**（Python 3）
  - `server.py`：HTTP 服务（GET 静态前端 + POST /analyze + /batch/* + 登录鉴权），基于 `http.server`
  - `auth.py`：登录会话（环境变量 `AUTH_USER`/`AUTH_PASS`，默认 wash/123456；内存 token，24h 有效；Cookie `wash_sid`）
  - `parser.py`：能效数据解析（GBK/UTF-8 文本，列名自动映射）
  - `efficiency.py`：能效算法（`detect_nodes` / `calc_params`）
  - `program_check.py`：程序检查算法（主洗/漂洗/脱水判定）
  - `report.py`：批量填表（zip 解压 + 文件夹名分类 + 写模板副本），依赖 openpyxl
- **前端 `frontend/`**：`login.html` 登录页；`index.html` 上传 + 测试类型下拉框 + 结果渲染（Canvas 图表），纯 HTML/JS

## 鉴权要点

- 未登录访问任意页面 → 302 跳 `/login`；未登录调用接口 → 401（前端收到 401 自动跳登录页）。
- 会话 token 存内存，重启服务即失效；新增接口记得在 `do_POST` 里走 `_logged_in()` 校验。

## 数据格式

- **能效数据**：文本（GBK/UTF-8 TSV/CSV，含伪装 `.xls` 的制表符文本），必备字段 时间戳/功率/累计用水量/累计电量（列名自动匹配，见 `parser.py` 的 `map_columns`）。二进制 Excel 暂不支持。
- **程序检查数据**：12 列 GBK TSV，固定列位（0-based）：主洗阀电流=1、排水泵电流=3、加热器电流=5、温度1=6、温度2=7、转速=8、功率=11（见 `program_check.py`）。

## 程序检查算法关键规则（易踩坑）

- **主洗涤结束**：排水泵电流首次大幅上升（基线×1.5，30s 内 ≥3 样本）。基线取前 60 秒最大值；阈值用纯相对值（`base*1.5`），**不要**加绝对最小偏移（`+0.005` 对排水泵电流极低的机型太苛刻）。
- **漂洗次数**：主洗阀电流（列1）代表进水，阈值取「整个周期最大值的 50%」（不能用前 60 秒，进水可能 60 秒后才开始）；漂洗进水 = 主洗结束后、最终脱水前的进水段。
- **温度列选择**：剔除全零列或含异常值（<0 或 >100℃）列，取剩余可用列。
- **最终脱水**：最后一段转速 ≥300 的连续段（gap ≤60s 合并），加速起点往前回溯到转速 ≤120。

## 批量填表（report.py）关键规则

- **模板只读**：`templates/新国标能效计算公式.xlsx` 不提交 git、永不覆盖；报告在内存生成后直接下载（不落盘），文件名取压缩包名 + 时间戳。
- **无加热段**：加热时间填 `-`（不是留空）；其余缺失字段留空。
- **三个机位块**：1# 行 16–34、2# 行 37–55、3# 行 58–76；列 `E/F/G=全载1-3`、`H/I/J=半载1-3`。
- **填表铁律**：`cell.data_type == 'f'` 的公式格一律跳过；已有内容的格子不覆盖；数据缺失不写。
- **模板无四分之一载区域**，这类文件夹跳过并在预览里说明。
- **zip 中文名**：Windows 打的包文件名用 GBK 且不带 UTF-8 标志（`flag_bits & 0x800 == 0`），需 `encode('cp437').decode('gbk')` 回转，否则「全载」变乱码。

## 编码注意事项

- 数据解码：`bytes.decode('utf-8', errors='replace')`，统计 `�`（U+FFFD）个数 >5 则改用 GBK（见 `parser.py` 的 `parse_file`）。
- `js_round(x)`（`math.floor(x + 0.5)`）用于复刻 JS 的 `Math.round`——**不要**直接用 Python 的 `round()`，后者是银行家舍入（0.5 取偶），对拍时会差 0.1。
- 算法是逐行从 JS 转化来的，注意两处语义差异：JS `arr[-1]` 是 `undefined`，Python 是最后一个元素；JS 数组越界返回 `undefined`（比较为 false），Python 抛 `IndexError`。滑动窗口循环的边界要用 `min(i+k, n-1)` 显式保护。

## 文档

- `README.md`：项目说明 + 使用方法 + 数据格式 + 算法规则摘要。
