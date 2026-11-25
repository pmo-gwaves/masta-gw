# MASTA纯元数据覆盖查询

命令行入口是 `find_images.py`。连接VPN后，只请求网页检索接口的元数据，不访问FITS地址或读取文件头。步骤按脚本执行顺序展开。

```bash
cd /Users/yfwang/gwaves/Multimessenger
.venv/bin/python src/masta-gw/examples/masta_api/find_images.py \
  --start 2026-10-12T23:09:00Z --end 2026-10-12T23:10:00Z \
  --ra 201.37264047657902 --dec 47.73098654398827 \
  --sensor 7864 \
  --output-dir src/masta-gw/outputs/masta_metadata_example
```

RA、Dec是ICRS十进制度。默认站点为冷湖站；省略 `--sensor` 查询所有设备。

GRB 261113A 的 [交互查询](find_masta_images_any.ipynb) 使用 GCN 46250 的光学坐标 (346.32051°, 5.17192°) 和 GCN 46244 的 ECLAIRs 触发时间。历史清单 `GRB261113_yaoan.txt` 使用的 RA=23.088° 来自把赤经小时数当成度，仅作为旧结果记录。用修正位置重新筛查，并用实际 FITS WCS 核对候选覆盖。 [GCN 46244](https://gcn.nasa.gov/circulars/46244) · [GCN 46250](https://gcn.nasa.gov/circulars/46250)

## 按步骤阅读代码

1. 建立Session，填写时间、站点和分页参数。
2. 请求第一页，读出 `total`；用明确的 `for` 取完剩余页。
3. 解析 `rarange`、`decRange`，排除目标不在矩形内的记录。
4. 对矩形内的候选，使用 `foVF` 四角在天球上的凸多边形判断覆盖。
5. 保存原始元数据和覆盖报告。

缺失、退化或无效的范围标为 `unknown`。矩形内的候选若缺失或没有有效凸四角足迹，也标为 `unknown`。矩形外可直接排除，不需要足迹。支持跨赤经0°和顺/逆时针四角；矩形包含目标不等于真实足迹包含目标。

## 在IPython逐块复现请求

```python
import requests
session = requests.Session()
session.trust_env = False
url = "http://180.8.128.150:19098/admin-api/biz/search"
```

```python
form = {
    "site": "冷湖站", "sensor": "7864",
    "epoch[0]": "2026-10-12 23:09:00",
    "epoch[1]": "2026-10-12 23:10:00",
    "pageNo": 1, "pageSize": 100,
}
response = session.post(url, data=form, timeout=30)
rows = response.json()["data"]["list"]
```

```python
row = rows[0]
for key in ["rarange", "decRange", "foVF", "localAddr"]:
    print(key, "=", row.get(key))
```

`localAddr`只保存在结果中，不会访问。接口不需要API Key或tenant-id；保留 `trust_env=False`，此前实测省略后会超时。

## 时间约定与结果含义

`--start/--end` 表示希望查询的UTC区间。默认将这个区间直接提交给API；6月历史数据需要 `--query-offset-hours -8`，只调整提交给API的时间。

**当前没有读取FITS核对时间。** 报告表示API所返回候选的档案足迹覆盖，不代表独立验证了实际曝光UTC或天文标定。报告明确记录 `coverage_basis="archive_metadata"`、`fits_time_verified=false`。

- `metadata.json`：全部API原始记录。
- `availability.json`：查询区间、目标坐标、逐图像覆盖结果及保存的URL。
- `covered_candidates`：由档案足迹判断覆盖的候选数。
- `available=true`：至少一条档案足迹覆盖；`false`：候选均已排除；`null`：没有覆盖匹配且仍有未知候选。

旧的 `--download`、`--analyze`、`--max-downloads`、`--max-header-requests` 及对应函数已移除。历史下载、WCS验证和实际运行命令保留在 [进度记录](../../docs/progress/2026-11-12_masta_web_query_download_analysis.md)，它们不是当前脚本的行为；已有科学数据和产物保留。

## 验证

```bash
.venv/bin/python -m unittest discover \
  -s src/masta-gw/tests -p 'test_masta_api*.py'
```

6项测试覆盖真实足迹、矩形与足迹的差别、缺失/退化元数据、错误四角、跨RA零点和完整分页；测试禁止任何GET请求。
