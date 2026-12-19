; Instalador do NKQC Level para Windows (Inno Setup).
; Gere o executável antes:  pyinstaller --windowed --name "NKQC Level" --icon "assets\icon.ico" --add-data "data;data" --add-data "assets;assets" NKQCLevel.pyw
; Depois compile:           iscc scripts\nkqc-level.iss

#define MyAppName "NKQC Level"
#define MyAppVersion "1.8.3"
#define MyAppUserModelId "nbrkoala.NKQCLevel"
#define MyAppPublisher "Neuber Koala"
#define MyAppURL "https://github.com/nbrkoala/nkqc-level"
#define MyAppExeName "NKQC Level.exe"

[Setup]
AppId={{8E1C0B52-6A4F-4C2E-9F3B-7D1A5E9C2B10}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
SetupIconFile=..\assets\icon.ico
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=NKQC-Level-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Ao atualizar por cima de uma versão antiga, apaga o pacote antigo inteiro
; (incluindo metadados de versões anteriores do qc-mcp) antes de copiar o novo.
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\{#MyAppExeName}"

[Files]
Source: "..\dist\NKQC Level\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; AppUserModelID: "{#MyAppUserModelId}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; AppUserModelID: "{#MyAppUserModelId}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
