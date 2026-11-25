# MASTA 数据获取与覆盖检查：2026-11-12


入口收敛说明：本记录中的旧脚本名称及命令为当时执行事实；当前仅保留 `examples/masta_api/find_images.py`，其余三个示例入口已删除，所需函数已合并。
**后续核验已纠正当前入口：** Safari网页使用另一条免Key的表单接口 `/admin-api/biz/search`。现已完成真实按时间/坐标检索、覆盖确认、下载及基础图像检查，见 [网页接口验证](2026-11-12_masta_web_query_download_analysis.md)。以下保留早期console接口诊断的实际命令与当时结论，不能继续据此声称所有检索都需要Key。

## 结论与边界

连接VPN后可以从旧API清单URL下载真实文件；不能因检索接口要求Key就断言所有数据都无法取得。本次下载一张131875200字节的RAW并与旧清单核对SHA256，FITS校验通过：8120×8120、uint16，`DATE-OBS=2026-06-29T15:06:56.50729 UTC`，`EXPTIME=5.00024`、`TELESCOP=MASTA-Lenghu-06`、`FILTER=white`。

检索接口仍返回HTTP 200、业务码1002003012、`accessToken（API Key）无效或不存在`。域名与此前记录的备用IP一致。读取用户指定的VPN接入截图确认网络入口，但没有拿VPN/SSH密码尝试API登录，也未复制凭据到代码、测试或记录。工作区v1.2接口PDF确认成功响应使用 `data.taskNo` 和 `data.urls`，没有说明认证字段及时间字符串时区，因此不猜默认认证位置。

用户要求的是图像实际覆盖指定坐标。`find_images.py` 按时间取得候选URL，先读取远程主FITS头，再用WCS将ICRS坐标投影到像素边界，最后按需下载。不能用标称RA/DEC或中心距离代替覆盖。此次RAW没有WCS，针对其标称坐标也正确报告 `unknown`。

