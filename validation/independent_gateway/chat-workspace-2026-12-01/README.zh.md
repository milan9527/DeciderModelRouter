# 聊天工作台发布验证

2026-12-01通过正式CloudFront入口发布新版聊天界面。普通任务和行业Agent均以问题与回答为主，场景模板可编辑，也可自由输入；决策模型、决策模式、路由执行和Agent工具调用集中显示。请求参数放入设置弹窗，选项文字支持悬停、键盘聚焦和点击提示。

普通聊天通过附件按钮上传图片、音频或视频，显示文件名、图片预览和移除按钮；沿用私有媒体接口及上传限制。Agent使用现有场景工具读取业务数据。会话切换清除当前展示，历史按时间显示多轮消息；流式失败保留已收到的回答，并显示错误。

## 验证

- **18项发布测试通过**，包含JS模块依赖与HTML引用资源均纳入发布清单；Ruff、四个改动JS的语法检查及差异空白检查通过。
- 独立静态前端、API、GPU测试服务的浏览器检查通过，无JavaScript错误。覆盖登录与账户隔离、历史持久化、模板、流式输出、临时错误恢复、无候选、决策服务失败和手机布局。
- 新增聊天检查覆盖附件选择/私有上传/预览/移除、设置提示、当前消息去重、切换会话、流式中断保留文字，以及Agent两轮连续对话、工具调用、模型切换、历史恢复与手机布局。Agent响应由浏览器拦截生成，明确标为合成数据。
- 正式浏览器加载27个普通模板和12个Agent场景，模板编辑、设置提示、聊天展示及390px手机布局正常，无JavaScript错误。
- 正式站点新建验证会话，输入“用一句中文解释什么是幂等操作。”并点击“仅分析路由”：真实Liquid从106个合格配置中选出GPT-5.6 Sol；页面与持久化状态均为`selected`，成功后输入框清空。

该次真实调用的**决策阶段合计646.412ms**，不包含目标执行或公网全程；没有调用目标模型。单次功能检查不作为延迟分位数、业务正确率或选模最优性的证据。既有184项广泛业务评测的冻结结果不变。

本地浏览器使用10次合成GPU调用和2次合成Agent提交，不包含真实模型调用。[通用浏览器检查](browser-verification.json) · [聊天专项检查](chat-checks.json) · [正式入口验证及资源哈希](production-verification.json)。

## 发布

仅发布前端9个对象，增加`chat.css`与`chat-ui.js`，同时刷新`/`和`/gateway/*`。最终CloudFront刷新`I2Z9L8CGPE3MWYBIT632NHD6UP`完成，9个线上文件的SHA-256均与源码一致。

API维持ECS revision35，运行任务1/1、待启动0；没有修改路由策略、GPU权重或AgentCore部署。本机完整审计目录为`.deployment/chat-workspace-20261201/`。

```bash
.venv/bin/python -m pytest -q tests/test_gateway_deploy.py
.venv/bin/python -m scripts.check_gateway_browser --output .deployment/chat-workspace-check
```

以下截图来自合成浏览器环境，展示界面布局，不代表真实模型答题结果：

[聊天工作台](chat-workspace.png) · [Agent连续对话与工具](agent-chat.png) · [设置悬停提示](settings-hint.png)
