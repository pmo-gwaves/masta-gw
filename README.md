# GW–MASTA：引力波触发与光学后随分析

这是当前极简pipeline的代码仓库。我们接收GW告警、交付完整天空定位图，等待MASTA拍好图像后，再进行参考图匹配、差分与候选检测。
指向、可见性、等待天黑、曝光与图像传输由望远镜端负责。当前以本地JSON模拟跨望远镜交接，尚未连接真实观测调度。

## 文件结构（中文注释）

```text
masta-gw/
├── README.md                         # 本说明：结构、职责、运行方法与当前边界
├── requirements.txt                  # Python依赖，包含图像计算与GCN Kafka客户端
├── .gitignore                        # 排除凭据、虚拟环境、缓存和新运行产物
├── scripts/                          # 六个核心文件，图像步骤直接调用函数并传递数组
│   ├── watch_masta_gw.py              # Kafka/本地回放接收GW，保存天图，生成观测请求
│   ├── analyze_masta.py               # 等拍摄完成信号，组织图像分析，写候选表和对比图
│   ├── masta_images.py                # 查找FITS、选前夜参考、扣背景、曝光归一化及WCS配准
│   ├── subtract_masta.py              # 拟合流量比例和PSF、匹配后差分、检测正负残差峰
│   ├── masta_psf.py                   # 近竖直Drift星迹PSF模型及恒星拟合
│   └── masta_skymap.py                # 读取标准HEALPix天图与多分辨率概率分布
├── examples/
│   ├── masta_minimal/
│   │   ├── run_demo.py                # 一条命令：模拟GW、等待拍摄、生成FITS、完成差分
│   │   └── simulate_telescope.py      # 模拟望远镜：生成科学/前夜参考图，最后发布ready.json
│   └── masta_api/                     # 独立接口参考，不被核心pipeline调用
│       ├── README.md                 # VPN、API Key与尚待确认的认证状态
│       └── query_one_day.py           # 历史单日查询示例，缺认证，需按合作方协议修改
├── data/
│   └── igwn_notice_examples/
│       ├── MS181101ab-preliminary.json # 官方模拟告警，用于离线回放，非真实天体事件
│       └── provenance.json           # 该示例的来源信息
├── docs/
│   ├── MASTA_PIPELINE.md              # request/ready协议、参考图选择、FITS输入要求
│   └── MASTA_GW_REALTIME.md            # Kafka环境变量、回放、告警更新与去重规则
└── tests/                            # 迁入的已有测试，全部离线，不操作望远镜
    ├── test_masta_handoff.py          # 请求编号、重复告警、撤回及Kafka/回放共同入口
    ├── test_masta_workflow.py         # 完成信号等待和模拟注入源端到端回收
    ├── test_masta_images.py           # 观测夜、曝光时间、参考图覆盖与配准
    ├── test_masta_psf_fit.py          # 恒星PSF拟合、质心和优化器结果
    └── test_masta_skymap.py           # 天图格式、球面几何及概率守恒
```

`.git/` 是新下载仓库自己的版本管理目录，保持原样。运行后产生的 `__pycache__/` 是Python缓存，不属于分析代码。
报告、O4统计、旧科学结果、真实RAW和本机凭据保留在外层研究工作区，不是运行模拟的依赖，也不进入本仓库。

## 整个流程

```text
GCN Kafka / 本地告警回放
    │ watch_masta_gw.py
    ▼
request.json + skymap.fits             # 我们交付事件时间和完整概率天图
    │ 第一次交接，实际协议待MASTA确认
    ▼
MASTA调度、等待合适条件、指向与拍摄      # 望远镜负责，当前由模拟器替代
    │ 第二次交接：FITS写完后发布ready.json
    ▼
analyze_masta.py 等到匹配的完成信号
    ▼
科学FITS + 触发前、前一观测夜参考FITS
    ▼
扣背景 / 曝光归一化 / WCS配准 / 合成参考
    ▼
PSF与流量比例拟合 / 匹配后差分
    ▼
正负残差候选CSV + 差分FITS + 对比图 + summary.json
```

`watch_masta_gw.py` 交付请求后继续监听，不阻塞等待拍摄。分析入口单独运行，等同一 `event_id/request_id` 的完成通知。
相同天图FITS字节、trigger UTC和模拟标记沿用请求编号；同输出目录已有该请求的完整summary时跳过重复分析。更新改变输入或撤回时停止等待旧请求。
当前一次分析一个事件/一批图像，没有观测队列或自动图像下载服务。

