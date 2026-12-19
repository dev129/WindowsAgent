; Rovy installer (Inno Setup 6). Per-user, no admin, fixed folder %LOCALAPPDATA%\Programs\Rovy.
; Build: ISCC /DSrcDir=<unzipped Rovy portable folder> /DAppVer=0.6.0 /DOutDir=<out> build\rovy.iss
; The AppId never changes: winget finds the installed version by it (ProductCode = AppId + "_is1").
#ifndef AppVer
  #error Pass /DAppVer=x.y.z
#endif
#ifndef SrcDir
  #error Pass /DSrcDir=<portable folder>
#endif
#ifndef OutDir
  #define OutDir "out"
#endif

[Setup]
AppId={{A2176810-681A-4760-BFA5-7280AF1347B0}
AppName=Rovy
AppVersion={#AppVer}
AppVerName=Rovy {#AppVer}
AppPublisher=dev129
AppPublisherURL=https://github.com/dev129/WindowsAgent
AppSupportURL=https://github.com/dev129/WindowsAgent
DefaultDirName={localappdata}\Programs\Rovy
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=
OutputDir={#OutDir}
OutputBaseFilename=Rovy-{#AppVer}-setup
Compression=lzma2/max
SolidCompression=yes
SetupIconFile={#SrcDir}\app\windowsagent\assets\icon.ico
UninstallDisplayIcon={app}\app\windowsagent\assets\icon.ico
UninstallDisplayName=Rovy
CloseApplications=force
RestartApplications=no
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
VersionInfoVersion={#AppVer}
VersionInfoProductName=Rovy

[InstallDelete]
; a new version brings a whole new app package; settings live in %APPDATA%\Rovy and stay
Type: filesandordirs; Name: "{app}\app\windowsagent"

[Files]
Source: "{#SrcDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\Rovy"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\run.pyw"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\windowsagent\assets\icon.ico"; Comment: "Hinglish voice assistant that works your laptop"

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\app\run.pyw"""; WorkingDir: "{app}\app"; Description: "Rovy abhi start karo"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/c reg delete HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v Rovy /f"; Flags: runhidden; RunOnceId: "RovyAutostart"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
