# DeciderModelRouter

独立的 Amazon Bedrock 模型网关。默认使用 **Liquid d1-2B**，先通过一次GPU调用评估任务需求，再通过一次GPU调用依据公开评测、价格和运行延迟选择目标配置；后端校验能力、预算与配额，前端展示决策、执行和历史。

[打开在线工作台](https://d3eipg2g3l3an3.cloudfront.net/) · [最终线上测试](#最终线上测试2026-12-01) · [分类场景通过率](#分类场景通过率) · [决策模型性能](#决策模型性能) · [微调与优化](#当前微调与优化) · [本地开发](#本地开发) · [历史记录](docs/INDEPENDENT_GATEWAY_HISTORY.zh.md)

## 当前线上模块验收（2026-12-01）

对 **revision36** 经正式入口进行模块验收，使用独立测试账户和合成数据。登录权限、三种决策服务、普通聊天与跨模型记忆、真实缓存、媒体执行、历史与性能、分类及效果评测已验证；12行业Agent及一次追问共13轮全部完成，含25次模型调用和36次工具调用。六个页面桌面/手机版及三种JSON导出通过，126项相关软件回归全过。验收不等于所有任务回答正确，也不覆盖目录中128个目标型号的逐一调用。

发现的问题保留：一次目标调用 `ConnectionClosedError`，发送状态未知，未自动重放；Decider将简单文字任务分到语音工作流；Voxtral Mini首次转写内容错误，独立复测正确。Liquid在仅允许旧版Nova Micro时主动弃选，换回默认候选池后会话测试通过；缓存另用H2O与Nova Micro验证，实际读取2110个缓存token。文字生成图片、生成视频仍无可用端点。

本轮Liquid普通文本8次、Agent模型步骤25次的**两阶段决策调用P50/P95**分别为 **653/741ms、653/783ms**，不含目标生成或请求全程；小样本验收不能作为负载基准。[模块明细、Agent验收及决策阶段延迟](validation/independent_gateway/module-audit-2026-12-01/README.zh.md)。本轮不修改路由权重，不合并到下列184项冻结业务评测。

## 最终线上测试（2026-12-01）

通过正式CloudFront入口测试 **ECS revision34、真实AgentCore V2**。主测试184项：24类业务各3题、24项通用任务、8道代码题、6段各4轮连续对话、8项多模态与检索，以及12个行业各4轮真实Agent任务。题目与验收标准在首次调用前冻结，沿用已部署LoRA，本轮没有重新训练或修改线上路由。部署、目录、策略及权重版本保持一致。

后续revision35修复了向量摘要污染会话的问题，[专项验证](validation/independent_gateway/session-context-2026-12-01/README.zh.md)单独记录；revision36补充[TLS错误诊断与请求发送前握手中断恢复](validation/independent_gateway/tls-recovery-2026-12-01/README.zh.md)。下列广泛评测仍是revision34的冻结结果。

| 范围 | 严格通过 | 内容通过 | 执行完成 |
|---|---:|---:|---:|
| **全部计划项** | 168/184（91.30%） | 174/184（94.57%） | 179/184 |
| 24类业务 | 68/72（94.44%） | 68/72（94.44%） | 71/72 |
| 通用任务 | 24/24（100.00%） | 24/24（100.00%） | 24/24 |
| 代码功能 | 5/8（62.50%） | 8/8（100.00%） | 8/8 |
| 连续对话 | 24/24（100.00%） | 24/24（100.00%） | 24/24 |
| 多模态与检索 | 5/8（62.50%） | 6/8（75.00%） | 7/8 |
| 真实Agent多轮 | 42/48（87.50%） | 44/48（91.67%） | 45/48 |

严格通过要求任务交付完整、内容符合验收标准并遵守格式。失败与未测均保留在计划分母；开放题由助手按冻结标准非盲复核，不是专家独立标注。24类业务包括零售、制造、支付、保险、医疗运营、物流、能源、SaaS、电信、政务、教育、法务、人力、采购、旅游、农业、食品、工程、物业、内容、广告、安全、科研和公益。

### 分类场景通过率

- **通用与连续对话**：分别24/24；连续对话覆盖更正、金额单位、范围约束、过期记录、话题切换和历史保留。
- **代码**：8题的1324项隔离功能检查全部通过；3个回答违反裸源码要求，添加代码围栏，因此严格通过5/8。
- **Agent**：48轮严格通过42轮、内容通过44轮、完成45轮；整段四轮任务严格通过8/12，内容通过10/12。包含真实工具查询、假设更正、不可信备注识别和不重复查工具的交接。
- **15项未通过**：6项格式问题、3项开放业务验收缺项、3次连接中断、1次GPU接口503、1次有候选但GPU放弃选模，以及1次前序失败导致后续历史不足。支付开放题标准超出了输入明示的多租户要求，报告单独说明这一评测限制。
- **1项未测**：向量已生成，但仅有预览，无法核验完整检索质量。重排另有1项路由失败；补充直接调用同一候选成功，保留原失败，不替换主测试结果。

### 决策模型性能

仅统计 **Liquid d1-2B需求判断和模型选择**，不含完整网关路由、目标生成或公网请求全程。195条决策请求记录中194条具有完整计时，记录到388次完成的推理调用与前向计算；另1条在需求判断阶段返回503，底层前向是否执行未知，不按0ms计入分位数。实际目标重试与换模回退均为0。

| 决策阶段 | 有完整计时的样本数 | 服务内P50 / P95 | 阶段调用P50 / P95 |
|---|---:|---:|---:|
| 第一阶段：需求判断 | 194 | 104 / 254ms | 123 / 797ms |
| 第二阶段：模型选择 | 194 | 534 / 623ms | 565 / 933ms |
| **两阶段合计** | 194 | 685 / 727ms | 730 / 1488ms |

服务内采用 `service_reported_ms`，包含输入处理、前向计算、CUDA同步与清理，不含服务锁等待和HTTP；阶段调用包含决策排队、通信、校验及选模输入准备，两者都不是纯GPU内核时间。合计先逐次相加再取最近秩分位数，不能直接相加两行的P50/P95。

普通任务并发上限2，阶段调用合计P50/P95为 **742/1519ms**；Agent串行执行，其58次有完整计时的模型步骤为 **690/734ms**。按一个Agent用户轮次累计各模型步骤的决策时间，46轮可完整累计，P50/P95为 **706/1298ms**。候选池、上下文与并发不同，不能将组间差异归因于单一因素，也不能据此推导高并发容量。

[逐次决策计时与完整统计口径](validation/independent_gateway/broad-production-2026-12-01/decision-latency.json)

### 单模型对照与结论边界

另有首次调用前冻结的16题、32次单模型白名单对照，单列于主测试之外：

| 同一16题 | 严格通过 | 内容通过 | 执行完成 |
|---|---:|---:|---:|
| 当前默认路由 | 15/16 | 16/16 | 16/16 |
| 固定Sonnet 4.5白名单 | 6/16 | 11/16 | 15/16 |
| 固定Nova Lite白名单 | 0/16 | 4/16 | 14/16 |

对照仍经过同一网关，允许GPU放弃；两组各有一次放弃，Nova Lite另有一次TLS错误，其余差异包含计算、功能与格式问题。它们是两个指定的较旧型号，**不是固定当前旗舰模型的上界对照**；单次、小样本结果不能推广为型号排名。另有3题的Sonnet对照严格通过且已知参考费用更低，当前路由仍未实现成本最优。

193次有效选择都位于当时的合格候选集合，但这不等于选中了最佳模型。工作流预设标签匹配129/136；客服类工作流存在重叠，代码/JSON的语言参考标签也存在歧义，所以本轮不将这些匹配值称为分类准确率。任务通过率衡量网关与下游模型的联合结果，不能直接当作Liquid独立选模准确率。

191份成功模型执行输出中149份具备已知参考费用，合计 **$1.79328973**；其余42份、失败未知用量及GPU等基础设施费用不按免费处理，该值不是完整账单或节省比例。

[完整报告](validation/independent_gateway/broad-production-2026-12-01/README.zh.md) · [逐项结论](validation/independent_gateway/broad-production-2026-12-01/cases.zh.md) · [完整问题与回答](validation/independent_gateway/broad-production-2026-12-01/answers.zh.md) · [对照明细](validation/independent_gateway/broad-production-2026-12-01/controls.zh.md) · [参考标签审计](validation/independent_gateway/broad-production-2026-12-01/profile-reference-audit.json) · [机器可读汇总](validation/independent_gateway/broad-production-2026-12-01/summary.json)

## 当前微调与优化

### 两阶段GPU决策与匿名证据

当前策略为 `gpu-evidence-anonymous-table-v6`。第一阶段评估七项任务需求；第二阶段从全部满足运行约束的配置中选模。能力优先、均衡、成本优先作为任务选项交给GPU，默认均衡；程序负责接口、权限、配额、上下文和显式预算等硬约束，不增加质量Top-K、质量淘汰或额外质量重选。

第二阶段用 `m000` 等匿名编号和共享证据表提供候选，服务器映射回精确执行配置。文本质量采用LiveBench相关分项，同批次完整相关分项另提供辅助均值；多模态使用对应专项依据。原始分数、测试与执行档位、费用、延迟及未知值一并保留，不跨批次混算，不用业务回归成绩补分。

### Liquid LoRA选模微调

部署使用2026-11-26训练的固定选模适配器，仅作用于**第二阶段、具有LiveBench主要批次证据的文本选模**。第一阶段需求判断和多模态仍使用原始权重；Decider、H2O可作为其他决策模型切换，但未加载这份适配器。

| 项目 | 实际配置 |
|---|---|
| 基座与参数 | 冻结Liquid d1-2B的BF16基座，在11个文本注意力 `o_proj` 层训练LoRA；rank 8、缩放系数2，附加A/B参数为float32 |
| 训练数据 | 7个已见路由上下文生成160条训练、32条开发验证；候选数量12/24/36/48，随机重编号、打乱顺序并使用合成价格 |
| 训练目标 | 同批次LiveBench相关均值减去费用惩罚，转成软标签；能力／均衡／成本偏好的费用权重分别为0／8／20，强模型收益高时减半 |
| 训练过程 | AdamW，学习率0.0002，两轮共320步，约466秒；按开发集交叉熵选择第240步权重 |
| 上线校验 | 启动核验适配器SHA-256、基座版本、模块和张量；每次响应记录权重版本与是否启用微调 |

这些训练样本是7个上下文的变体，**不是192个独立业务任务**。训练拟合自定义质量—价格规则，未使用业务答案或人工答题评分；开发集首选标签符合26/32不代表业务正确率。匿名化和微调后仍存在候选顺序敏感性，详见[历史诊断与对照](docs/INDEPENDENT_GATEWAY_HISTORY.zh.md#匿名证据与lora价格更新前72项回归)。端到端结果同时受输入格式、运行依据和下游输出影响，不能全部归因于微调。

[训练说明、权重与复现](validation/independent_gateway/anonymous-evidence-2026-11-26/training/README.zh.md) · [训练代码](validation/independent_gateway/anonymous-evidence-2026-11-26/training/train.py) · [完整选模机制](docs/PUBLIC_BENCHMARK_EVIDENCE.zh.md)。基座和衍生权重适用附带商业规模条件的[LFM Open License v1.0](validation/independent_gateway/anonymous-evidence-2026-11-26/training/BASE_MODEL_LICENSE.txt)，独立于网关代码许可。

### 推理、价格与可观测性

- **推理路径**：Liquid在现有A10G上使用原生Transformers BF16，第二阶段启用编译加速，第一阶段保持eager；正常请求仍为两次GPU调用。当前性能以本页线上实测为准。
- **价格覆盖**：发布快照中84个文本型号、106个合格配置均可估价；103个配置采用精确匹配的AWS单价，3个保留明确标注的外部参考价。合并Bedrock与FoundationModels两个官方价目表，区分区域、Global、长上下文和缓存费率；缺少实际媒体用量时总费保持未知。[价格规则与维护](validation/independent_gateway/pricing-2026-11-26/README.zh.md)
- **Agent首轮决策**：从第一次目标调用起，GPU接收完整任务、实际工具说明和系统约束；工具结果与用户要求分开。选型保存后再调用目标模型，后续每步继续路由。
- **会话边界修复**：向量、重排和媒体生成摘要不再作为聊天历史；读取旧记录时兼容处理，避免后续文本任务误判成向量任务并出现无候选。正常文本多轮历史继续保留，前端区分候选过滤与GPU弃选。726项软件测试通过。[专项验证](validation/independent_gateway/session-context-2026-12-01/README.zh.md)
- **可观测性**：工作台、历史与Agent步骤展示候选证据、选择概率、第二名差距、权重及快照版本。选择概率表示模型倾向，未经业务成功率校准。性能按路由、目标生成、缓存、费用和回退分别统计。
- **临时错误恢复**：对限流、服务暂不可用、模型未就绪和明确的内部错误采用带抖动的指数退避，并尊重上游Retry-After。同端点最多调用2次，持续失败后由GPU换到合格候选；最多3个端点、6次调用，执行总时限180秒。原模型重试、换模回退、错误码和AWS RequestId分别留档；超时、部分输出及原生媒体任务不自动重放。704项软件测试及合成浏览器恢复验证通过。[恢复规则](docs/SESSION_ROUTING.zh.md#沿用模型与回退的边界) · [验证记录](validation/independent_gateway/transient-recovery-2026-11-27/README.zh.md)
- **TLS连接恢复与诊断**：确认模型请求尚未发送的临时握手EOF，可在原端点退避重试一次；证书错误、阶段未知或已有部分输出仍停止。SSL底层原因及阶段写入页面、历史和日志，避免只显示空白错误。736项软件测试通过。[诊断、边界与发布验证](validation/independent_gateway/tls-recovery-2026-12-01/README.zh.md)

## 功能与部署

生产服务使用专用 **CloudFront + OAC + 私有S3、ECS Fargate、DynamoDB、g5.xlarge GPU和VPC**。自建用户认证，基础设施通过AWS SDK创建。当前资源和部署说明见[部署记录](deployment/DEPLOYED.md)。

[![独立模型网关AWS部署架构](docs/diagrams/decider-model-router-aws.zh.png)](docs/diagrams/decider-model-router-aws.zh.svg)

[服务架构与请求时序](docs/INDEPENDENT_SERVICE.zh.md) · [决策流程](docs/BEDROCK_CLASSIFIED_ROUTING.zh.md) · [下载SVG](docs/diagrams/decider-model-router-aws.zh.svg) · [下载高清PNG](docs/diagrams/decider-model-router-aws.zh.png)

- **行业Agent**：12个行业、每个4轮任务，支持自由追问。Strands Agent运行于AgentCore Runtime V2，经本项目模型入口调用原生工具和目标模型；业务记录明确标为合成数据。[行业说明](docs/INDUSTRY_AGENTS.zh.md)
- **聊天工作台**：普通任务和行业Agent采用连续聊天界面，可选模板或自由输入；决策模式、路由执行、模型切换与工具调用突出显示。请求参数集中在设置中，选项说明支持悬停、键盘聚焦和点击；普通聊天通过附件按钮上传图片、音频及视频。[操作说明](docs/SESSION_ROUTING.zh.md#工作台选项怎么用)
- **会话与历史**：按账户隔离并持久保存，支持完整成功历史、轮次裁剪、并发保护及私有附件复用；每轮由GPU决定沿用或切换配置。[会话路由与API](docs/SESSION_ROUTING.zh.md)
- **缓存、流式与恢复**：支持已核验型号的Bedrock原生缓存和流式输出；临时错误先退避重试，再按需要重新选模。关闭“临时错误自动恢复”后仅调用一次；部分输出或超时不自动重试。
- **自由输入与模板**：27个模板包含6个简单通用场景、12个行业任务及检索、多模态示例。模板仅填写输入，不参与分类匹配，支持任意自由任务。
- **多模态**：图片／视频理解、音频转写、英语语音生成、图片编辑和文档重排；私有保存附件和产物。当前区域无可用纯文生图或视频生成型号，页面展示能力缺口。
- **评测与账户**：保存输出、评分、耗时、费用及缺口，支持自定义任务、人工验收和导出；管理员管理账户，密码采用scrypt。软件测试、分类标签一致率和业务通过率分别报告。[评测方法](docs/effectiveness-evaluation.zh.md)

## 本地开发

```bash
uv sync --python 3.12 --extra dev --extra speech
export AUTH_COOKIE_SECURE=false
export AUTH_DB_PATH=.data/auth.sqlite3
export GATEWAY_DB_PATH=.data/gateway.sqlite3
.venv/bin/python -m scripts.manage_users create admin --admin
# 终端一：独立 API
SERVE_FRONTEND=false .venv/bin/uvicorn app.gateway_main:app --host 127.0.0.1 --port 8000
# 终端二：前端与同源 API 代理
.venv/bin/python -m scripts.serve_gateway --api http://127.0.0.1:8000
```

打开 `http://127.0.0.1:5173/`。真实推理需要配置 GPU 服务地址及服务密钥；Bedrock 使用后端 AWS 凭据。未配置模型服务时可登录、管理会话和查看流程回放。详细环境变量见 [.env.example](.env.example)。

## 验证与文档

```bash
.venv/bin/python -m pytest -q
# 浏览器验证额外需要 Playwright 和 Chromium
uv pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python -m scripts.check_gateway_browser --output .deployment/browser-check
```

浏览器脚本使用合成服务，只验证交互与集成，不生成模型性能结论。真实 AWS 验证另存于 [validation/independent_gateway](validation/independent_gateway/README.zh.md)。

独立生产入口为 `app.gateway_main:app`。旧批次通过率、微调对照、策略实验、发布及功能验收集中在[独立模型网关历史记录](docs/INDEPENDENT_GATEWAY_HISTORY.zh.md)；旧支付、视觉和多模型对比见[LEGACY.md](LEGACY.md)，更早演示资料见[项目历史](docs/HISTORY.md)。
