; R Control v3.6 — Professional Customer Windows Installer (Inno Setup 6)
; Bundles R Control.exe + Built-In AirPlay Receiver + Gold R Icon + Control Panel Uninstaller
; Zero command prompts, zero manual path setup.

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
Source: "dist\R Control.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "r_control.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "airplay\*"; DestDir: "{app}\airplay"; Flags: ignoreversion recursesubdirs createallsubdirs skipifsourcedoesntexist

[Icons]
Name: "{autoprograms}\R Control"; Filename: "{app}\R Control.exe"; IconFilename: "{app}\r_control.ico"
Name: "{autodesktop}\R Control"; Filename: "{app}\R Control.exe"; IconFilename: "{app}\r_control.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "RControl"; ValueData: """{app}\R Control.exe"""; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\R Control.exe"; Description: "Launch R Control"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "taskkill"; Parameters: "/F /IM ""R Control.exe"""; Flags: runhidden; RunOnceId: "KillRControl"
Filename: "taskkill"; Parameters: "/F /IM ""AirPlayServer.exe"""; Flags: runhidden; RunOnceId: "KillAirPlay"

[UninstallDelete]
Type: filesandordirs; Name: "{userappdata}\RControl"
Type: filesandordirs; Name: "{app}\airplay"
