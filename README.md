# Local Comic Studio · 0.1.0

本地 AI 漫画创作工作台的 **Windows 公开预览版**。管理故事、人物、画风和分镜，编辑画格版本、中文对白与页面，导出 PNG/PDF。

这是软件工作台，不是训练完成的漫画模型。源码采用 MIT，模型、字体和图片各自遵循原授权。测试通过不代表生成内容正确。

## 功能

- 本地 Ollama 结构化推理和 ComfyUI HTTP/WebSocket 生成，无云端回退。
- 人物、服装、画风与画格参数分别管理，逐格版本、人工验收及采用。
- 工作流决定底模，用户独立选择兼容 LoRA、权重与采样配置，保存并绑定版本。
- 中文可编辑气泡、字体和逐气泡字号，多边形分格、人物/气泡出框、手机长条、PNG/PDF。
- 持久队列、显式恢复、参数快照、校验型工作区备份。

默认**信息核对模式**，不加载模型、不执行生产任务、不自动下载模型，自动重绘关闭。缺少预览时明确不可用，不伪造连接或模型效果。

## 安装

目标环境：Windows 11，Python 3.11+、Node.js 22+、npm。图片生成另需用户已有的 ComfyUI、工作流与兼容模型，文本解析另需本机 Ollama。未承诺所有显卡和工作流兼容。

```powershell
git clone https://github.com/Jackeyhate9/local-comic-studio.git
cd local-comic-studio
.\scripts\setup.ps1
.\scripts\start.ps1
```

打开 <http://127.0.0.1:3000>，API 文档 <http://127.0.0.1:18765/docs>。只监听 loopback，不要暴露到公网。执行策略阻止脚本时可逐行运行脚本内命令，无需修改全局策略。

先粘贴 [原创示例故事](examples/story.md) 编辑资产，无需运行模型。确认已有服务、模型与工作流匹配后，可显式启用生产：

```powershell
.\scripts\stop.ps1
.\scripts\start.ps1 -EnableGeneration
```

这不会安装、下载或启动 Ollama/ComfyUI。再次不带参数启动恢复信息模式。停止工作台不会停止用户模型服务。

## 模型和字体

在“本地连接”中设置本机地址及已有文本模型。内置工作流是配置示例，模型文件名必须匹配用户安装；也可导入经节点审查的 API 工作流。这不是通用模型安装器。

画风引擎从数据目录的 `style-engine-roots.json` 读取已有模型根目录数组，例如 `["D:/MyComfyUI/models"]`。只登记目录，不复制权重或修改 ComfyUI 配置。兼容初检不是实际加载、画风验证或商业授权。

中文排版使用本机字体，或在界面明确下载可选字体。也可设置 `STUDIO_FONT_ROOT` 指向包含 `Noto Sans SC.ttf` 的目录。不会安装系统字体。PDF 导出需要本机 Microsoft Edge，可编辑原稿与 PDF 成品分别保存。

## 备份和恢复

目前迁移单位是**整个工作区**，不是单项目合并。备份含私人故事、资产及数据库，不要提交到 GitHub；不含模型、系统字体、环境文件、模型根目录配置及导出缓存。

```powershell
.\scripts\stop.ps1
.\.venv\Scripts\python.exe -m services.api.workspace_transfer export data work/my-backup.comicstudio
.\.venv\Scripts\python.exe -m services.api.workspace_transfer restore work/my-backup.comicstudio work/restored-data
$env:STUDIO_DATA=(Resolve-Path work/restored-data).Path
.\scripts\start.ps1
```

恢复目标必须为空，校验路径、大小、SHA256 和 SQLite 完整性后才提交。恢复后生产停用、待执行任务暂停；检查本机模型路径和字体后再显式启用。不会覆盖旧数据，请保留独立原备份。

## 开发与验证

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm run build
.\scripts\doctor.ps1
```

测试使用隔离临时数据库和标注的合成图片，不连接或加载模型。公开 CI 运行 CPU/API 测试、构建和发布内容检查。私人校准图、生成图片和本机实验脚本不随源码发布。

参见 [发布状态](docs/public/STATUS.md)、[贡献指南](CONTRIBUTING.md)、[安全说明](SECURITY.md)、[第三方声明](THIRD_PARTY_NOTICES.md)、[更新记录](CHANGELOG.md)。
