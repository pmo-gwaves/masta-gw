# MASTA 单帧质检、差分配准与 GRB 档案输入

2026-11-24，北京时间15:48开始。目标是把孙天瑞论文第四章的单帧评估和差分前配准检查落实到 MASTA 的已有处理链。四个科学方向的共同数据要求和各自的科学验收见 [MASTA 科学计划](../MASTA_SCIENCE_PLAN.md)。

论文《基于 AST3-3 的暂现源观测与数据分析》第四章为印刷页62–87（PDF 第80–105页），全章逐页提取、渲染和核对。文件 SHA256 `c7229c9b39b3bab7d2b591616351606028cdb6670091e48a174327c540e7deb2`。保留的设计有 §4.2 多维单帧质量记录、§4.3.2 重采样后的局部星位偏移、§4.4 多通道真假源分类。AST3-3 的 overscan、滤光片零点、角秒/像素尺度、质量阈值和运行时只对应论文实验。

## 实现与测试

- `inspect_masta.py` 读取本地 FITS 曝光时间，检查 WCS 的25点往返误差，并核对可选 ICRS 目标点。缺WCS记为 `unknown`。极远、逆SIP不收敛的点使用正向采样足迹的保守外界判断。近边界反算失败保持 `unknown`。几何自洽与独立星表的绝对核验分开。
- 按最多九个512×512原生像素窗口记录天空背景、噪声、SEP提取数和通过形状筛选的源数，以及星像轴比。采样只覆盖部分图像，不能拿源数估算全场完备度。无 `SATURATE` 时饱和阈值及饱和计数为空。
- 分析批次保留每帧失败原因，缺WCS的参考帧跳过并记录。参考重采样分256行处理并转换天球坐标系。重投影仍用双线性插值和全局面积近似。图像现有PSF模型只适合近竖直的简单星迹。
- 整体平移采用至少三颗孤立星的各轴位移中位数，并记录每颗星相对该平移的径向残差中位数及P90。较少匹配时记录单星回退。实际残差阈值需从MASTA真实图像对标定。
- 原有 API 测试按模块导入 `main`，与用户保留的顺序脚本不兼容。改用 `runpy` 运行真实命令行入口且拦截所有网络请求，继续验证分页、球面覆盖和无GET。

工作目录 `/Users/yfwang/gwaves/Multimessenger/src/masta-gw`。实际运行：

```bash
MPLCONFIGDIR=/tmp/masta-matplotlib ../../.venv/bin/python -m unittest discover -s tests -p 'test_masta*.py' > outputs/masta_frame_quality_20261124/tests.log 2>&1
MPLCONFIGDIR=/tmp/masta-matplotlib ../../.venv/bin/python examples/masta_minimal/run_demo.py --delay-seconds 1 --output-dir outputs/masta_frame_quality_20261124/simulated_gw
```

28项测试全部通过。测试混合批次首张缺WCS，后两张仍完成差分。独立保存的模拟回放注入真值3000 ADU/s，两张分别回收2997.66和2994.44 ADU/s。两帧均有6颗配准星，P90残差0.00185和0.00166像素。绝对SNR及回收率不代表真实数据性能。

另做单星异常的512×512控制试验，种子20261124，整体平移 (dy,dx)=(-0.8,+1.2)像素，最亮星额外偏移(-2.25,+2.25)像素。原始运行使用 `PYTHONDONTWRITEBYTECODE=1 MPLCONFIGDIR=/tmp/masta-matplotlib ../../.venv/bin/python -` 和内联脚本，以 `git show HEAD:scripts/subtract_masta.py` 载入旧实现（当时HEAD=7ec8844）。同输入整体平移误差由3.18209降为0.00028像素。分数像素重采样后流量比例1.2294，注入真值为1.2，此结果提示仍需实测测光偏差。可用输出目录的 `alignment_outlier_replay.sh` 重放固定版本的对照。

实际重放 `bash outputs/masta_frame_quality_20261124/alignment_outlier_replay.sh > outputs/masta_frame_quality_20261124/alignment_outlier_replay.log 2>&1`，复现了上述两个平移误差。

## 真实单帧质检

| 已缓存曝光 | 目标覆盖结果 | 九块采样背景中位数 | SEP源 / 形态筛选通过 |
| --- | --- | --- | --- |
| EP261015b 时间候选原图，仅名义指向 | `unknown` | 532 ADU | 211 / 70 |
| EP 同一曝光的独立核验WCS副本 | `outside`，名义中心差13.65° | 532 ADU | 211 / 70 |
| 2026-10-12 冷湖14号相机 | `inside`，目标约在(4060,4060) | 48,676 ADU | 4 / 2 |
| 2026-06-29 冷湖6号相机 | 原图 `unknown`，两套新盲解均落在场内 | 3,222 ADU | 2 / 2 |

