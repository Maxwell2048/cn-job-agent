; 国内求职 Agent: Windows installer (Inno Setup 6).
; installer\build.ps1 assembles build\app (program, Python runtime, PostgreSQL + pgvector,
; embedding model, CNJobAgent.exe) and compiles this script:
;   ISCC /DAppVersion=1.1.0 /DSrc=..\build\app installer\cn-job-agent.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef Src
  #define Src "..\build\app"
#endif
#define AppName "国内求职 Agent"
#define AppExe "CNJobAgent.exe"
#define AppUserModelId "Maxwell2048.CNJobAgent"

[Setup]
AppId={{8F3C2A51-6D4E-4B7A-9C1E-2B5D7F0A3E64}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Maxwell2048
AppPublisherURL=https://github.com/Maxwell2048/cn-job-agent
AppSupportURL=https://github.com/Maxwell2048/cn-job-agent/issues
AppUpdatesURL=https://github.com/Maxwell2048/cn-job-agent/releases
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
; Per-user install in %LOCALAPPDATA%\Programs: no administrator prompt, and the program can keep
; its database and settings next to itself.
PrivilegesRequired=lowest
DefaultDirName={autopf}\CNJobAgent
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
UsePreviousAppDir=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
WizardStyle=modern
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=cn-job-agent-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=4
; The desktop app holds this mutex: setup and uninstall ask to close it first.
AppMutex=CNJobAgentDesktopApp
CloseApplications=yes
RestartApplications=no
SetupLogging=yes

[Languages]
Name: "chs"; MessagesFile: "ChineseSimplified.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
chs.InitStatus=正在初始化内置数据库（第一次约 1 分钟）……
en.InitStatus=Setting up the built-in database (about a minute the first time)...
chs.InitFailed=内置数据库初始化没有完成。程序第一次启动时会自动重试。%n%n详细信息见：%n%1
en.InitFailed=The built-in database could not be set up yet; the program retries when it starts.%n%nDetails:%n%1
chs.ExperiencesFolder=经历库文件夹
en.ExperiencesFolder=Experiences folder
chs.KeepData=是否同时删除你的数据？%n%n包括：岗位和匹配结果数据库、经历库、设置和 API key、生成的简历。%n%n选「否」会保留它们，重新安装后继续使用。
en.KeepData=Also delete your data?%n%nThis includes the database of postings and matches, your experiences, settings and API keys, and generated resumes.%n%nChoose No to keep them for a later install.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Replace the program on upgrade so no stale packages remain. User data is never touched:
; pgdata\, .env, state\, experiences\ and outputs\ are not listed here.
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\src"
Type: filesandordirs; Name: "{app}\frontend"
Type: filesandordirs; Name: "{app}\vendor"
Type: filesandordirs; Name: "{app}\migrations"

[Files]
Source: "{#Src}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
Name: "{app}\experiences"
Name: "{app}\state"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "{#AppUserModelId}"
Name: "{group}\{cm:ExperiencesFolder}"; Filename: "{app}\experiences"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "{#AppUserModelId}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\runtime\cn-agent.cmd"; Parameters: "bundle stop"; WorkingDir: "{app}"; Flags: runhidden waituntilterminated; RunOnceId: "StopDatabase"

[UninstallDelete]
; Files the program created inside its own folders (bytecode caches, the app window's profile).
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\src"
Type: filesandordirs; Name: "{app}\state\window"

[Code]
procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    WizardForm.StatusLabel.Caption := CustomMessage('InitStatus');
    WizardForm.ProgressGauge.Style := npbstMarquee;
    try
      if not Exec(ExpandConstant('{app}\runtime\cn-agent.cmd'), 'bundle init', ExpandConstant('{app}'),
                  SW_HIDE, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
      begin
        Log(Format('bundle init failed: exit code %d', [ResultCode]));
        SuppressibleMsgBox(FmtMessage(CustomMessage('InitFailed'), [ExpandConstant('{app}\state\install.log')]),
                           mbInformation, MB_OK, IDOK);
      end;
      { The program starts the database itself; nothing keeps running after setup. }
      Exec(ExpandConstant('{app}\runtime\cn-agent.cmd'), 'bundle stop', ExpandConstant('{app}'),
           SW_HIDE, ewWaitUntilTerminated, ResultCode);
    finally
      WizardForm.ProgressGauge.Style := npbstNormal;
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  App: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    App := ExpandConstant('{app}');
    if (not UninstallSilent) and
       (MsgBox(CustomMessage('KeepData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES) then
      DelTree(App, True, True, True);
  end;
end;
