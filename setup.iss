; AI智能助手 Inno Setup 安装脚本
; 版本 V2.0

[Setup]
; 基础应用信息
AppName=AI智能助手
AppVersion=2.0
AppPublisher=AI智能助手开发团队
AppPublisherURL=https://gitee.com/chen-bohan3000/ai-gzt
AppSupportURL=https://gitee.com/chen-bohan3000/ai-gzt
AppUpdatesURL=https://gitee.com/chen-bohan3000/ai-gzt

; 安装配置
DefaultDirName={localappdata}\Programs\AI_GZT
DefaultGroupName=AI_GZT
DisableProgramGroupPage=yes
OutputDir=dist
OutputBaseFilename=AI_GZT_Setup_V2.0
SetupIconFile=app_icon.ico
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern

; 权限与架构
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

; 卸载配置
UninstallDisplayIcon={app}\AI_GZT.exe
UninstallDisplayName=AI智能助手 V2.0
CloseApplications=yes
CloseApplicationsFilter=AI_GZT.exe

; 许可协议配置（安装向导显示第三方开源声明）
LicenseFile=THIRD_PARTY_LICENSES.md

[Languages]
Name: "chinesesimplified"; MessagesFile: "Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加图标:"; Flags: checkedonce
Name: "startupicon"; Description: "开机自动启动AI_GZT"; GroupDescription: "启动选项:"; Flags: unchecked

[InstallDelete]
; 【FIX-ASSETS-STALE-001】升级时清掉旧版前端 assets：Inno 覆盖安装不删旧文件，历次构建残留会
; 堆在安装目录（实测 1895 个文件里只有 77 个是本次入口可达的）。先整目录删，随后 [Files] 会按新包重铺。
Type: filesandordirs; Name: "{app}\_internal\AI-GZT-v2\dist\assets"

[Files]
; 打包所有绿色版文件
Source: "dist\AI_GZT\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; 【FIX-PLUGIN-ISSDIR-001】内置插件同时装到 exe 同级 {app}\plugins（程序读取的用户插件目录）
;   目的:升级时新版内置插件直接覆盖旧版，无需靠程序内迁移比较版本。
;   与中间 dist\AI_GZT\* 规则不冲突:那条已不再落 _internal\plugins（打包已移除 plugins），本条是唯一的内置插件来源，落 {app}\plugins。
;   【FIX-PLUGIN-SINGLE-001】打包已不再把 plugins 放进 _internal（build.py/build_nodeps.py 的 data_dirs 移除），
;   本规则改为直接从项目根 plugins 铺到 {app}\plugins（Source 相对路径以本 iss 所在目录为基准）。
;   代价（已知并接受）:同名用户插件会被内置版覆盖；用户手改的内置插件文件升级后还原（配置在 user_config.json，不受影响）。
Source: "plugins\*"; DestDir: "{app}\plugins"; Flags: ignoreversion recursesubdirs createallsubdirs
; 第三方开源许可证文件（强制打包到程序根目录，合规要求）
Source: "THIRD_PARTY_LICENSES.md"; DestDir: "{app}"; Flags: ignoreversion
; 项目自身 Apache 2.0 许可证（二次分发须保留版权声明与 LICENSE，合规要求）
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion
; 语音识别 VAD 端点检测模型（212,860 字节 ≈ 0.2MB，随安装包内置，避免国内用户从 GitHub 下载失败）
; 严格只打 VAD 单文件；主模型 model.int8.onnx（228MB）与 tokens.txt 仍由用户在配置页按需下载
Source: "models\asr\sensevoice-small\silero_vad.int8.onnx"; DestDir: "{app}\models\asr\sensevoice-small"; Flags: ignoreversion


[Icons]
; 开始菜单快捷方式（自动使用exe内嵌图标，无需外部ico文件）
Name: "{group}\AI_GZT"; Filename: "{app}\AI_GZT.exe"
Name: "{group}\使用说明"; Filename: "{app}\AI_GZT_User_Guide.md"
Name: "{group}\卸载AI_GZT"; Filename: "{uninstallexe}"
; 桌面快捷方式
Name: "{autodesktop}\AI_GZT"; Filename: "{app}\AI_GZT.exe"; Tasks: desktopicon
; 开机自启快捷方式
Name: "{userstartup}\AI_GZT"; Filename: "{app}\AI_GZT.exe"; Tasks: startupicon

[Run]
; 安装完成后可选操作（显式指定工作目录避免路径异常，全版本兼容无特殊标志）
Filename: "{app}\AI_GZT.exe"; Parameters: "--prompts-sync"; Description: "同步新版提示词（保留 API Key，可选）"; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent
Filename: "{app}\AI_GZT.exe"; Description: "立即启动AI_GZT"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent
Filename: "explorer.exe"; Parameters: """{app}\AI_GZT_User_Guide.md"""; Description: "打开使用说明文档"; Flags: nowait postinstall skipifsilent unchecked