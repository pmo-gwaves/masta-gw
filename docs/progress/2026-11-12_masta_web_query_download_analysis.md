> 当前入口为纯元数据查询：main内按rarange/decRange粗筛、foVF判断档案覆盖，不访问FITS；旧下载/分析选项及read_header/check_coverage等辅助函数已移除。下文为历史执行记录，当前用法见examples/masta_api/README.md。

# MASTA 网页协议与真实查询、下载、分析验证


入口收敛说明：本记录中的旧脚本名称及命令为当时执行事实；当前仅保留 `examples/masta_api/find_images.py`，其余三个示例入口已删除，所需函数已合并。
日期：2026-11-12（Asia/Shanghai）；本机工作目录 `/Users/yfwang/gwaves/Multimessenger`，Python为外层 `.venv`。网络调用通过执行环境授权在sandbox外完成，未操作远程主机或望远镜。

## 当前结论

**只连接VPN即可用Python检索，API Key不是当前网页接口的前提。** 之前对console接口的认证错误观察正确，但将其推广到所有检索入口的结论不成立。

Safari网络面板捕获“开始检索”产生的请求：

```text
POST http://180.8.128.150:19098/admin-api/biz/search
Content-Type: application/x-www-form-urlencoded
tenant-id: 1
Origin: http://imdb.cssn.arpa
Referer: http://imdb.cssn.arpa/

pageNo=1
pageSize=10
epoch[0]=2026-10-12 23:09:00
epoch[1]=2026-10-12 23:10:00
```

实际请求没有Authorization，Cookie面板明确显示没有请求Cookie。Safari请求失败在跨域预检，提示 `Preflight response is not successful. Status code: 502`。用Python按同样表单和tenant请求，域名和IP均返回HTTP 200、`code=0`、`data.total=40`、第一页10条。后续不带Origin/Referer、只带tenant表单也成功；Python不依赖浏览器跨域机制。

响应为 `data.total/data.list`。每条记录包含 `localAddr` 下载URL、`foVF` 视场足迹、`epochTime`、`dataTime`、设备号及站点等。旧console使用JSON和 `data.metaData/urls`，默认入口已切换到网页表单，保留 `--api-mode console` 仅作兼容诊断。

证据在已忽略的 `outputs/masta_safari_request_comparison_2026-11-12/`：`web_search_replay.json` 保存两地址的完整请求与响应；前端主脚本另确认 `base_url=http://180.8.128.150:19098/admin-api`、固定tenant1、`withCredentials:false`、只有本地已有ACCESS_TOKEN时才加Bearer Authorization。没有导出或复制用户的浏览器凭据。

重新逐页读取根目录《观测网图像管理检索系统接口说明_v1.2.pdf》共6页。第4–6页只描述旧JSON控制台检索及返回下载URL，没有当前网页路由、tenant表单协议或accessToken申请办法。本次修复依据实际网页请求，不把文档中未记载的协议伪称成PDF规定。

## 数据时间与覆盖

同一网页接口查询2026-06-29 `15:00–16:00` 返回0条，查询 `07:00–08:00` 返回4036条；样例 `epochTime=2026-06-29 07:31:36 UTC`，但 `dataTime`/文件名为15:31，既有真实FITS的UTC也为15时。因此不能把API epoch直接当成所有数据的真实UTC。提供 `--query-offset-hours -8` 显式处理这批历史数据，最终按FITS `TIMESYS/DATE-OBS/DATE-END` 检查；10月实测例子偏移为0。未确认约定时仍可用保守的±14小时查询，但可能达到枚举上限而留下未知项。

覆盖优先用实际FITS WCS投影和像素边界。若FITS主图像没有WCS，可以使用档案提供的有效凸球面四边形 `foVF`，仍需确认FITS UTC与MASTA标识；不依据中心接近就声称覆盖。档案足迹缺失、无效、头部读取失败或上限未检查的文件都标未知。未做独立WCS精度、坏像素、遮挡或深度标定。

元数据先完整分页，再优先检查足迹覆盖和中心接近的候选。中心距离只决定探测顺序，不排除数据。默认上限：每页100条、100页、100次文件头请求、下载1张，分别显式可调。枚举总数变化、重复页、未达到total就出现空页都不能变成“无数据”。

