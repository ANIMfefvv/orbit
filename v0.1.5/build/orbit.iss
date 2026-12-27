; Orbit 轨道 v0.1.5 · Inno Setup 6 安装包脚本（普通用户权限即可安装到当前用户目录）
; 编译：ISCC.exe build\orbit.iss  （需先运行 build\build_windows.ps1 生成 build\dist\Orbit）

#define AppName "Orbit 轨道"
#define AppExe "Orbit.exe"
#define AppVersion "0.1.5"
#define AppPublisher "ANIM"
#define AppURL "https://github.com/ANIMfefvv/orbit"

[Setup]
AppId={{7B1E5C2A-4F3D-4E8B-9A61-0D2C7E5F9A10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL={#AppURL}/releases
VersionInfoVersion=0.1.5.0
VersionInfoDescription=Orbit 轨道 安装程序
VersionInfoCompany={#AppPublisher}
VersionInfoCopyright=Copyright (C) 2026 ANIM · GPL-3.0
DefaultDirName={autopf}\Orbit
DefaultGroupName=Orbit 轨道
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist-installer
OutputBaseFilename=Orbit-Setup-{#AppVersion}-x64
SetupIconFile=..\orbit\assets\icons\orbit.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0
DisableWelcomePage=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut / 创建桌面快捷方式"; GroupDescription: "Additional icons / 附加任务:"; Flags: checkedonce

[Files]
Source: "dist\Orbit\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\Uninstall Orbit / 卸载 Orbit"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch Orbit / 立即启动 Orbit"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\{#AppExe}"

[Code]
// 卸载前先结束 Orbit 进程，避免文件被占用（卸载程序不会自动启动 Orbit）
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ResultCode: Integer;
begin
  if CurUninstallStep = usUninstall then
  begin
    Exec('taskkill.exe', '/IM Orbit.exe /F /T', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Sleep(800);
  end;
end;