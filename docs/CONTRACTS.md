# 快速核对接口与状态

本工程以《基于大语言模型的旅游智能助理平台的设计与实现》开题报告第三节为准。在 Python 服务运行后，通过 /docs 检查请求体、参数和实际路由。金额单位为元，写入前用十进制定点数校验。数据库中的业务时间统一为北京时间，日期范围包含起止日。

## 服务边界

- /api/auth/login 签发登录令牌。其他业务请求传 Authorization Bearer 令牌，按数据库中当前角色和城市重新校验。游客账号只绑定一位旅客。订单号、聊天中提及的姓名和手机号都不能授予权限。
- /api/chat/stream 接收 message、可选的 session_id 和 request_id。按事件 session、token、citation / chart / action / data、done 返回，中途断开可从会话列表重读。request_id 以账号为作用域，同一请求编号和相同内容回放已有结果。普通问候直接转发模型流。知识与办理结果经过校验后分段发送。流式回答需要更正时可能出现 replace，异常时出现 error。
- /api/business 提供酒店和订单查询、办理预览。经办人只能确认自己的卡片。对话及管理页调用同一套预览与确认服务。GET /api/chat/actions/{id} 可核对结果，POST /api/chat/actions/{id}/confirm 的 decision 只接受 confirm 或 reject。
- /api/documents 接收 UTF-8 Markdown、.docx 与文字 PDF，按版本保存原文和范围。重建时先构造新的关键词与向量索引，核对文档版本、切片标识和数量，再切换当前版本。历史订单按下单时的条款与版本核对。
- /api/askdata 与 /api/stats 共用指标和日期定义。模型只能选择允许的指标、维度与筛选条件。服务端生成参数化查询并经只读连接执行，结果含统计口径、行数据和同源图表。
- /api/admin 管理账号授权并按时间、订单查询审计。审计以操作者、会话、动作、订单关联，不记录原始口令、手机号或自由输入的退款原因。

## 订单与确认

1. 试算后保存卡片，业务未修改。卡片包含酒店、入住日、房型、订单号、规则版本、应付或可退金额和有效期。
2. 改选订单、关键条件改变或超过有效期，原卡失效。用户可主动撤销。对同一张卡重复确认只返回第一次结果并另记审计。
3. 确认事务中重新取当前权限、订单及相关退款，锁定后验证快照，原子提交业务变更、卡片结果和审计。任何一步异常都回滚。
4. 退款申请 applied → processing → refunded 分开记录。取消后保留 cancelled 订单状态，到账进度单独看退款单。独立退款到账后按累计金额进入 partial_refund 或 refunded。演示仅修改模拟记录。

```mermaid
stateDiagram-v2
    [*] --> created: 预览并冻结报价
    created --> rejected: 主动撤回
    created --> expired: 超时
    created --> invalidated: 换单或条件变化
    created --> confirmed: 复核通过并执行
    confirmed --> confirmed: 回放已有结果
```

```mermaid
sequenceDiagram
    actor U as 游客或经办人
    participant UI as 对话或订单页
    participant API as FastAPI
    participant B as 业务服务
    participant DB as 数据库
    U->>UI: 请求退订
    UI->>API: 预览
    API->>B: 账号、订单、金额
    B->>DB: 核验范围、条款，保存待确认动作
    B-->>UI: 试算及有效期
    U->>UI: 明确确认
    UI->>API: 动作编号、决定
    API->>B: 当前账号和决定
    B->>DB: 锁定并重新校验
    alt 首次且有效
        B->>DB: 变更、结果、审计同事务提交
    else 已处理或失效
        B->>DB: 只记录重复或失效
    end
    B-->>UI: 处理回执
```


## 行程与统计扩展

- 登录后 GET `/api/trips/options` 获取可选城市、地点名与兴趣，POST `/api/trips/plan` 接受 city、start、days、people、pace、interests、budget、avoid、notes、use_ai。仅 city 必填，日期为北京时间自然日。预算为全员总额，留空不限。返回 preferences、days、活动餐饮交通分项、总额、规划方式与使用说明。无可行预算时返回 400，参数无效返回 422。
- SSE 的 data 事件可带 itinerary，与独立规划接口同形。对话请求采用已有的 request_id 进行幂等回读。
- GET `/api/stats/overview` 接受 comparison（空、同比、环比），新增 avg_order、refund_rate、repurchase。经营问数响应中的 additional 保存其余指标的完整分析。对照结果包含基期时间、总量、变化与 SQL；按城市或酒店汇总时，行内可核对 baseline 和 change。