## 真实完整例子

实际执行命令：

```bash
MPLCONFIGDIR=/private/tmp/masta-api-mpl .venv/bin/python src/masta-gw/examples/masta_api/find_images.py --start 2026-10-12T23:09:00Z --end 2026-10-12T23:10:00Z --ra 201.37264047657902 --dec 47.73098654398827 --query-offset-hours 0 --sensor 7864 --max-header-requests 1 --analyze --output-dir src/masta-gw/outputs/masta_query_download_analysis_20261012_camera14_live_20261112
```

退出0，元数据4条且枚举完成。显式限读1个头，确认该张满足UTC时间并以FITS WCS覆盖目标，目标像素 `(4060,4060)`；其余3张因头部上限未核验，保持未知。随后下载1张131878080字节的真实RAW，生成预览、201×201目标切图、原头和抽样像素统计：

```text
MASTA-Lenghu-14 / white
DATE-OBS 2026-10-12T23:09:18.92294 UTC
EXPTIME 5.001099 s
8120 x 8120 / uint16
SHA256 65285c77b01d52d1b22e59fc093a1408fbc6a917ad883eb8ef047c69c0b36773
```

下载文件SHA256与工作区根目录既有 `20261012_230921423_D07864_000864575_RAW.FITS` 一致；不是拿本地文件替代网络下载。预览已实际查看，红十字对应指定天空坐标，并非候选源标记。

`analyze_download.py` 对真实像素做基础检查：FITS验证、SHA256、规则抽样统计、预览和有WCS时的目标切图。无WCS时不伪造目标像素或切图。原始像素未做bias/dark/flat、背景扣除、测光标定、变源差分或对应体判定；14号相机取数成功也不代表现有06号Drift PSF模型已被验证适用14号。

## 最初06号相机目标的复查

实际执行：

```bash
.venv/bin/python src/masta-gw/examples/masta_api/find_images.py --start 2026-06-29T15:00:00Z --end 2026-06-29T16:00:00Z --ra 159.04916 --dec 58.59694 --query-offset-hours -8 --sensor 7856 --max-header-requests 5 --output-dir src/masta-gw/outputs/masta_june29_camera06_coverage_web_verified_20261112
```

完整取回240条元数据（100+100+40），限读5头。该批未取得有效覆盖确认，其余候选受头部上限限制，`available=null`，退出2。没有把“档案中有240条时间/设备记录”说成“240张都覆盖目标”，也没有将未知解释成无数据。

## 验证

```bash
MPLCONFIGDIR=/private/tmp/masta-api-mpl .venv/bin/python -m unittest discover -s src/masta-gw/tests -p 'test_masta_api*.py' -v
git -C src/masta-gw diff --check
```

37项测试通过，包括Safari表单/tenant无认证构造、web total/list/localAddr、旧console兼容、时间偏移、球面足迹旋转与RA跨0°、未知状态、分页/文件头限制、下载后的图像字节与目标坐标、无WCS时不生成伪目标切图。真实例子完成了网络查询、覆盖核验、文件下载和本地图像检查；未进行新的GW拍摄或科学对应体确认。

## 单入口收敛验证

按用户要求，将 `check_http`、`query_page`、`download_file`、`analyze_image` 原样合并进 `find_images.py`。四个函数合并前后的AST SHA256逐一完全相同；保留原CLI的查询、下载、分析选项及语义。验证替代入口可用后删除三个重复脚本，并移除其孤立字节码。未改动已有下载、图像分析产物或核心GW脚本。

当前HTTP测试直接测试合并后的函数；删除旧CLI参数和单独已知URL示例的过时测试，保留协议、错误、下载中断、凭据隔离及覆盖/分析端到端验证。合并后实际运行以下命令，30项通过，diff空白检查通过：

```bash
MPLCONFIGDIR=/private/tmp/masta-api-mpl .venv/bin/python -m unittest discover -s src/masta-gw/tests -p 'test_masta_api*.py'
git -C src/masta-gw diff --check
```

