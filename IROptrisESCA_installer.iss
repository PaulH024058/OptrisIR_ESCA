[Setup]
AppName=Optris IR ESCA
AppVersion=1.0.0
DefaultDirName={autopf}\Optris_IR_ESCA
DefaultGroupName=Optris_IR_ESCA
DisableProgramGroupPage=yes
OutputDir=installer
OutputBaseFilename=Optris_IR_ESCA_setup
SetupIconFile=icon.ico
Compression=lzma
SolidCompression=yes
WizardStyle=modern

; Default is “admin”, but user can choose “current user only”
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog


[Files]
; Whole one-folder build (exe + all DLLs + sdk\, flat, no _internal) in one go.
; The app itself seeds a per-user, writable copy into %APPDATA% on first run
; (see ensure_sdk_in_appdata() in main.py) -- generic.xml must stay writable
; at runtime (camera selection) and neither {app} (Program Files in an
; "install for all users" run) nor ProgramData are reliably writable by a
; non-admin user, so there is no separate pre-seed step here anymore.
Source: "dist\OptrisIR_ESCA\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs
[Icons]
Name: "{group}\OptrisIR_ESCA"; Filename: "{app}\OptrisIR_ESCA.exe"
Name: "{commondesktop}\OptrisIR_ESCA"; Filename: "{app}\OptrisIR_ESCA.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; GroupDescription: "Additional icons:"

[Run]
Filename: "{app}\OptrisIR_ESCA.exe"; Description: "Launch OptrisIR_ESCA"; Flags: nowait postinstall skipifsilent
