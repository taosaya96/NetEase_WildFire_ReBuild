# 原版登录界面的离线开发配置

目标是让 Windows 桌面工程在未认证状态显示原版登录界面。账号输入、二维码、第三方授权、服务器选择和重试保持不可用。禁止发起网络连接、收集设备标识、上传日志，禁止返回登录成功或授予权益。未提供本地会话时停在登录界面。

以下行号相对 port/build/recovered/ENTITIES_PY/client/。建议仅在独立桌面工程中启用这些限制，保留原始脚本、客户端目录、正式配置和数据库。未注明为实测的内容均是源码分析或接入建议。

## 最小启动顺序

1. 在 BWAutoImport.install 载入实体和客户端模块之前装好离线限制。模块导入本身可能触发更新、服务或线程。先拒绝外部连接、DNS、网页、邮件槽、外部进程和 SDK 调用，再导入原脚本。只配置 Python socket 无法覆盖原生 SDK、BigWorld.connect、WebView 和子进程。
2. 在独立资源根目录提供 client_service_config.xml，内容为 `<root/>`。验证 ResMgr.fileExist 为真，openSection 可读，openSections('service') 为空。若不可读，在离线宿主跳过服务启动并记录原因。缺文件会走默认日志服务分支。
3. 保留 tw2.py 第 197、210 行对 FsmGame.ST_START 和 ST_LOGON 的请求。logic/fsmgame.py 第 236–243 行将 ST_LOGON 交给 LogonManager。ST_OFFLINE 在发布版是普通状态管理器，在开发版进入 DebugManager，两种模式都不能替代原登录界面。
4. 在首次创建登录面板前禁用第三方网页、历史账号、自动登录、IP 查询和监控。保留界面构造、布局和原始资源加载。显示“离线预览，登录不可用”，锁定账号输入与提交、切换账号、二维码和第三方入口，取消自动聚焦。界面仍需响应窗口和关闭操作。
5. 保留 tw2.start 的 C_ui.asyncLoadEnable、CacheBDB.release_delay_data 和 guiManager.get_ui('logon')。第 370 行会在一秒后调用登录，离线宿主不要排入队列，或在排队前将面板的登录入口设为明确拒绝。不能伪造成功回调来消除等待状态。

## 配置及副作用

| 位置 | 原始分支 | 离线接入建议 |
| --- | --- | --- |
| helper/client_services/clientservicemanager.py 第 17–36、43–63 行 | 缺少 client_service_config.xml 时启动 USLogService。有配置时逐项读取 service_name 和 enabled。可用服务还有 HackService、ReplayService | 空根节点或逐项设为 false。保留 start_service 的离线拒绝，防止其他入口再次启动。observer.py 第 1072 行也会调用此配置 |
| account.py 第 11–99 行 | 模块导入时包含发布版和开发版两套更新读取路径 | 在导入前禁止远端更新和远端代码加载。开发分支的 HeadCode 保持为空。发布分支还需单独限制 TextFetcher |
| tw2.py 第 229–243、289–293 行 | 非发布版可启动 GameToolsService，并在发送日志前读取当前系统用户名 | 保持实际发行标记。离线启动环境中设置 DISABLE_RPYC，值可用 1。即使日志接收端关闭，也应跳过开发者信息采集表达式 |
| guis/logon/logonpanel.py 第 360–433 行 | 非发布版还会读取 logon_helper.xml、处理自动登录辅助设置 | 独立资源目录不带历史辅助文件，不启用自动登录或自动填充 |
| guis/logon/thirdpartylogin.py 第 22、75–88、114–157 行 | ../game/openid_client.xml 不存在或 type 为 0 时没有有效渠道。权益检查器构造时主动执行 config，有渠道时可能读写本机标记 | 独立目录不提供渠道文件。拒绝构造外部权益服务，查询返回未获得权益。关闭二次检查不能作为授权依据 |
| guis/logon/logonmanager.py 第 78–104、426–449 行 | 进入时启动背景音乐、读取历史用户设置，并在下一帧处理窗口、设置保存和 WFMonitorManager。conf/personal/signInQrcode 控制二维码偏好 | 省略历史读取和账户写入。独立设置中关闭二维码偏好。禁用监控器和音频后端，保留必要的窗口布局。仅将非敏感显示设置写入测试目录 |
| system/network.py 第 44–64、224–263 行 | Network.init 创建单例，构造时 ServerArea.load 在非发布版尝试远端列表，随后还可能读 ../server.ini 或 ../game/server.lst。连接方法另调 BigWorld.connect | 保留空 ServerArea 对象，拒绝 load、connect 和重连。无可用服务器时给出明确提示。不要复用真实服务器配置或触发连接成功分支 |
| tw2.py 第 259、531–533 行 | loginSocketTick 执行 asyncore.loop 并每 0.2 秒重新注册 | 登录服务关闭时不启动此循环，或验证套接字映射始终为空。退出时取消相关定时器 |
| tw2.py 第 305–315、508–523 行 | 注册邮件槽、初始化 OBS、实例化权益检查器，发布版退出时可能启动报告程序 | 跳过这些外部副作用。helper/obshelper.py 第 286–288 行直接请求运行子进程。system/wfmonitormanager.py 第 64–80 行还会启动及重启托盘程序 |

