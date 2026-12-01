# DeciderModelRouter

独立的 Amazon Bedrock 模型网关，通过GPU决策模型分析任务需求、选择目标模型，并执行聊天、多模态和行业Agent任务。

[在线工作台](https://d3eipg2g3l3an3.cloudfront.net/) · [项目概述](#项目概述) · [部署](#部署) · [测试结果摘要](#测试结果摘要) · [性能结果](#性能结果)

## 项目概述

默认使用 **Liquid d1-2B**：第一阶段判断任务需求，第二阶段依据公开评测、价格和运行延迟选择模型配置。后端校验能力、上下文、预算与配额，支持切换Decider或H2O作为决策模型。Liquid在部分文本选模场景加载LoRA适配器，机制及训练细节见[选模说明](docs/PUBLIC_BENCHMARK_EVIDENCE.zh.md)和[训练文档](validation/independent_gateway/anonymous-evidence-2026-11-26/training/README.zh.md)。

- **聊天工作台**：支持自由输入、27个场景模板和媒体附件，展示决策模式、选型依据及执行过程。
- **行业Agent**：覆盖12个行业，支持工具查询与连续追问；每次模型调用前重新路由，并保留对话上下文。
- **多模态与检索**：支持图片／视频理解、音频转写、英语语音生成、图片编辑、向量和文档重排；当前无可用纯文生图或视频生成端点。
- **会话与账户**：历史、附件及评测按账户隔离并持久保存，支持流式输出、原生提示词缓存和临时错误恢复。
- **效果评测**：支持预设及自定义任务、结果评分、人工复核和导出。

[会话与API](docs/SESSION_ROUTING.zh.md) · [行业Agent](docs/INDUSTRY_AGENTS.zh.md) · [评测方法](docs/effectiveness-evaluation.zh.md)

## 部署

生产服务运行于AWS，使用 **CloudFront + OAC + 私有S3、ECS Fargate、DynamoDB、g5.xlarge GPU、VPC和AgentCore Runtime V2**。独立API入口为 `app.gateway_main:app`，基础设施与发布通过AWS SDK管理。

[![独立模型网关AWS部署架构](docs/diagrams/decider-model-router-aws.zh.png)](docs/diagrams/decider-model-router-aws.zh.svg)

[AWS部署步骤](docs/INDEPENDENT_SERVICE.zh.md#直接-aws-部署) · [部署记录](deployment/DEPLOYED.md) · [服务架构与请求时序](docs/INDEPENDENT_SERVICE.zh.md) · [下载架构SVG](docs/diagrams/decider-model-router-aws.zh.svg)

本地运行：

```bash
uv sync --python 3.12 --extra dev --extra speech
export AUTH_COOKIE_SECURE=false
export AUTH_DB_PATH=.data/auth.sqlite3
export GATEWAY_DB_PATH=.data/gateway.sqlite3
.venv/bin/python -m scripts.manage_users create admin --admin
# 终端一：独立API
SERVE_FRONTEND=false .venv/bin/uvicorn app.gateway_main:app --host 127.0.0.1 --port 8000
# 终端二：前端与同源API代理
.venv/bin/python -m scripts.serve_gateway --api http://127.0.0.1:8000
```

打开 `http://127.0.0.1:5173/`。真实推理需要配置GPU服务地址及密钥，Bedrock使用后端AWS凭据。未配置模型服务时可登录、管理会话和查看回放；环境变量见 [.env.example](.env.example)。

## 测试结果摘要

2026-12-01经正式CloudFront入口测试 **ECS revision34、真实AgentCore V2**，共184项，覆盖24类业务、通用任务、代码、连续对话、多模态与检索，以及12个行业的四轮Agent任务。题目与标准在首次调用前冻结，沿用已部署LoRA；后续发布不回填本批结果。

| 范围 | 严格通过 | 内容通过 | 执行完成 |
|---|---:|---:|---:|
| **全部计划项** | **168/184（91.30%）** | **174/184（94.57%）** | **179/184** |
| 24类业务 | 68/72（94.44%） | 68/72（94.44%） | 71/72 |
| 通用任务 | 24/24（100.00%） | 24/24（100.00%） | 24/24 |
| 代码功能 | 5/8（62.50%） | 8/8（100.00%） | 8/8 |
| 连续对话 | 24/24（100.00%） | 24/24（100.00%） | 24/24 |
| 多模态与检索 | 5/8（62.50%） | 6/8（75.00%） | 7/8 |
| 真实Agent多轮 | 42/48（87.50%） | 44/48（91.67%） | 45/48 |

严格通过要求完整交付、内容正确且符合格式；失败与未测均保留在分母。8道代码题的1324项隔离功能检查全过，其中3个回答因添加代码围栏未通过严格格式要求。开放题按冻结标准非盲复核，结果反映网关与下游模型的联合表现。

[完整测试报告](validation/independent_gateway/broad-production-2026-12-01/README.zh.md) · [逐项结果](validation/independent_gateway/broad-production-2026-12-01/cases.zh.md) · [任务与回答](validation/independent_gateway/broad-production-2026-12-01/answers.zh.md)

## 性能结果

仅统计 **Liquid d1-2B的需求判断与模型选择阶段**，不包含目标模型生成、完整网关路由或公网请求全程。上述测试记录195条决策请求，其中194条计时完整、共388次完成的推理调用；另1条在需求判断阶段返回503，不按0ms计入分位数。

| 决策阶段 | 完整计时样本 | 服务内P50 / P95 | 阶段调用P50 / P95 |
|---|---:|---:|---:|
| 第一阶段：需求判断 | 194 | 104 / 254ms | 123 / 797ms |
| 第二阶段：模型选择 | 194 | 534 / 623ms | 565 / 933ms |
| **两阶段合计** | **194** | **685 / 727ms** | **730 / 1488ms** |

服务内时间包含输入处理、前向计算、CUDA同步与清理；阶段调用还包括决策排队、通信、校验及选模输入准备。合计先按每次请求相加，再计算P50/P95。

普通任务并发上限2，两阶段调用P50/P95为 **742/1519ms**；Agent串行执行，58个完整模型步骤为 **690/734ms**。按Agent用户轮次累计各步骤决策时间，46轮的P50/P95为 **706/1298ms**。这些结果来自本轮测试，不代表高并发容量。

[逐次计时与统计口径](validation/independent_gateway/broad-production-2026-12-01/decision-latency.json) · [历史测试与优化记录](docs/INDEPENDENT_GATEWAY_HISTORY.zh.md)