当前examples、测试和README没有对已删除脚本的引用；历史进度中的旧执行命令仅添加迁移说明，不改写历史事实。

## 用户运行全站时间窗后的报告核查

用户在本机运行 `find_images.py --start 2026-06-29T15:00:00Z --end 2026-06-29T16:00:00Z --ra 159.04916 --dec 58.59694 --query-offset-hours -8 --output-dir /Users/yfwang/gwaves/Multimessenger/src/masta-gw/outputs/masta_query_20260629_1500_1600`（使用本工作区 `.venv/bin/python`，无download/analyze选项）。本轮读取既有报告核查，没有重复运行或下载图像。

41页共4036条时间候选元数据、20个设备，所有候选均缺 `foVF`。100次文件头检查中99张未得到可用于覆盖判断的celestial WCS，1次ConnectTimeout；另外3936张因文件头上限未检查。确认覆盖0张、未知4036张。元数据枚举完整不等于所有图像覆盖核验完整，也不能将confirmed=0解释成无数据。`downloaded=[]`，输出目录无FITS图像。

当前瓶颈是覆盖元数据缺失；增大头部上限能扩大检查范围，但不会自动补齐已有RAW缺失的WCS。要严格确认覆盖，需可靠的档案足迹/天文解算；标称中心接近只能作为后续核验候选。

## 历史成功日期复查

用户要求从既有成功查询中找到明确有数据的日期，继续保持不下载完整图像。2026-10-12的14号相机记录具有已验证WCS，已重新实际执行：

```bash
/Users/yfwang/gwaves/Multimessenger/.venv/bin/python /Users/yfwang/gwaves/Multimessenger/src/masta-gw/examples/masta_api/find_images.py --start 2026-10-12T23:09:00Z --end 2026-10-12T23:10:00Z --ra 201.37264047657902 --dec 47.73098654398827 --query-offset-hours 0 --sensor 7864 --max-header-requests 4 --output-dir /Users/yfwang/gwaves/Multimessenger/src/masta-gw/outputs/masta_historical_success_20261012_recheck_20261112
```

本机通过当前VPN、执行环境授权的sandbox外网络调用，退出0：4条元数据全部读取FITS头确认UTC与WCS覆盖，confirmed=4、unknown=0，枚举完成，downloaded为空。结果位于上述输出目录availability.json。此天空位置与此前RA159.04916°、Dec58.59694°不同，不能当作原目标覆盖证明。该日期先前已下载的首张真实FITS仍保留于端到端验证目录，无需再次下载。


## 用户要求的简洁版

`find_images.py` 改为161行的直接流程，移除旧console/API Key兼容、自动时区扩展、备用档案足迹、多数输入和边界检查。不再使用 datetime/timedelta。保留真实数据需要的查询时钟偏移、WCS覆盖、文件头读取上限、可选下载及基础切图分析。网络或格式错误直接抛出异常。

5项离线测试通过（只查询不取完整像素、缺WCS未知、历史偏移、下载分析、目标不覆盖）。真实VPN复查命令：

```bash
/Users/yfwang/gwaves/Multimessenger/.venv/bin/python /Users/yfwang/gwaves/Multimessenger/src/masta-gw/examples/masta_api/find_images.py --start 2026-10-12T23:09:00Z --end 2026-10-12T23:10:00Z --ra 201.37264047657902 --dec 47.73098654398827 --sensor 7864 --output-dir /Users/yfwang/gwaves/Multimessenger/src/masta-gw/outputs/masta_simple_query_20261012_20261112
```

结果：4条元数据、WCS覆盖确认4张、unknown=0；未下载完整图像。当前输出为 metadata.json 和 availability.json。核心GW流程未改动。


## Swift目录时间窗实查

读取 `JIN_MASTA_object/swift.txt` 共1565条，1488条具有时间和RA/Dec，77条缺项跳过。逐事件查询触发前10分钟至后40分钟，分别尝试API时钟偏移0和-8小时，站点为冷湖站，无设备筛选。1488个事件均返回0条元数据，无请求错误；因此没有候选进入WCS覆盖核验，也没有下载完整图像。目录最新事件为2026-03-12，不能由该结果断言其他站点或其他时钟约定下绝对无数据。