## 安装与一行完整模拟

以下命令均在本仓库根目录执行，Python建议3.11。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python examples/masta_minimal/run_demo.py --output-dir ./outputs/demo_01
```

模拟器默认等3秒，再产生两张科学图与两张前夜参考图，其中科学图含已知注入源。该延迟只表示等待过程，不计算天黑或实际观测时延。
每次重跑请使用新的输出目录。结果示例：

```text
outputs/demo_01/
├── gw/MS260629a/
│   ├── notice.json                   # 模拟GW告警
│   ├── request.json                  # 暂定观测请求与稳定请求编号
│   └── skymap.fits                   # 解码后的完整HEALPix概率天图
├── delivery/
│   ├── science/                      # 两张模拟科学FITS
│   ├── reference/                    # 两张触发前、前夜参考FITS
│   ├── ready.json                    # 全部FITS写完后的完成通知
│   └── truth.json                    # 模拟注入源位置和流量真值，供核验
└── analysis/
    ├── request.json                  # 本次分析使用的请求快照
    ├── skymap.fits                   # 本次分析使用的天图快照
    ├── candidates.csv                # 各曝光的正负残差候选，不是确认天体清单
    ├── summary.json                  # 参考匹配、图像处理及候选数量摘要
    └── 0000_science_0/ …             # 每张科学图的差分、SNR、mask、诊断与comparison.png
```

## 分步运行

先离线回放，无需Kafka凭据：

```bash
python scripts/watch_masta_gw.py --output-dir ./outputs/gw \
  --replay data/igwn_notice_examples/MS181101ab-preliminary.json --allow-mock
```

分析端等待望远镜完成（假设上一步的事件ID为MS181101ab）：

```bash
python scripts/analyze_masta.py \
  --request ./outputs/gw/MS181101ab/request.json \
  --ready-file ./outputs/delivery/ready.json \
  --output-dir ./outputs/analysis_01
```

在另一终端模拟望远镜回传，事件目录以实际输出为准：

```bash
python examples/masta_minimal/simulate_telescope.py \
  --request ./outputs/gw/MS181101ab/request.json \
  --ready-file ./outputs/delivery/ready.json --delay-seconds 5
```

真实Kafka：在运行环境设置 `GCN_CLIENT_ID`、`GCN_CLIENT_SECRET`，随后执行：

```bash
python scripts/watch_masta_gw.py --output-dir ./outputs/gw --allow-mock
```

`--allow-mock` 用于接收模拟告警，处理真实事件时可去掉。`--high-profile-only` 可选，会联网查GraceDB标签。
凭据只从 `os.environ` 读取，不放进源码或README。全部相对路径以当前运行目录为基准。

## 输入要求与尚待接通的部分

- 分析输入为带celestial WCS的二维ADU FITS，包含UTC时间、EXPTIME、TELESCOP和FILTER。
- 参考图需在GW触发前结束曝光，与科学图同相机同波段、WCS足迹重叠，并属于科学图的前一观测夜。缺参考时记录缺失，不自动换夜。
- RAW的bias/dark/flat、plate solve和测光零点需与MASTA明确交付责任。
- PSF目前针对近竖直Drift星迹。残差候选尚未做完整跨帧关联、天体鉴别、全局误报率和实测深度标定。
- 已验证真实Kafka保留的模拟消息接收和模拟图像闭环。VPN下MASTA数据接口可达，但尚缺API Key，未完成真实拍摄闭环。
- 下一步需要正式请求/回执协议、图像交付路径、真实科学/参考FITS和5秒及叠加图的实测灵敏度。

更详细的接口见 [流程说明](docs/MASTA_PIPELINE.md)，Kafka说明见 [实时接入](docs/MASTA_GW_REALTIME.md)。

## 验证

```bash
python -m unittest discover -s tests -p 'test_masta*.py'
```

迁移保留六个核心文件及原有直接函数调用方式，没有新增配置层或调度框架。

迁移验证（2026-10-22）：20项pipeline测试通过；从本仓库目录运行完整模拟和官方示例回放均成功，两张科学图均回收注入源。外层O4面积计算的2项测试也通过。测试产物写在临时目录，未加入仓库。