- `available=true`：至少一张确认匹配，未必枚举了全部数据。
- `available=false`：本次API翻页至空页，所有返回文件均可排除；依赖服务正确执行时间与分页条件。
- `available=null`：缺WCS/UTC、头部读取失败、API错误或分页未查完，不能判定无数据。
- 时间使用UTC曝光开始时间落在 `[start,end)`，不包括仅曝光尾部重叠的图像。API时区未确认时查询前后各扩14小时，再按FITS UTC精筛；可指定合作方确认的 `--api-timezone`。API `epoch` 与FITS时间的对应关系仍待确认。
- 只检查未压缩FITS二维主图像的celestial WCS。WCS只在扩展HDU、压缩文件或缺元数据时均报告未知；不自动plate solve。几何覆盖不等于WCS精度、有效像素或探测深度已验证。坐标约定依据 [Astropy WCS文档](https://docs.astropy.org/en/stable/wcs/)。

## 实际命令与证据

本机工作目录 `/Users/yfwang/gwaves/Multimessenger`，使用外层 `.venv`。网络调用经执行环境授权在sandbox外执行；没有SSH或作业调度。

实际下载命令：

```bash
.venv/bin/python src/masta-gw/examples/masta_api/download_known_file.py --output-dir src/masta-gw/outputs/masta_known_image_2026-06-29_verified_2026-11-12
```

URL实际读自旧清单 `artifacts/masta_mock_gw_api_full_window/inventories/4e54268a3bcf05af2c77cec17b4c74dfacb7ce9713b6f20ced209a4e00f1bd39.json` 第一条。该旧清单随后被另一项工作区清理删除；这里保留实际来源路径及已核对的单文件信息，不声称旧清单当前仍存在。

```text
http://180.8.128.150:9098/data/fits/2026-06-29/2026062915000002711_20260629_150659007_D07856_000856334_RAW.FITS
SHA256 5e0b85471c27c9e2e1e4eb7a27fa7ee56aacb6fa9dc6b032e18bcaa740695236
```

新下载文件及 `download.json` 在上述已忽略的 `outputs/` 目录，清理后仍存在。用临时内联Python从文件重新计算SHA256并与当时仍存在的历史清单比较，调用 `fits.open(..., memmap=False)` 和 `hdus.verify('exception')`，读入像素确认shape/dtype。初次 `memmap=True` 因RAW含BZERO不能读取缩放像素，改用 `memmap=False` 后通过，文件字节未修改。

此前以 `Range: bytes=0-2879` 检查上述URL及旧清单的冷湖文件地址，两者都返回206、2880字节与 `SIMPLE` FITS头；只对第一张执行完整下载。

单日入口实测命令：

```bash
.venv/bin/python src/masta-gw/examples/masta_api/query_one_day.py --date 2026-10-12 --output-dir src/masta-gw/outputs/masta_api_2026-10-12_live_check_2026-11-12
```

退出1，给出业务码1002003012与Key提示，未创建伪成功结果。

时间和覆盖入口实测命令：

```bash
.venv/bin/python src/masta-gw/examples/masta_api/find_images.py --start 2026-06-29T15:00:00Z --end 2026-06-29T16:00:00Z --ra 159.04916 --dec 58.59694 --output-dir src/masta-gw/outputs/masta_coverage_live_check_2026-11-12
```

退出1，`availability.json` 保留 `available=null` 和认证错误，未误报无数据，也未下载候选文件。另外通过临时内联Python实际调用 `read_remote_header` 读取已知URL，再调用 `check_coverage` 检查相同时间/坐标，得到 `unknown`，原因为缺celestial WCS；该诊断只读取文件头。

离线验证命令：

```bash
.venv/bin/python -m unittest discover -s src/masta-gw/tests -p 'test_masta_api*.py' -v
git -C src/masta-gw diff --check
```

24项测试通过，检查请求构造、业务错误、FITS字节完整性、确认结果写出后才下载、只读头部、Range被忽略、跨RA=0°、旋转WCS、像素边界、UTC终点排除、其他望远镜排除、缺WCS、空页、重复页及页数上限。该结果是软件逻辑验证，不是新API检索实测成功。

下一步需合作方提供有效API accessToken及认证/时间约定，并提供带可靠WCS的候选文件或等效足迹元数据，才能验证完整的真实按条件取数。

## 补充：重新追查原始查询方式

用户指出旧代码曾仅连接VPN即可按时间和天空方位检索。重新读取旧聊天 `部署 gw_research_loop skill`（thread `01a1346b-01be-7163-b12f-9ad76390bc73`）的原始代码、命令与输出后确认，用户记忆正确，不能把此前成功取数概括成“仅能下载已知URL”。

找回的 `scripts/discover_masta_event.py`（turn `01a148a7-5355-7da1-96c2-ac030723d482`，原fileChange `exec-89145564-a335-4a64-a180-c7523e0ac1f6`）直接使用：

```python
payload = dict(site=settings['site'], epoch=epoch, pageNo=page, pageSize=settings['page_size'])
response = client.post(settings['endpoint'], json=payload, timeout=(5,30), allow_redirects=False)
response.raise_for_status()
body = response.json()
urls = body.get('data', {}).get('metaData')
```

`endpoint` 是同一个 `http://180.8.128.150:19098/app-api/biz/search/console/cache`，`site` 为字符串 `冷湖站`。旧客户端新建 `requests.Session()`、`trust_env=False`，没有给检索请求设置API Key，也没有先登录API。另一入口 `download_masta_reference.py` 使用同一个域名端点，并加 `pointCenterRa`、`pointCenterDec` 进行中心范围查询。在找回的这两套查询实现中没有发现另一条免Key检索入口；未把文件下载服务端口当作新的检索API尝试。

同一旧turn的命令输出 `exec-84e5b56b-066d-46d8-831a-358a9f0c19f1` 实际记录：

| 原始 `epoch` | 当时业务码 | 第一页URL条数 |
|---|---:|---:|
| `2026-10-12 23:09:00` 至 `23:10:00` | 0 | 49 |
| `2026-06-29 07:08:00` 至 `07:08:30` | 0 | 100 |

这些是旧执行输出，不是本轮新查询成功。原始参考图代码还使用 `pointCenterRa=["145","161"]`、`pointCenterDec=["57","64"]`；这是图像中心条件，不能据此确认某个目标实际落在图像内。旧记录存在API时间与FITS UTC相差8小时的情况，不能把原始 `epoch` 直接标成UTC。

### 本轮原样重放

当前本机VPN下，对域名及备用IP各重放以下3种请求，`site="冷湖站"`、`pageNo=1`、`pageSize=100`，均不发送认证字段：

1. 上表第一条原始控制时间窗。
2. 上表第二条原始6月时间窗。
3. `2026-06-28 07:04:00` 至 `07:05:30`，附上原来的RA/Dec中心范围。

6次请求均返回HTTP 200、业务码1002003012、`accessToken（API Key）无效或不存在`。完整请求与响应保存在 `outputs/masta_original_query_replay_2026-11-12/old_query_replay.json`。由本机 `.venv/bin/python -` 临时内联程序执行，`requests.Session.trust_env=False`，`timeout=(5,30)`、`allow_redirects=False`；网络调用经执行环境授权在sandbox外执行，没有读取密码或预置token。

因此能确认的是：**同一类请求以前成功、目前被认证拒绝。** 服务端认证配置、VPN账号对应授权、应用部署或其他服务状态究竟哪项发生变化，尚未获得服务端资料确认；不能仅凭返回消息判定用户必须另外购买或申请一种全新权限。需要管理员确认当前API accessToken/授权要求，或恢复原来的访问方式。用户给出的错误发生在候选URL返回之前，与缺少WCS无关，也不是命令行换行或坐标格式造成。

### 客户端修正与正式入口实测

- 两个查询入口补上默认字符串 `site="冷湖站"`。
- 共用响应解析优先使用原始实际字段 `data.metaData`；不存在时兼容PDF示例的 `data.urls`。空 `metaData` 不会被另一列表替换，原始响应文件不改写。
- `query_one_day.py` 新增 `--epoch START END` 与 `--ra-range/--dec-range`，可复现原始条件；不默认添加认证。API时钟输入不静默去掉时区标记。
- `find_images.py` 仍按WCS判断实际覆盖，不把中心范围命中当作覆盖。

以下是修正后**实际执行**的命令，工作目录仍为本工作区根目录，网络调用通过相同的sandbox外执行环境：

```bash
.venv/bin/python src/masta-gw/examples/masta_api/query_one_day.py --epoch '2026-06-28 07:04:00' '2026-06-28 07:05:30' --site 冷湖站 --ra-range 145 161 --dec-range 57 64 --page-size 100 --output-dir src/masta-gw/outputs/masta_original_spatial_cli_2026-11-12
.venv/bin/python src/masta-gw/examples/masta_api/find_images.py --start 2026-06-29T15:00:00Z --end 2026-06-29T16:00:00Z --ra 159.04916 --dec 58.59694 --download --output-dir src/masta-gw/outputs/masta_coverage_original_protocol_recheck_2026-11-12
```

两者均退出1并显示1002003012；没有新增整张图像下载。覆盖入口记录 `available=null`，不能将认证失败解释成没有数据。

本轮同一离线测试命令28项通过，新增检查原始时间/中心范围payload、站点、真实 `metaData` 响应下载、保留原始响应、空列表优先级及API时区输入。`git diff --check` 通过。该软件兼容修正没有被描述成当前VPN免Key检索已恢复。
