; Inno Setup 安装包脚本
; 编译前先执行 build_win.ps1 生成 dist\QuoteSystem
; 用 Inno Setup Compiler 打开本文件并 Build，产物在 installer\output

#define AppName "图纸智能报价系统"
#define AppVersion "1.1.4"
#define AppPublisher "wawabcct"
#define AppExe "QuoteSystem.exe"

[Setup]
AppId={{8F3A2C71-5B4E-4A9D-9C2E-7D1B6F0A3E51}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\QuoteSystem
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=output
OutputBaseFilename=报价系统安装包
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UninstallDisplayIcon={app}\{#AppExe}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"

[Files]
Source: "..\dist\QuoteSystem\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "portable.flag"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\卸载 {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "立即启动 {#AppName}"; Flags: nowait postinstall skipifsilent

; 说明：程序数据（config/data）保存在 %LOCALAPPDATA%\QuoteSystem，卸载不删除。
