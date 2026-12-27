; Inno Setup 6 Installer Script for FRIDAY — Personal AI Assistant
; Publisher: DIMISI TECHNOLOGIES PVT LTD
; Build prerequisites:
;   1) Build dist\FRIDAY\FRIDAY.exe via PyInstaller:
;        .\.venv\Scripts\pyinstaller.exe --noconfirm FRIDAY.spec
;   2) Compile this script with Inno Setup 6 (ISCC.exe):
;        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\FridayInstaller.iss

#define MyAppName "F.R.I.D.A.Y."
#define MyAppDisplayName "FRIDAY — Personal AI Assistant"
#define MyAppVersion "2.0.0"
#define MyAppPublisher "DIMISI TECHNOLOGIES PVT LTD"
#define MyAppExeName "FRIDAY.exe"

[Setup]
AppId={{8D4F9B3A-6E12-4C7A-9F5E-2B31D7C04A11}
AppName={#MyAppDisplayName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\DIMISI\FRIDAY
DefaultGroupName={#MyAppDisplayName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=output
OutputBaseFilename=FRIDAY-Setup-{#MyAppVersion}
SetupIconFile=..\config\friday.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut (launches full screen)"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start FRIDAY quietly in the system tray at Windows &sign-in"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\dist\FRIDAY\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\config\friday.ico"; DestDir: "{app}\config"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppDisplayName}"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--fullscreen"; IconFilename: "{app}\config\friday.ico"; WorkingDir: "{app}"
Name: "{group}\FRIDAY Settings (Launch & Voice Wake)"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--settings"; IconFilename: "{app}\config\friday.ico"; WorkingDir: "{app}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\FRIDAY"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--fullscreen"; IconFilename: "{app}\config\friday.ico"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "FRIDAY_DIMISI_Assistant"; ValueData: """{app}\{#MyAppExeName}"" --background"; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--fullscreen"; Description: "Launch {#MyAppName} now"; Flags: nowait postinstall skipifsilent
