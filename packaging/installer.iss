; Inno Setup 6.3+：按用户安装，不需要管理员权限。由 packaging/build.py 调用。
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{7E1C0B5A-2C0F-4A57-9C55-0D5B1C3E9A41}
AppName=Agent Talk Viewer
AppVersion={#AppVersion}
AppPublisher=Godwolfs
AppPublisherURL=https://github.com/Godwolfs/agent-talk-viewer
DefaultDirName={autopf}\AgentTalkViewer
DefaultGroupName=Agent Talk Viewer
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=AgentTalkViewer-{#AppVersion}-Setup
SetupIconFile=..\src\agent_talk_viewer\ui\app.ico
UninstallDisplayIcon={app}\AgentTalkViewer.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
ShowLanguageDialog=auto

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
; 简体中文翻译不随 Inno Setup 主程序提供，这里只翻译本程序自己的文字
[CustomMessages]
en.NeedWebView=Microsoft Edge WebView2 Runtime was not found. Agent Talk Viewer needs it to show its window.%n未找到 WebView2 运行库，本程序需要它来显示窗口。%n%nhttps://developer.microsoft.com/microsoft-edge/webview2/

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; 升级时清掉旧版本的依赖文件
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\AgentTalkViewer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Agent Talk Viewer"; Filename: "{app}\AgentTalkViewer.exe"; AppUserModelID: "Godwolfs.AgentTalkViewer"
Name: "{autodesktop}\Agent Talk Viewer"; Filename: "{app}\AgentTalkViewer.exe"; AppUserModelID: "Godwolfs.AgentTalkViewer"; Tasks: desktopicon

[Run]
Filename: "{app}\AgentTalkViewer.exe"; Description: "{cm:LaunchProgram,Agent Talk Viewer}"; Flags: nowait postinstall skipifsilent

[Code]
const
  WebViewKey = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function HasWebView: Boolean;
var
  V: String;
begin
  Result := (RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\' + WebViewKey, 'pv', V)
    or RegQueryStringValue(HKLM, 'SOFTWARE\' + WebViewKey, 'pv', V)
    or RegQueryStringValue(HKCU, 'Software\' + WebViewKey, 'pv', V)) and (V <> '') and (V <> '0.0.0.0');
end;

function InitializeSetup: Boolean;
begin
  Result := True;
  if not HasWebView then
    SuppressibleMsgBox(CustomMessage('NeedWebView'), mbInformation, MB_OK, IDOK);
end;
