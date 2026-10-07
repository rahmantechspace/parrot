; Inno Setup script: per-user install (no admin needed), Start menu entry, optional start at login.
; Built by scripts/build.py:  iscc /DAppVersion=2.0.0 packaging\windows\installer.iss
#ifndef AppVersion
  #define AppVersion "2.0.0"
#endif

[Setup]
AppId={{6F3C2B1E-9D7A-4F5B-A2C4-PARROT000002}
AppName=Parrot
AppVersion={#AppVersion}
AppPublisher=Rahman
MinVersion=10.0.17763
DefaultDirName={localappdata}\Programs\Parrot
DefaultGroupName=Parrot
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=Parrot-Setup-{#AppVersion}
SetupIconFile=..\parrot.ico
UninstallDisplayIcon={app}\Parrot.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
CloseApplications=force

[Files]
Source: "..\..\dist\Parrot\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Parrot"; Filename: "{app}\Parrot.exe"
Name: "{autodesktop}\Parrot"; Filename: "{app}\Parrot.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "autostart"; Description: "Start Parrot when I sign in"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Parrot"; \
  ValueData: """{app}\Parrot.exe"" --background"; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\Parrot.exe"; Description: "Start Parrot"; Flags: nowait postinstall skipifsilent
