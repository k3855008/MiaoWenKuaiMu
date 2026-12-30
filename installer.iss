; ---------------------------------------------------------------
; 妙文快幕 (MiaoWenKuaiMu) Windows 安装包脚本
; 编译: "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer.iss
; 前置: 先执行 PyInstaller 生成 dist\MiaoWenKuaiMu\
;
; 许可说明: 本软件基于开源项目 VideoCaptioner (GPL-3.0, by Weifeng)
; 修改而来，依 GPL-3.0 分发，须保留 LICENSE 与上游声明。
; ---------------------------------------------------------------

#define MyAppName      "妙文快幕"
#define MyAppNameEn    "MiaoWenKuaiMu"
#define MyAppVersion   "1.4.2"
#define MyAppPublisher "妙文快幕"
#define MyAppURL       "https://github.com/k3855008/MiaoWenKuaiMu"
#define MyAppExeName   "MiaoWenKuaiMu.exe"

[Setup]
; 唯一标识，升级安装时用于识别同一程序
AppId={{8F2C1A4E-7B3D-4E9F-A1C2-1234567890AB}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppNameEn}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=LICENSE
OutputDir=installer_output
OutputBaseFilename={#MyAppNameEn}-Setup-{#MyAppVersion}
SetupIconFile=resource\assets\logo.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; 64 位安装
ArchitecturesInstallIn64BitMode=x64compatible
; 允许用户选择"仅当前用户"或"所有用户"安装
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
; 卸载时保留用户配置(AppData)，只删程序文件
CloseApplications=yes
RestartApplications=no

[Languages]
; 中文界面：把官方 ChineseSimplified.isl 放到 Inno Setup 6\Languages\ 后，取消下一行注释即可启用
; Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; 打包 PyInstaller onedir 的整个输出目录（含 _internal 与 exe）
Source: "dist\{#MyAppNameEn}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; GPL-3.0 合规：把完整许可文本随附到安装目录
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion
; GPL-3.0 合规：上游署名 + 修改声明 + 授权模块源码索取方式
Source: "NOTICE.md"; DestDir: "{app}"; Flags: ignoreversion
; 注意：不删除用户在 AppData 下的配置/模型，卸载只清理安装目录

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 卸载时一并删除安装目录内可能生成的临时/日志目录（不含 AppData 用户数据）
Type: filesandordirs; Name: "{app}\work-dir"
Type: filesandordirs; Name: "{app}\AppData"
