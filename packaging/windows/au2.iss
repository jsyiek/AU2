; Inno Setup script for the AU2 Windows installer.
; Built by the release workflow:
;     iscc /DAppVersion=1.2.3 /DSourceDir=<path to dist\au2> /O<output dir> packaging\windows\au2.iss
;
; Installs per-user by default (no admin prompt), with an option to install for all users.
; Upgrades install in place (same AppId); uninstalling never touches the AU2 database,
; which lives in %USERPROFILE%\database.

#ifndef AppVersion
  #error AppVersion must be defined, e.g. /DAppVersion=1.2.3
#endif
#ifndef SourceDir
  #define SourceDir "..\..\dist\au2"
#endif

#define AppName "Auto-Umpire 2"
#define AppShortName "AU2"
#define AppExeName "au2.exe"
#define AppPublisher "Cambridge Assassins' Guild"
#define AppURL "https://github.com/jsyiek/AU2"

[Setup]
; NEVER change AppId: it is how Windows recognises upgrades of an existing install.
AppId={{9EC44FBC-7F03-4495-B78A-717A9C1CFC25}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
DefaultDirName={autopf}\{#AppShortName}
DefaultGroupName={#AppShortName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=AU2-{#AppVersion}-windows-x64-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
#ifexist "..\au2.ico"
SetupIconFile=..\au2.ico
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Remove the previous version's bundled libraries so stale files never linger after an upgrade.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppShortName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{%USERPROFILE}"; Comment: "Run {#AppName}"
Name: "{autodesktop}\{#AppShortName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{%USERPROFILE}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#AppShortName}}"; WorkingDir: "{%USERPROFILE}"; Flags: nowait postinstall skipifsilent
