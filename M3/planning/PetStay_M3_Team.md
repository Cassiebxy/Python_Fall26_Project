# PetStay · M3 团队计划

**演示目标**　在同一个空的狗区，20 位不同主人同时为不同的狗预订同样的两晚。服务器应允许多个连接同时收发消息，只确认一笔预订。团队要拿成功回复的 ID 与存档里的 active 记录逐一比对，再证明每晚占用、余量及重启后的结果都正确。

**起点**　已读《PetStay_M2_to_M3_Handover.md》、M2 团队与个人计划。11/28 核对 GitHub：main 为 `84e7f00`，M3 只有 README；另外两条可见分支 m1、yizhen-cancellation 均无 M3 目录。实施时从完整 M2 复制代码到 M3，使用独立测试存档。保留 TCP、UTF-8 JSON Lines、availability/book/cancel、现有 CLI 和 M1 日期规则。Guide p.2 用三人模板，本计划按 M0 实际四人分工。

## 五条规则怎样落到仓库

页码从 PDF 封面起算。Lab 单元从 1 开始，包含 Markdown，以下引用 Xinyi 完成版。表中位置是计划中的文件和函数；提交时在 README 替换为合并版本的真实行号。

|L9 p.17 规则 → M3 concept|课堂代码出处|PetStay 最小改动及验收|
|---|---|---|
|1 Threaded server → Concurrent server|L9 pp.5–7 明确给 TCP 的两种做法；L8 pp.7–8、Lab 5A 单元 12 的 Thread/start；Lab 4A 单元 26 的 accept/handle|Xinyi 在 server.serve 的 accept 后启动一条连接线程，复用原 handle。A 留半行不发，B 仍能完成查询，再让 A 补换行并收到自己的回复。|
|2 One lock, made once → Protected critical sections|L8 pp.26、35–40；Lab 5A 单元 19；Lab 5B 单元 9 的 state_lock|Anita 在唯一 ServerState 中建一把 Lock。book 和 cancel 从复制当前 service 到保存并发布都持锁；availability 也在同一把锁下生成查询结果。Kyrie 将 protocol 中直接访问 state.service 的查询改为 state.availability。|
|3 Nothing slow inside it → Protected critical sections|L9 pp.11–14；Lab 5B 单元 9 的 check_login、with state_lock 与 reply 的位置|socket 读行、解析、回包和演示输出均在锁外。锁内保留本次提交必须完成的保存。半行客户端不得堵住其他人的查询；一条连接上多个请求仍顺序响应。|
|4 Save under the same lock → Consistent saving|L9 pp.15–16；Lab 5B 单元 9 的 tmp → os.replace|沿用 M2 ServerState._commit 和 BookingService.save。加锁覆盖 draft → 校验与变更 → 写临时文件并替换 → 发布。不在 _commit 重复获取同一把 Lock。保存失败回 save failed，内存及原文件仍可读且与操作前一致。|
|5 Prove it → Load and correctness script|L8 pp.41–43；L9 pp.8–10；Lab 5A 单元 25、Lab 5B 单元 18、21|Yizhen 把线程池中的一次 HTTP enroll 换成一次 TCP book。统计成功、预期业务拒绝和意外错误，读取真实最终状态，按下表输出逐轮 PASS/FAIL。|

## Guide 另列的 depth concept

**建议选择 producer–consumer with queue.Queue：后台预订操作日志。** 柜台需要查看成功预约和取消的办理记录。并发连接线程生产事件，一条后台线程独占日志文件并按出队顺序写一行，慢日志写入因此不会占用预订锁。选择此项可直接沿用 L9 pp.31–32 的 outbox、get、STOP 和 join，也能保留默认服务器始终加锁的行为。

Kyrie 负责实现。book/cancel 保存并发布成功后，在锁外把不可变的 (operation, booking_id) 放入共享队列；查询和失败操作不入队。消费者只写独立的操作日志，不修改预订存档。Xinyi 在启动时连好队列，正常停止时先关闭输入、等已连接的生产者结束，再投一个 STOP 并 join 消费者。按事件集合核对日志，无需假设日志顺序等于事务提交顺序。Demo 用一次成功预订、一次成功取消和多次拒绝，正常退出后该 ID 应恰好有两行。README 说明异常退出时尚未写出的日志可能丢失，业务恢复以 JSON 存档为准。

## 四人分工及交接点

|成员|本人写的代码|交接给谁、如何验收|
|---|---|---|
|Xinyi|M3/server.py 连接线程与生命周期；在 demo_server.py 扩展双连接检查|保留 serve(state, process_line, send) 让 echo demo 可用。与 Kyrie 接好日志启停；把启动方式交给 Yizhen。现场解释 A 阻塞时 B 为什么能返回。|
|Anita|M3/state.py 的单锁读写事务、隔离存档启动、失败和重启检查|给 Kyrie 提供 availability/book/cancel；给 Yizhen 提供用 load_state(path) 启动临时实例的方法。说明读写锁边界、保存失败为何不发布。|
|Kyrie|M3/protocol.py 查询入口及成功写操作的事件；后台日志消费者和停止操作|向 Xinyi 提供日志生命周期接口和可选事件回调，向 Yizhen 提供可核对的日志格式。展示拒绝不会生成成功事件。|
|Yizhen|M3/load_test.py 并发客户端、断言、退出状态；汇总 README|复用 client.exchange 的网络编解码，必要时允许传测试地址并保留 CLI 默认值。打印下表的观测值，每人提供实际代码行和贡献。|

