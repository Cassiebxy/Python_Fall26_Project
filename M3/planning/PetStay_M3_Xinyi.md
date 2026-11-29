# PetStay · M3 Xinyi 个人计划

**我的交付**　在 M3/server.py 把 M2 的单连接循环改为每条连接一个线程，在 M3/demo_server.py 加一个可重复的双连接检查。要让 TA 看到：A 的请求缺一个换行，可以一直等；与此同时 B 已经能拿到回复。抢最后一个名额是否正确由全队的 load_test.py 另行证明。两项演示分别回答“能否同时服务”和“并发时状态是否正确”。

## 对照课堂代码动哪几处

M2 行号对应 main 的 84e7f00。PDF 从封面起算；Lab 单元从 1 开始，计入 Markdown。下文均为实施计划。

|要做的事|先看哪里|落到 PetStay|
|---|---|---|
|理解为何第二个客户端会等|M2/server.py 第 21 行起的 serve；L6 pp.6–9、19、22；PSF_Lab4A-Xinyi Bao.ipynb 单元 26 的 main 和 handle|现在 accept 后立即在主线程执行 handle，而 handle 会循环读到断线。A 只发半行时，主线程就停在读行。|
|把一条连接交给一个 worker|L9 pp.5–6 明确写出 TCP 可以为每次 accept 返回的连接启动线程；L8 pp.7–10 和 PSF_Lab5A-Xinyi Bao.ipynb 单元 12 的 Thread(target=..., args=...)、start()、join()|保留 listener 和 serve 签名。每次 accept 后立即 start，主线程回去接下一人；join 放到停止阶段。使用一个小函数负责单个 conn 的关闭和 ConnectionError。|
|保证 framing 和状态共享|M2/server.py 第 10–18 行 handle、第 37 行起 main；L6 pp.18–22；Lab 4A 单元 14、26|现成 handle 继续检查末尾换行、调用 process_line、用 send 回包。main 只 load_state 一次，每个 worker 收到同一个 state；同一连接上的请求仍由同一 worker 顺序处理。|
|应对 20 个客户端同时连接|PSF_Lab5B-Xinyi Bao.ipynb 单元 9 的 request_queue_size = 64|现有代码用原生 socket，可把 listen() 写成 listen(64)。这是待 accept 的连接队列长度；提供并发服务的是上面的 Thread.start()。|
|明确锁的边界|L8 pp.35–40，L9 pp.11–16；Lab 5B 单元 9 的 with state_lock 和之后的 reply|我的 handle 继续在锁外做读行与 send。Kyrie 在分派层调用 Anita 的 state.availability/book/cancel；这些方法返回时状态锁已释放。完整连接循环外面不能套状态锁。|
|接好 depth 的启停|L9 pp.31–32 的 Queue、STOP、join|Kyrie 写队列和消费函数，我接服务器生命周期。启动一次日志消费者，成功操作由协议层投事件。退出先停接客，让连接 worker 全部结束，再送一个 STOP 并等待唯一消费者写完。|

## 拟改的核心片段

下面是从 **M2 serve 的 accept 循环**切出来的草图。连接处理函数继续调用原有 handle。与 Lab 5A 单元 12 相比，参数由学生 ID 换为 accept 返回的 socket、共享状态和两个现成函数；连接到达时就能启动。

```python
def serve_connection(conn, state, process_line, send):
    with conn:
        try:
            handle(conn, state, process_line, send)
        except ConnectionError:
            return

# serve() 内；listener 已 bind 并 listen
conn, _ = listener.accept()
worker = threading.Thread(
    target=serve_connection,
    args=(conn, state, process_line, send),
)
worker.start()
```

**两个容易改错的地方。** 第一，M2 的 `with conn:` 要跟着处理逻辑搬进 worker。留在 accept 循环会使主线程可能在线程开始读之前关闭 socket。第二，Lab 5A 已经知道所有学生，先 start 再集体 join；PetStay 随时可能来新连接，若在每次 start 后立刻 join，B 又得等 A 离开。

**收尾实现。** 主线程登记活动的 (worker, conn)，定期移除已结束的条目。Ctrl+C 后关闭 listener，对仍打开的连接结束读取，使等待半行的 worker 能退出；允许已进入状态更新的请求完成保存和事件入队，再 join 这些 worker。最后调用 Kyrie 的日志停止接口。测试正常退出时用完整收到回复的请求核对日志，另测闲置连接不会让服务器停不下来。客户端在提交后丢失回复时沿用 M2 的结果未知语义。

## 我的开发与验收顺序

1. **先在完整副本跑 M2 基线。** 保留 M2 原目录。在完整 M3 工作副本中检查 server、protocol、state、models、services、client、demo_server 均存在。沿用 M2 的 echo-server/framing 与 server/query 演示方式，各模式分开占用 5050。
2. **先用 echo 做双连接。** 扩展原 demo 的 encode、read_reply 和 _check。A 只发一条合法 JSON 的正文，不发换行；B 随即连接并发完整的一行。在 A 保持打开时，断言 B 在有限 timeout 内先收到自己的 echo。然后 A 补换行，断言它收到自己的 echo。测试用不同标记区分两条回复，并在失败时清理两个连接。把同一检查在 M2 基线上跑一次，应能看到 B 等待；M3 版本应通过。
3. **再跑原 framing。** 两条请求一次发送仍有两条有序回复；A 发送半条后主动断开，B 仍能查询；同一连接收到 bad request 后继续合法查询。服务端不应因某个客户端断线而停止 accept。
4. **交接真实 server。** 与 Anita 确认仅启动时加载一个 ServerState；与 Kyrie 确认成功的 book/cancel 都可用返回 ID 或请求 ID 投日志，save failed 不投事件；与 Yizhen 确认测试启动器使用独立路径和与客户端相同的地址。建议保留默认地址，并把测试地址作为可选参数。echo 模式可沿用原回调接口。
5. **联调和文档。** 观察 20 个真实客户端三轮抢同一两晚；先看 error=0，再核对成功与拒绝数、成功 ID、逐晚占用和重启结果。双连接 demo 通过才能说明读 socket 不会堵住其他连接；全队 counts 和不变量通过才是业务正确性的证据。合并后在同一提交标定 server.py 与 demo_server.py 的真实行号，提供运行命令、实际输出和 AI 协助说明。

## 给 README 与展示的交付文字

|Concept map 草稿|Where（合并后补实际行号）|Why it is needed here|
|---|---|---|
|Concurrent server|M3/server.py · serve / serve_connection|Each accepted TCP connection has its own worker, so waiting for one client's newline does not block other clients.|
|Protected critical sections（与 Anita 合写）|M3/server.py · handle；M3/state.py · availability / book / cancel|Socket reads and replies stay outside the state lock. The state methods use one lock to protect a consistent read or a complete update.|
|并发演示证据|M3/demo_server.py · 新的双连接检查|Client B receives its reply while client A still has an unfinished request.|

现场开场可用：“Two owners are trying to book the last dog space for the same two nights. Our server can talk to both owners at once. The shared booking state still has to decide which request gets the space.” 随后把讲解交给 Anita 说明哪几行必须一起完成。每个人还要能解释压测如何发现“回复了两个成功、磁盘却只有一条记录”。

参考：[已提交的 M2/server.py](https://github.com/Cassiebxy/Python_Fall26_Project/blob/84e7f003aa67c60d7d592e0faff93af3f51be0b2/M2/server.py)、Project Guide pp.6–9、同目录 PetStay_M3_Team.md。
