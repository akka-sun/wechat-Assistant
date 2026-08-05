# 个人微信 iLink 部署

个人微信通道使用腾讯 iLink Bot API 长轮询，不需要公网回调地址。机器人是独立的
iLink 联系人身份，不会接管扫码所用的个人微信号。第一版仅接受唯一 owner 的私聊文本。

## 启动

1. 复制 `.env.example` 为 `.env`，配置 `MODEL_BASE_URL`、`MODEL_NAME` 和
   `MODEL_API_KEY`，暂时保持 `WEIXIN_ENABLED=false`。
2. 执行 `docker compose up -d --build`。
3. 执行 `docker compose run --rm api python -m insightflow.channels.weixin.login`，
   用微信扫描终端输出的链接并在手机确认。凭证会写入 `insightflow-weixin` 数据卷。
4. 把 `.env` 的 `WEIXIN_ENABLED` 改为 `true`，执行 `docker compose up -d --build`。
5. 首次给 iLink 机器人发送文本，从 `docker compose logs api` 找到六位配对码。
6. 执行
   `docker compose exec api python -m insightflow.channels.weixin.pair ACCOUNT_ID CODE`。
7. 再发一条消息，通过 `curl http://localhost:8000/health` 确认 `weixin` 为 `polling`。

## 定时摘要和模型

每日摘要默认在 `Asia/Shanghai` 时区的 09:00 发送。owner 必须先发过至少一条消息，
系统才能保存主动发送所需的 `context_token`。修改 `WEIXIN_DIGEST_HOUR` 和
`WEIXIN_TIMEZONE` 后重启即可改变时间。

摘要模型未配置时复用主模型。需要独立低成本摘要模型时填写
`SUMMARY_MODEL_BASE_URL`、`SUMMARY_MODEL_NAME`、`SUMMARY_MODEL_API_KEY`。

## 故障恢复

- `weixin=degraded`：临时网络故障，程序会自动退避重试。
- `weixin=relogin_required`：令牌过期，重新运行二维码登录命令并重启。
- 没有回复：确认本机配对已完成，并检查日志中是否出现非 owner 拒绝。
- 每日摘要未发送：先主动给机器人发一条文本以刷新 `context_token`。
