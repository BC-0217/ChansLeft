ChansLeft · v0.3.0
https://github.com/BC-0217/ChansLeft/releases/tag/v0.3.0

ChansLeft 是一款用于检查文件、比较构建版本和验证发布版本的本地助手。它通过标准输入和输出与您的 AI 客户端进行通信。它无需账户或托管服务。

在 Windows 上安装

从发布页面下载 Windows 版 ZIP 文件并解压。 该可执行文件未签名。请将下载的 ZIP 文件的 SHA-256 哈希值与发布页面上的值进行比对。选择一个专用文件夹，其中仅包含您信任且愿意与 AI 客户端共享的文件。请勿选择驱动器、您的主文件夹或包含机密信息的文件夹。

连接到 Codex

将两个示例路径替换为您计算机上的绝对路径。如果旧版本已使用旧名称注册，请先删除该注册。在 PowerShell 中运行注册命令，然后启动新会话。双击可执行文件不会打开图形用户界面。

  # v0.1.x / v0.2.x → v0.3.0
  codex mcp remove chanleft

  # v0.3.0
  codex mcp add chansleft -- C:\Tools\ChansLeft\ChansLeft.exe --root D:\Checks
  codex mcp get chansleft

首次检查

请您的助手比较两个构建文件夹、查找重复文件或汇总日志。请求中的所有文件路径必须相对于您选择的文件夹。请使用正斜杠。以下命令可在不使用 AI 客户端的情况下检查磁盘使用情况。

  C:\Tools\ChansLeft\ChansLeft.exe --root D:\Checks --call disk.usage

理解结果

不完整的扫描不视为验证成功。请检查错误列表及是否达到任何限制。即使扫描已完成，仍可能报告差异。内容完全相同并不意味着该文件可以安全删除。清理报告仅提供建议候选项。

  complete / errors / limit_hit / truncated

可选功能

文件比较、结构化数据、磁盘分析、图像检查、日志分析、ZIP 工具、构建检查和服务器报告均可在一个程序中使用。运行构建、发送网络请求、收集主机指标、解码视频以及存储持久缓存需要额外配置。仅启用可信的构建配置文件。构建可能会在您的权限范围内修改文件。

  capabilities → discover → describe → execute
  batch / job / result

卸载

使用下方的最后一条命令注销注册。此操作不会删除您的文件。若要更新，请关闭客户端，用新版本替换已解压的程序，然后重新启动客户端。

  codex mcp remove chansleft
