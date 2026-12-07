; Inno Setup script - Windows installer for STEP Simplifier (Roany Romano)
; Build dist\STEPSimplifier first with packaging\build_windows.bat, then compile this file.
#define MyAppName "STEP Simplifier"
#define MyAppVersion "1.1.1"
#define MyAppPublisher "Roany Romano"
#define MyAppExeName "STEPSimplifier.exe"

[Setup]
AppId={{6E0B6C2A-7D1F-4C8E-9C1E-5F2B7A0D9E31}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
OutputDir=..\dist
OutputBaseFilename=STEPSimplifier-{#MyAppVersion}-setup-x64
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
LicenseFile=..\LICENSE

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "assoc"; Description: "Open .step / .stp / .ssproj files with {#MyAppName}"; Flags: unchecked

[Files]
Source: "..\dist\STEPSimplifier\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.ssproj"; ValueType: string; ValueName: ""; ValueData: "STEPSimplifier.Project"; Flags: uninsdeletevalue; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\STEPSimplifier.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: assoc

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent
