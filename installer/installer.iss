; Inno Setup Script for OBS Ultra Replay Buffer
; Download Inno Setup from: https://jrsoftware.org/isdl.php

#define MyAppName "OBS Ultra Replay Buffer"
#define MyAppVersion "2.0"
#define MyAppPublisher "OBS-Ultra-Replay-Buffer"
#define MyAppExeName "OBS-Ultra-Replay-Buffer.exe"
#define MyServiceExeName "OBS-Ultra-Replay-Buffer-Service.exe"

[Setup]
AppId={{A1B2C3D4-E5F6-7890-ABCD-EF1234567890}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\installer_output
OutputBaseFilename=OBS_Ultra_Replay_Buffer_Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64compatible
; Close a running copy of the app before replacing its files
CloseApplications=force
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "startupicon"; Description: "Run on Windows startup"; GroupDescription: "Startup:"; Flags: unchecked

[InstallDelete]
; Start each install/upgrade with fresh bundles so no stale files from an older version remain
Type: filesandordirs; Name: "{app}\_internal_gui"
Type: filesandordirs; Name: "{app}\_internal_service"

[Files]
Source: "..\dist\OBS-Ultra-Replay-Buffer.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\{#MyServiceExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\_internal_gui\*"; DestDir: "{app}\_internal_gui"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\dist\_internal_service\*"; DestDir: "{app}\_internal_service"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\dist\notification.wav"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\settings.example.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Start Menu shortcut (makes it searchable)
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
; Desktop shortcut (optional)
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
; Startup shortcut (optional): starts the background service at login, same as the app's
; "Run on Startup" checkbox (same shortcut name, so the checkbox shows it as ticked)
Name: "{userstartup}\OBS-Ultra-Replay-Buffer"; Filename: "{app}\{#MyServiceExeName}"; WorkingDir: "{app}"; Tasks: startupicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; Kill the service before uninstalling
Filename: "taskkill"; Parameters: "/F /IM {#MyServiceExeName}"; Flags: runhidden; RunOnceId: "KillService"
Filename: "taskkill"; Parameters: "/F /IM OBS-Ultra-Replay-Buffer.exe"; Flags: runhidden; RunOnceId: "KillGUI"

[UninstallDelete]
; Startup shortcut, also when it was made by the app's "Run on Startup" checkbox
Type: files; Name: "{userstartup}\OBS-Ultra-Replay-Buffer.lnk"
; Temp files used by the running service
Type: files; Name: "{%TEMP}\obs_toast.pid"
Type: files; Name: "{%TEMP}\obs_toast.lock"
Type: files; Name: "{%TEMP}\obs_toast.refresh"
; Settings and logs in %LOCALAPPDATA%\OBS-Ultra-Replay-Buffer are kept, so a reinstall keeps them

[Code]
// Stop the app before an upgrade replaces its files (CloseApplications can miss the
// background service, which has no window to close).
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#MyServiceExeName}', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#MyAppExeName}', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := '';
end;
