; AI Video Studio - Windows installer (Inno Setup 6)
;
; Build after PyInstaller (packaging\build_windows.ps1 does both):
;   ISCC.exe /DAppVersion=1.0.0 packaging\windows\AIVideoStudio.iss
;
; Output: dist\AIVideoStudio-Setup-<version>-x64.exe
; Per-user install by default (no UAC); "Install for all users" offered in a dialog.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "AI Video Studio"
#define AppExeName "AIVideoStudio.exe"
#define AppPublisher "AI Video Studio"
#define AppURL "https://github.com/moeun-samet/AIVideoStudio"
#define AppDataFolder "AIVideoStudio"
#define SourceDir "..\..\dist\AIVideoStudio"
; Written by packaging\make_notices.py (build_windows.ps1 runs it before PyInstaller)
#define LicensesDir "..\..\build\licenses"

[Setup]
; NEVER change AppId: Windows uses it to recognise upgrades and the uninstall entry.
AppId={{5B0628FE-47DC-47FC-8C9A-FB33E28924A0}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoCopyright=Copyright (c) 2026 Ron Raksmey
AppCopyright=Copyright (c) 2026 Ron Raksmey
; Shown on the licence page of the wizard
LicenseFile=..\..\LICENSE
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile=..\..\assets\icons\app.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
CloseApplications=yes
RestartApplications=no
Compression=lzma2/max
SolidCompression=yes
OutputDir=..\..\dist
OutputBaseFilename=AIVideoStudio-Setup-{#AppVersion}-x64

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Upgrades: clear the previous PyInstaller runtime so removed libraries don't linger.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licenses"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Licences next to the program, where users can find them (the app also reads its own copy)
Source: "{#LicensesDir}\*"; DestDir: "{app}\licenses"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{autoprograms}\{#AppName} Third-party licences"; Filename: "{app}\licenses\THIRD_PARTY_NOTICES.txt"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(AppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
// User data (settings, API keys, voices, projects, logs, cache) lives in
// %LOCALAPPDATA%\AIVideoStudio, never in {app}. Keep it unless the user asks.
// Output videos live in the user's Videos folder and are never touched.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\{#AppDataFolder}');
    if (not UninstallSilent) and DirExists(DataDir) then
    begin
      if MsgBox('Also delete your settings, API keys, voice samples and project history?' + #13#10 +
                'តើចង់លុបការកំណត់ API Key សំឡេងគំរូ និងប្រវត្តិគម្រោងផងដែរឬទេ?' + #13#10#13#10 +
                DataDir + #13#10#13#10 +
                'Your exported videos are not affected.',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
    end;
  end;
end;