14号相机的高背景与少量星意味着几何覆盖不足以选定参考图。6号相机采样SEP只得到2源，但全帧降采样提源更多，说明小窗口和提源参数也影响该计数。EP原图与WCS副本的采样统计相同，背景与形态不是坐标失配造成的。

实际命令：

```bash
../../.venv/bin/python scripts/inspect_masta.py --target 0.581 30.973 --output-dir outputs/masta_frame_quality_20261124/ep261015b outputs/ep261015b_raw_inspection_20261113/20261015_140059078_D07851_000851301_RAW.FITS outputs/ep261015b_astrometry_20261114/20261015_140059078_D07851_000851301_WCS.FITS
../../.venv/bin/python scripts/inspect_masta.py --target 201.37264047657902 47.73098654398827 --output-dir outputs/masta_frame_quality_20261124/lenghu14 ../../20261012_230921423_D07864_000864575_RAW.FITS
../../.venv/bin/python scripts/inspect_masta.py --target 159.04916 58.59694 --output-dir outputs/masta_frame_quality_20261124/lenghu06 outputs/masta_known_image_2026-06-29_verified_2026-11-12/2026062915000002711_20260629_150659007_D07856_000856334_RAW.FITS
```

冷湖6号相机两次盲解的中心相差3.15″，在9×9像素网格中的WCS最大差约7.75″。实际中心 (158.57486°,58.73060°) 距名义中心0.281°。两解使用Tycho-2的不同尺度索引与不同降采样，尚未用独立Gaia目录精化。两次输出都是WCS侧文件，无额外完整FITS副本。实际解算命令：

```bash
/opt/homebrew/bin/solve-field --config outputs/ep261015b_coordinate_recheck_20261114/astrometry_4109.cfg --dir outputs/masta_frame_quality_20261124/lenghu06/blind --out lenghu06 --fits-image --downsample 2 --no-plots --overwrite --scale-units degwidth --scale-low 3 --scale-high 5 --depth 20,50,100,200 --pixel-error 8 --tweak-order 2 --cpulimit 90 --new-fits none outputs/masta_known_image_2026-06-29_verified_2026-11-12/2026062915000002711_20260629_150659007_D07856_000856334_RAW.FITS > outputs/masta_frame_quality_20261124/lenghu06/blind.log 2>&1
/opt/homebrew/bin/solve-field --config outputs/ep261015b_astrometry_20261114/astrometry_4110.cfg --dir outputs/masta_frame_quality_20261124/lenghu06/blind_4110 --out lenghu06 --fits-image --downsample 4 --no-plots --overwrite --scale-units degwidth --scale-low 3 --scale-high 5 --depth 20,50,100,200 --pixel-error 8 --tweak-order 2 --cpulimit 90 --new-fits none outputs/masta_known_image_2026-06-29_verified_2026-11-12/2026062915000002711_20260629_150659007_D07856_000856334_RAW.FITS > outputs/masta_frame_quality_20261124/lenghu06/blind_4110.log 2>&1
```

## GRB 261113A 档案查询

旧Notebook把 `23h05m17s` 算出来的十进制小时23.0880556直接当作度。修正Notebook中的单一坐标源，使用GWAC-F60光学位置 (346.32051°,5.17192°) 和ECLAIRs触发14:31:02 UTC。旧14:31:01 UTC是GRM触发。重播相关计算单元验证修正后的数值和时间窗，清除旧Notebook的缓存输出。保留 `GRB261113_yaoan.txt` 作为历史错误输入结果，其中41条名义中心距真实目标33.39°–40.11°，不能当作覆盖证据。 [ECLAIRs定位](https://gcn.nasa.gov/circulars/46244) · [光学定位](https://gcn.nasa.gov/circulars/46250)

2026-11-13 14:21:02–15:11:02 UTC 在大姚站、冷湖站的元数据第一页只读试探，使用 `POST /admin-api/biz/search`、`trust_env=False`、`pageSize=100`、连接超时4秒。两站的接口均连接超时，见 `outputs/masta_grb261113a_corrected_metadata_20261124/first_page_probe.json`。等待VPN连通后再查真实候选清单。当前配对的科学图、触发前参考图和实测标定仍缺失。
