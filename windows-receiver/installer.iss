; R Control v3.6 — Professional Customer Windows Installer (Inno Setup 6, PyInstaller --onedir)
; Zero _MEI temp DLL errors, 5x faster startup, built-in AirPlay, silent auto-updates.

#ifndef MyAppVersion
  #define MyAppVersion "3.6.0"
#endif

[Setup]
AppId={{8C9E5A31-6D2B-4E1C-9B41-72A6F8C2RCTL}
AppName=R Control
AppVersion={#MyAppVersion}
AppPublisher=Rushi Idariya
AppPublisherURL=https://github.com/rushiidariya/pcremote-pro
AppSupportURL=https://github.com/rushiidariya/pcremote-pro
DefaultDirName={localappdata}\Programs\R Control
DefaultGroupName=R Control
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=R-Control-Setup
SetupIconFile=r_control.ico
UninstallDisplayIcon={app}\r_control.ico
UninstallDisplayName=R Control
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Additional icons:"; Flags: checkedonce
Name: "startup"; Description: "Start R Control automatically when Windows starts"; GroupDescription: "Startup:"; Flags: checkedonce

[Files]
Source: "dist\R Control\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "r_control.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "airplay\*"; DestDir: "{app}\airplay"; Flags: ignoreversion recursesubdirs createallsubdirs skipifsourcedoesntexist

[Icons]
Name: "{autoprograms}\R Control"; Filename: "{app}\R Control.exe"; IconFilename: "{app}\r_control.ico"
Name: "{autodesktop}\R Control"; Filename: "{app}\R Control.exe"; IconFilename: "{app}\r_control.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "RControl"; ValueData: """{app}\R Control.exe"""; Flags: uninsdeletevalue; Tasks: startup
; R Drop Share: Explorer right-click "Send with R" (per-user, removed on uninstall)
Root: HKCU; Subkey: "Software\Classes\*\shell\RDropShare"; ValueType: string; ValueName: ""; ValueData: "Send with R"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\*\shell\RDropShare"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\r_control.ico,0"
Root: HKCU; Subkey: "Software\Classes\*\shell\RDropShare\command"; ValueType: string; ValueName: ""; ValueData: """{app}\R Control.exe"" --share ""%1"""
Root: HKCU; Subkey: "Software\Classes\Directory\shell\RDropShare"; ValueType: string; ValueName: ""; ValueData: "Send with R"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Directory\shell\RDropShare"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\r_control.ico,0"
Root: HKCU; Subkey: "Software\Classes\Directory\shell\RDropShare\command"; ValueType: string; ValueName: ""; ValueData: """{app}\R Control.exe"" --share ""%1"""

[Run]
Filename: "{app}\R Control.exe"; Description: "Launch R Control"; Flags: nowait postinstall

[UninstallRun]
Filename: "taskkill"; Parameters: "/F /IM ""R Control.exe"""; Flags: runhidden; RunOnceId: "KillRControl"
Filename: "taskkill"; Parameters: "/F /IM ""AirPlayServer.exe"""; Flags: runhidden; RunOnceId: "KillAirPlay"

[UninstallDelete]
Type: filesandordirs; Name: "{userappdata}\RControl"
Type: filesandordirs; Name: "{app}\airplay"