实际执行（工作目录 `/Users/yfwang/gwaves/Multimessenger`，本机通过VPN）：

```bash
/Users/yfwang/gwaves/Multimessenger/.venv/bin/python /Users/yfwang/gwaves/Multimessenger/src/masta-gw/outputs/masta_swift_before10_after40_20261112/query_swift.py > /Users/yfwang/gwaves/Multimessenger/src/masta-gw/outputs/masta_swift_before10_after40_20261112/run.log 2>&1
```

同批次10月12日对照仍返回4张WCS确认覆盖。5次重复计时：无数据单次元数据查询中位数0.021秒；4张例子元数据查询中位数0.027秒、加4次文件头覆盖核验总中位数0.350秒（0.271–0.423秒）。不含Python启动，非全图下载时间。详见输出目录 summary.json、timing.json、positive_control_oct12/availability.json。


## UTC解释复核（用户指出北京时间可能性）

此前把FITS标注UTC直接称为“实际UTC”过于确定。对同一6月样本2026062915000002711核对：FITS TIMESYS=UTC、DATE-OBS=2026-06-29T15:06:56.50729；API dataTime=15:06:56、epochTime=07:06:56 UTC、epoch=1782716816（确为07:06:56 UTC）。这些字段证明相差8小时，但不能单凭字段确定哪一方时区正确。

以FITS台址93.88666°E、38.58833°N计算太阳高度（Astropy get_sun/AltAz，气压默认0，本地IERS禁止下载并允许过期预测值，足够用于昼夜区分）：若15:06是北京时间，即UTC07:06，太阳高度约+67.22°；若FITS15:06为UTC，太阳高度约-17.61°。因此对正常夜间巡天而言，FITS为UTC、入库时误当北京时间而减8小时这一解释更合理，但仍是推断，需管理员确认原始采集和入库转换。10月两个候选时刻太阳均在地平线下，不能靠昼夜判定。

覆盖核验当前只在采用FITS标注UTC的前提下成立；WCS几何覆盖和真实UTC时间匹配是不同结论。后续其他事件批查尚未运行，应保留时间约定的不确定性，不把疑似入库偏移说成已确认的真实时区。


## 按FITS UTC继续查Fermi、SVOM、EP

用户已明确指定按FITS文件头标注的UTC处理。读取Fermi.txt（1275条，1257条完整）、SVOM.txt（110条，80条完整）、EP.txt（187条，173条完整），合计1510条完整记录、62条缺项跳过。时间窗为触发前10分钟至后40分钟，站点冷湖，API偏移0及-8，无设备筛选，不下载完整图像。

原始批处理在元数据阶段中断以加入续跑和足迹预筛选；随后从已保存事件继续。实际续跑命令（本机VPN，工作目录 `/Users/yfwang/gwaves/Multimessenger`）：

```bash
/Users/yfwang/gwaves/Multimessenger/.venv/bin/python /Users/yfwang/gwaves/Multimessenger/src/masta-gw/outputs/masta_fermi_svom_ep_before10_after40_20261112/query_catalogues.py >> /Users/yfwang/gwaves/Multimessenger/src/masta-gw/outputs/masta_fermi_svom_ep_before10_after40_20261112/run.log 2>&1
```

元数据请求无错误。Fermi/SVOM/EP分别20/10/18条列表记录有时间候选；候选累计100664/45580/88430条（重复计数）。足迹预筛选后，每记录最多读取100个相关头，跨记录复用，累计3841个不同文件头。没有covered；20/10/18条记录均保留available=null，不能解释成没有覆盖。未知来自候选核验上限、缺WCS和少量历史URL连接超时。EP重复定位分别检查，18条未知记录对应11个事件。其余无候选结果仅限站点和两种查询偏移。

结果与限制保存在 `outputs/masta_fermi_svom_ep_before10_after40_20261112/README.md`、`summary.json`、各目录逐记录JSON中。完整原始图像未下载，主入口代码未改动。已有10月12日4张正对照的档案足迹预筛选结果均为inside，远处坐标均为outside；最终覆盖仍仅接受FITS WCS结果。