## 正确性脚本与现场证据

每轮启动隔离的服务端，使用临时目录和新存档，等待一次真实 TCP 查询成功后开始；沿用 M2 的 cat=2、dog=1。固定窗口 12/01 入住、12/03 退房，检查 12/01 和 12/02。用 20 个 worker，各开独立连接，在发送前同步起跑（例如带 timeout 的 Barrier）。在一个窗口上各用不同 pet_id，确保拒绝原因是容量。网络错误、超时、非预期业务错误单列为 error，任一出现即 FAIL。

|场景|验收条件|
|---|---|
|争最后一个两晚名额|20 次返回中 ok=1、容量拒绝=19、error=0；成功回复 ID 集合等于存档中本轮 active ID 集合。逐宠物类型、逐夜从 active 记录按入住含、退房不含重算占用，等于 areas 中的 occupancy，且在 0 与 capacity 之间；网络查询余量等于 capacity 减占用。两晚狗余量均为 0，猫区不变。|
|重复取消|20 个客户端取消同一成功 ID，恰好一次成功、19 次已取消、无意外错误；两晚占用归零，余量各为 1，该记录为 cancelled。|
|多晚全成或全败|只订第二晚，再尝试覆盖两晚的新预订，断言拒绝且前后两晚余量、记录集合都相同；第一晚仍有 1 位。|
|保存和恢复|在成功预订后停止并用同一存档重启，核对两晚余量和 active ID；模拟一次 save 失败，验证错误回复、磁盘与内存均保留旧状态。|
|重复与汇总|建议完整跑 3 轮，每轮使用新目录，打印每个阶段的 counts、实际状态及 PASS/FAIL，任何失败令脚本非零退出。正式展示选一次现场运行，附此前各轮真实结果。|

## 课程材料覆盖与采用范围

已检索 PPT 文件夹 10 份 PDF（L1–9 和 Practice Exam L10）及 Lab 文件夹 18 份 notebook（1A、1B、2A、2B、3、4A、4B、5A、5B，各含模板和个人版）。

|材料|本项目中的用法|
|---|---|
|L1–3；Lab 1A/1B/2A|沿用已有函数、文件读写、异常与 CLI；数据分析和外部 requests API 不构成这里的冲突。|
|L4–5；Lab 2B/3|已有 BoardingArea、Reservation 和领域异常提供容量、状态与拒绝原因。复用 M2 的 models/services。|
|L6；Lab 4A|pp.18–22 的逐行分帧和分派，p.25 的服务端存档，pp.26–27 的客户端超时；为并发改造提供原 TCP 路径。|
|L7；Lab 4B|对照同步 HTTP 请求、分发与回复；项目沿用 M2 已验证的 TCP 线协议。|
|L8–9；Lab 5A/5B|新代码的主要出处，具体片段见五条规则和 depth 设计。L10 是练习考试安排，无额外 M3 实现片段。|

## 里程碑与交付（美东时间）

1. **11/28–29 建议**：四人确认分工和 depth；从同一提交建 M3，约定状态入口、事件回调和测试存档；Xinyi 先用 echo 验证双连接，Anita 完成事务，Kyrie 和 Yizhen 可用接口样例并行开发。
2. **11/30–12/01 建议**：接通真实三种操作，跑上表、M2 framing/错误后继续查询和日志退出检查。每人交 concept、最终文件与行号、为何放在这里、演示证据。
3. **12/02 11:59 PM**：Gradescope 小组交项目目录 ZIP + 含 concept map 的 README PDF。README 写运行命令、协议、设计、每处临界区的原因（各一两句）、所选 depth 及适用理由、限制、AI 使用和末尾个人贡献表。从干净解压目录按命令复跑。评分：核心概念 45%、depth 10%、运行与组织 10%、README/concept map 10%、展示 25%。
4. **12/03 9:00 AM 前**交 slides；当天四人都发言，6 分钟展示 + 2 分钟问答。建议 Xinyi 1 分钟讲 M0 冲突与连接线程，Anita 1.5 分钟讲锁与存档，Yizhen 2 分钟现场运行并解释计数，Kyrie 1.5 分钟展示队列及限制。每人能解释其他模块。
5. **12/04**：各自提交保密 final peer evaluation。

依据：Project Guide pp.2、6–9；M0 Proposal p.2；L9 p.17、pp.31–32；[GitHub M2 基线](https://github.com/Cassiebxy/Python_Fall26_Project/tree/84e7f003aa67c60d7d592e0faff93af3f51be0b2/M2)。