## 登录与遥测的关键入口

- **登录面板。** guis/guiconst.py 第 31 行将 logon 映射到 guis.logon.logonPanel.LogonPanel。实际应保护 LogonPanel.unisdk_login，见 guis/logon/logonpanel.py 第 97–104 行。只在 LogonManager 上设置同名方法无法阻止面板调用。guis/logon/logonmanager.py 第 258–264 行的重置流程也会再次调用面板。
- **显示事件。** guis/logon/logonpanel.py 第 75 行即创建 ThirdpartyLogin，早于渠道检查。guis/logon/thirdpartylogin.py 第 249–263 行构造 WebAdaptor。离线 UI 需要禁用 WebView 的加载、弹窗、回调和授权，不要认为渠道文件缺失即可阻止创建网页组件。面板 set_visible 在第 282、291、293 行安排输入激活、OAuth 检查和 IP 查询。第 662–664 行会启动查询线程，实际外部调用在第 27–41 行，应在建线程前阻断。
- **SDK。** tw2.py 第 277 行调用 initialize。helper/client_services/unisdkwrapper.py 第 31–47、83–103、109–132 行表明 SDK 是单例。初始化选项 UNISDK_DISABLE_CONFIG 并不阻止调用原生初始化。未初始化时调用 login 仍可能留下待办。拒绝 initialize、login、switch_account 和登录状态查询，保持 is_init 和认证状态为假。不要调用 on_unisdk_init_cb，它会直接置为已初始化。阻止成功回调注册和后续登录线程，避免账户输入、支付及上报入口。should_blocking 继续反映本地 UI 状态，不要用永久阻塞冻结整个窗口。
- **日志与异常。** helper/elklogger.py 第 104–112 行先采集基础数据，可附加设备信息，然后入队。第 12–52 行定义后台线程和外部发送。应在 send_elk_log 函数入口拒绝，避免打印原始参数、收集设备信息和创建线程。同步拒绝 UniSDK.drpf_log、BigWorld.postScriptError 以及退出上报。helper/exceptionchannel.py 第 60–62 行只是打开游戏状态标记，第 188 行另有异常提交。诊断日志只写事件名、拒绝原因和次数，不记录表单、设备信息或完整请求。

## 已做的只读验证

使用 Python 3 在内存中单独载入 clientservicemanager.py 第 17–30 行。ResMgr 使用只读测试输入，start_service 只记录名称，未导入任何服务实现。四个分支均与源码一致。

| 配置输入 | 记录到的服务启动请求 |
| --- | --- |
| 文件不存在 | USLogService |
| 空根节点 | 无 |
| USLogService 的 enabled 为 false | 无 |
| USLogService 关闭，ReplayService 打开 | 仅 ReplayService |

另对 8 份恢复脚本核对清单摘要并检查 38 个调用位置。检查时 port/build/desktop/game/res/client_service_config.xml 是无 service 子节点的 root，嵌入式模块目录快照包含 ResMgr.fileExist。磁盘文件存在仍需在实际引擎确认资源解析优先级。

## 后续引擎验收

1. 在单客户端、独立测试目录和禁止外连的环境复核。记录 ST_LOGON、实际面板类型、可见状态及屏幕截图。至少覆盖下一帧和一秒自动登录回调之后。
2. 反复打开、隐藏、重显、重置登录面板并测试相关按键。所有授权入口保持禁用或明确失败，未创建会话，不进入选服成功、创建角色或城市状态。
3. 核对客户端日志、进程树与网络事件，确认无实际 DNS 请求、外连、网页、监控、OBS、报告进程和上传线程。仅有拒绝日志不足以证明没有其他外部通道。
4. 退出后检查原账号文件、数据库与本机标记未变动，无残余进程。此次仅做源码与配置分支检查，未启动客户端，未验证界面显示或完整运行期隔离。