## 逐小时抽样检验UTC/北京时间

用户建议用一天的不同时刻及昼夜分布判断时区。已在冷湖设备7864对6月29日、10月12日各查24个小时，非空窗各抽1个头，总48次API请求、15个实际FITS头，无完整图像下载。10月13个样本头11:59–23:09（API同小时），若UTC对应北京时间19:59至次日07:09，太阳高度全部小于0；若解释成北京时间，8个处于白昼。尤其12:59 UTC太阳高度−21.9°，若12:59北京时间则+43.4°。6月2个样本14:59、15:31若UTC均为夜间（−16.7°、−20.4°），若北京时间则为白昼（+68.3°、+63.1°）；API epoch比头部数字小8小时。支持FITS的UTC标注及API入库转换差异，转换具体机制仍需管理员确认。

执行命令、原始头、48个查询响应、CSV和完整表保存在 `outputs/masta_clock_distribution_june_oct_20261112/`，入口为check_clocks.py，实际运行 `.venv/bin/python`，通过VPN。太阳高度使用本地Astropy/IERS（禁用自动下载、允许本地过期预测），仅作昼夜区分。未改主查询脚本。


## 内网DNS故障修复

用户在IPython执行已给出的网页请求时遇到NameResolutionError。现场复现 `socket.gethostbyname('imdb.cssn.arpa')` 报Errno 8；同一Session直接POST `http://180.8.128.150:19098/admin-api/biz/search` 返回HTTP200、code=0、total=40（未限定设备）。因此将find_images.py的SEARCH_URL改为此前Safari已验证的IP地址，README同步，5项既有测试通过。该故障发生在域名解析阶段，不是API认证失败。无完整图像下载；无上限批处理使用图像IP地址，不受影响。


## 按用户认可的显式步骤重写Session与分页

用户要求查询部分贴近可逐块运行的小例子，已移除query_images的while True，改为先POST第一页→读取total并计算page_count→for读取剩余页。main显式建立Session并在结束时close。未改变时间偏移或覆盖算法，也未改动用户调整过的其他格式。5项已有测试通过；通过VPN实查2026-10-12 UTC12:00–13:00、sensor7864，5页返回450条、450个不重复id；未取完整图像。README加入可逐块执行的对应代码。长批处理仍独立运行，不受入口改动影响。


## 简化Session请求头的实测

同一已知时间窗和设备7864测试四种组合：trust_env=False时，有无tenant-id均HTTP200/code0/total4（约0.15秒）；不设置trust_env=False时，有无tenant-id均ReadTimeout。已从find_images.py和当前README移除tenant-id请求头，保留trust_env=False；旧记录中的tenant-id是当时Safari原始请求，不代表当前必需。当前进程未设置常见代理环境变量，默认代理检测仍可能读取macOS系统配置；未修改系统网络设置。批处理不受入口改动影响。


## 查询直接展开到main，提高逐段可读性

用户进一步要求不再单独封装query_images。已删除该函数，将form、首个POST、rows/total、ceil(total/100)和剩余页for直接放在main；按会话、查询、覆盖核验、报告、可选下载分段加空行和注释。availability三态改成显式if/elif，覆盖数学和命令行行为保留。当前入口仍是find_images.py，旧输出目录中的query_swift.py/query_catalogues.py引用当时的query_images，仅作为历史运行源码，不能作为当前入口直接复用。

5项已有测试通过。通过VPN执行find_images.py：23:09–23:10、设备7864确认4张覆盖、unknown=0，输出outputs/masta_inline_query_oct12_20261112；12:00–13:00、设备7864完整取回5页450条，分页专用验证设--max-header-requests 0，因此该报告unknown=450是未核验，不是缺数据，输出outputs/masta_inline_pagination_oct12_20261112。两次均未下载完整图像。无上限未知候选批处理仅依赖check_coverage，不受query_images移除影响。


## 无上限继续核验此前48条未知定位记录（已结束）