## 连接中断与重放

```mermaid
sequenceDiagram
    participant C as 对话页
    participant A as 对话接口
    participant DB as 业务库
    C->>A: POST /chat/stream，携带 request_id
    A->>DB: 登记会话与轮次，按账号及请求号去重
    A-->>C: session，token 和心跳
    Note over C,A: 连接可能在登记或返回内容时中断
    A->>DB: 核验当前权限，写入终态与上下文
    opt 写入结果不确定
        A->>DB: 在独立事务读取已有结果，仍在运行则标记中断
    end
    C->>A: GET /chat/requests/{request_id}
    A-->>C: 仅返回有权访问的原回执
    C->>A: GET /chat/sessions/{sid}
    A-->>C: 最新消息与已有确认卡
```

- 处理状态为 running、completed、failed 或 interrupted。流式读取在 45 秒内未见响应或心跳会结束本次连接，页面只读回查，不自动重新提交消息或确认。已接收的任务由服务端托管，正常退出时等待任务结束。
- 同一账号重复提交相同请求编号时回放原结果。若内容或明确指定的会话不一致则返回 409。回执返回 404 时不推断操作已成功或失败，应先核对会话、待办和订单。权限变化后旧回执仍会执行会话版本校验。
- 失败与超时均保留已有确认卡和业务结果。首字计时仅用于观测，计时写入失败或客户端早退时可以为空。
- GET /api/auth/mode 的 embedding 展示当前发布代的编码器。POST /api/documents 和 POST /api/documents/rebuild 返回 reused_vectors，后者为全量重建，固定为 0。


## 增强版接口

- POST /api/auth/register 仅在演示模式开放且允许注册时创建个人游客账号，接收 username、name、password。POST /api/auth/password 需要当前密码与新密码，修改后重新登录。共享演示账号不开放改密。
- GET、PUT、DELETE /api/trips/preferences 分别查询、保存和清除当前账号偏好。GET、POST /api/trips/favorites 查看列表或收藏；GET、DELETE /api/trips/favorites/{id} 仅对本人收藏生效。
- POST /api/routes/driving 只接受 stops 中 2 至 3 个同城目录地点名，返回 line、legs、km 和 minutes。GET /api/rag/graph 接受 start、topic、relation，返回关系路径、文档引用、城市与兴趣目录。


## 酒店管理接口

角色需要 inventory:manage 权限。GET /api/inventory/hotels 接受 day、city、keyword，返回授权城市、酒店及其房型的基础配置、当日价、库存、已售、可售、上下架和修订号。POST /api/inventory/hotels 新建酒店，PUT /api/inventory/hotels/{id} 更新酒店。POST /api/inventory/hotels/{id}/rooms 新建房型，PUT /api/inventory/rooms/{id} 更新房型。下架使用 active=false，无物理删除接口。

PUT /api/inventory/rooms/{id}/calendar 接受 start、end、revision 和可选 price、stock。日期含首尾，省略字段维持原值，显式 null 恢复默认。所有更新均要求对应对象的最新 revision。冲突时应重新读取，不能盲目重发。写入成功返回 id 和新 revision。


## 商业功能

| 入口 | 作用 |
| --- | --- |
| /api/guest/profile、/avatar | 本人信息与头像 |
| /api/guest/orders/{id}/review、/api/guest/reviews | 离店评价与公开审核结果 |
| /api/guest/coupons、/api/guest/manage | 领取、停发、评价审核与回复，预订传入领券记录 coupon_id |
| /api/merchants | 入驻、平台审核、商家范围库存与订单、退款、统计和结算 |
| /api/console/roles、/options、/health | 工作人员角色、运行参数、模型与进程指标 |
| /api/stats/export | 当前授权范围的 XLSX 汇总、分组明细、查询条件 |
| /api/sms/bind、/api/sms/reset | 绑定及重置。分别使用 POST send 与 confirm |

本版 GET /api/auth/mode 固定返回 payment_mode=demo 和空的 payment_channels。/api/payments 下的真实渠道接口不对外注册。桌面和 H5 通过同一预览及确认接口完成模拟交易。
