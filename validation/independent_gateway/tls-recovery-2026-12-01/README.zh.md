# Bedrock TLS错误诊断与有限恢复

2026-12-01排查工作台“目标模型调用失败（SSLError）：”。最近100条账户运行记录中有3条SSL失败，分别涉及GPT-6.1 Sol、GPT-5.6 Sol和Nova Lite。该样本包含仅路由和其他非目标执行记录，不能直接将3/100解释为目标模型失败率。

最近请求`0dce6ce9c927683d3f950060`已完成Liquid选模，目标GPT-6.1 Sol的首次调用约3.036ms后失败，没有输出、AWS RequestId或HTTP状态。另两次分别约2.955ms和3.170ms，均未重试。[原始失败的脱敏摘要](original-errors.json)保留旧记录，没有改写结果。

## 已确认的问题与尚未知的原因

旧代码只保留`ClientError`的上游说明，遇到`BotoCoreError/SSLError`将说明设为空串，因此页面只剩空冒号；历史也将其归为通用503。恢复白名单只包含四类Bedrock服务错误，SSL错误不会重试。**可以确认TLS错误没有被恢复，但旧日志无法区分握手EOF、证书验证失败或请求发送后的连接中断。**

使用原生产revision35镜像、相同VPC子网和安全组运行独立诊断任务：对当时DNS返回的8个地址各握手2次，16次证书校验全部通过，协议TLSv1.3。GPT-6.1 Sol和Nova Micro各调用2次，其中一组在连接闲置60秒后执行，4次均完成。没有用户任务内容，输出上限1024 tokens；该探测没有复现原请求的SSL错误，不能据此断定原失败一定来自连接复用、特定网络设备或证书问题。[探测摘要](probe-verification.json)。

## 修复

- 在每个Bedrock客户端的连接池记录连接建立阶段的失败；此阶段尚未发送模型HTTP请求。保持证书链和域名验证，SDK内部重试仍为0。
- 只有确认请求尚未发送、错误为TLS握手EOF且没有证书验证错误时，沿用现有抖动退避，在原端点重试一次。最多2次端点调用，计入现有180秒总时限；关闭自动恢复时不重试。
- TLS属于共用传输链路，不因此GPU换模或给某一型号写入健康冷却。持续握手失败即停止。
- 阶段未知、证书错误、请求发送后的传输错误、已有文本/推理/工具输出仍不自动重放；原生媒体/异步生成保持既有不自动重放边界。
- 页面和后台显示脱敏后的SSL原因，历史保留`SSLError`类型、`transport_reason`、`transport_phase`、`transport_retryable`及实际重试次数。TLS原因中的URL和换行不会直接暴露到诊断。

客户端连接池是固定版本botocore/urllib3的内部集成，升级SDK时应继续执行真实HTTPS回归；没有替换证书包或降低TLS验证。

## 验证

隔离目录执行完整软件回归：**736 passed**。新增10项检查覆盖真实SDK遇到握手EOF、拒绝不可信证书、敏感URL脱敏、普通与流式调用同模型恢复、证书/未知阶段/关闭恢复时不重试、连续失败不换模或冷却，以及部分文字保留。

生产Python3.12 ARM64镜像构建通过，在容器内使用真实本地TLS断连验证`transport_phase=tls_handshake`、`transport_retryable=true`且证书验证仍开启。恢复行为使用故障注入验证，不宣称已观察到真实线上SSL故障被恢复。已有184项广泛业务评分和决策延迟保持原批次结果。

新版API承接流量后，通过正式CloudFront网关完成两次真实流式目标执行：一次限定GPT-6.1 Sol，一次由Liquid自动选出GPT-5.6 Sol，均返回完整结果，实际重试与换模均为0。两次均为新的简单连接测试，没有重放用户原任务，也没有复现原请求的max推理配置。[正式网关调用](live-check.json)。

## 发布与复现

API发布为ECS revision36，镜像摘要`sha256:99e938fe749359158bb220fecdcd854617f2096bd62f39ac0678d9f369b64dfe`。使用隔离目录构建，包含本次TLS修复及此前已发布代码。GPU权重、路由偏好和公开评测证据保持原版本。[部署核验](deployment-verification.json)。

```bash
.venv/bin/python -m pytest -q
# 针对TLS握手和恢复边界
.venv/bin/python -m pytest -q tests/test_bedrock_transport.py tests/test_gateway_recovery.py
```

真实HTTPS测试使用本地socket及临时自签名证书，验证握手中断可识别、无效证书会被拒绝，不需要AWS凭据或真实模型调用。完整本机审计目录为`.deployment/tls-recovery-20261201/`。