用户授权去掉每事件100头上限。原未知地址去重110836个：复用1501个已知无WCS结果，对109335个剩余地址全部尝试读取，并保存完整压缩主头和逐事件结果到SQLite。旧站点180.8.136.4:9090现场恢复可达。主段曾按32/64/128路实测速率调整；小Range未改善速度，恢复0–184319并读到END即停。实际速率约45文件头/秒，执行同一continue_unknown.py入口按SQLite断点恢复，完整命令见输出README和run.log。第一轮770个连接/读取失败全部重试一次，32路、超时10/30秒，恢复768个，最后2个缓存URL为404。成功新读109333个头，没有完整图像下载。

最终确认覆盖0张；原48条中29条候选已排除、19条仍未知（Fermi 9、SVOM 6、EP 4，EP对应3个事件）。未知候选跨事件记录计56797条缺WCS、2条404；没有因数量上限未读取者。旧的档案foVF预筛排除保留，本轮只继续原未知者。summary.json、event_results.csv、逐记录JSON、headers.sqlite及README保存在 `outputs/masta_unknown_unlimited_headers_20261112/`。

用户随后指出raRange/decRange可利用。对原未知元数据审查：110740个范围退化且无foVF；96个有非零范围、对应跨事件102条记录，目标均在其声明的矩形外，角点未通过凸多边形一致性检查；没有由这些元数据新增确认覆盖。应优先合理使用元数据范围，缺失/退化者保持未知，不能因文件已读取完就声称没有覆盖。


## v1.2文档逐页核对与当前参数选择

用户要求先看文档和元数据，不再请求FITS。已读取六页全文并渲染核对所有页。第2页meta/save是站点元数据写入接口；第3–4页raRange/decRange为赤经/赤纬范围、FoVF为视场足迹，是入库元数据字段。第4–5页console/cache检索参数仅列pointCenterRa/Dec为中心指向，未列raRange/decRange/FoVF作为请求筛选条件；不能据此宣称加这些参数就能在服务端过滤覆盖。console/cache还会触发结果缓存，当前仅取元数据更适合保留已验证的网页admin-api表单请求。

当前选择请求字段epoch、pageNo、pageSize，site=冷湖站；sensor仅在限定设备时增加。不默认加pointCenterRa/Dec，以免把中心筛选误当覆盖。返回后使用实际网页字段rarange/decRange粗筛、foVF精筛，localAddr仅保存待后续下载。文档字段raRange/FoVF与网页rarange/foVF大小写和array/string类型不同，按实际响应解析。范围退化或足迹缺失者保留元数据未知，不访问FITS，也不调用meta/save。此轮文档复核没有发起任何FITS请求。


## 按用户要求切换为纯元数据覆盖查询

find_images.py仅保留main，按Session→查询和翻页→rarange/decRange粗筛→foVF球面足迹→保存元数据/报告直接展开，各阶段加空行。移除FITS/WCS/Cutout导入、文件头读取、下载、像素分析函数及对应CLI选项。元数据范围缺失或退化为未知；矩形内缺失、退化、错序或非凸四角足迹为未知；矩形外直接排除。边向量采用统一方向，不逐边翻转，以免错误角点形成错误的大覆盖区。

结果使用covered_candidates、coverage_basis=archive_metadata、fits_time_verified=false，明确只是API返回候选的档案几何覆盖，未独立核验实际曝光UTC。query-offset-hours保留，仅调整API查询区间。README及主仓库README已同步，旧批处理输出中的脚本是历史源码，不是当前入口。

6项离线测试通过：真实档案足迹、矩形内足迹外、缺失/退化、交叉四角、RA跨0和101条完整分页；所有测试均禁止GET请求。实际在线执行新入口（23:09–23:10、sensor7864）遇到API TCP连接超时，未获得新的在线响应，没有发起FITS请求。

随后通过mock Session.send回放 `outputs/masta_inline_query_oct12_20261112/metadata.json` 中此前保存的4条真实API记录，完整main输出available=true、covered_candidates=4、unknown_candidates=0，调用仅一个POST。结果保存在 `outputs/masta_metadata_only_oct12_replay_20261112/`。这是已有元数据回放，不能当作本次在线查询成功。

验证命令：

```bash
.venv/bin/python -m unittest discover -s src/masta-gw/tests -p 'test_masta_api*.py'
```
