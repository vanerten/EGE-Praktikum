#ifndef ReleaseVersion
  #error ReleaseVersion is required
#endif
#ifndef PayloadDir
  #error PayloadDir is required
#endif

[Setup]
AppId=EGE-Praktikum
AppName=ЕГЭ-Практикум
AppVersion={#ReleaseVersion}
DefaultDirName={localappdata}\Programs\EGE-Praktikum
DefaultGroupName=ЕГЭ-Практикум
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
AppMutex=EGE-Praktikum-Installed
CloseApplications=no
RestartApplications=no
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
OutputBaseFilename=EGE-Praktikum-{#ReleaseVersion}-Setup-x64
UninstallDisplayName=ЕГЭ-Практикум
SetupIconFile={#PayloadDir}\ege-praktikum.ico
UninstallDisplayIcon={app}\ege-praktikum.ico

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; Flags: unchecked

[Files]
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ЕГЭ-Практикум"; Filename: "{app}\installed_start.bat"; WorkingDir: "{app}"; IconFilename: "{app}\ege-praktikum.ico"
Name: "{app}\Запустить ЕГЭ-Практикум"; Filename: "{app}\installed_start.bat"; WorkingDir: "{app}"; IconFilename: "{app}\ege-praktikum.ico"
Name: "{group}\Настроить сеть"; Filename: "{app}\installed_network.bat"; WorkingDir: "{app}"
Name: "{group}\Руководство учителя"; Filename: "{app}\TEACHER_GUIDE.txt"
Name: "{app}\Удалить ЕГЭ-Практикум"; Filename: "{uninstallexe}"; WorkingDir: "{app}"
Name: "{group}\Удалить ЕГЭ-Практикум"; Filename: "{uninstallexe}"; WorkingDir: "{app}"
Name: "{autodesktop}\ЕГЭ-Практикум"; Filename: "{app}\installed_start.bat"; WorkingDir: "{app}"; IconFilename: "{app}\ege-praktikum.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\installed_start.bat"; WorkingDir: "{app}"; Description: "Запустить ЕГЭ-Практикум"; Flags: postinstall shellexec nowait skipifsilent

[Code]
var
  ProfilePage: TInputQueryWizardPage;

function SetEnvironmentVariable(Name, Value: String): Boolean;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall';

function ExistingCabinet: Boolean;
begin
  Result := FileExists(ExpandConstant('{localappdata}\EGE-Praktikum\data\exam.db'));
end;

procedure InitializeWizard;
begin
  ProfilePage := CreateInputQueryPage(wpSelectTasks, 'Профиль учителя',
    'Создайте данные для входа в панель учителя.',
    'Придумайте логин и пароль. Вы будете использовать их при входе в ЕГЭ-Практикум.');
  ProfilePage.Add('Логин без пробелов:', False);
  ProfilePage.Add('Пароль (от 8 символов):', True);
  ProfilePage.Add('Повторите пароль:', True);
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = ProfilePage.ID) and ExistingCabinet;
end;

function ProfileError: String;
var
  Login: String;
  I: Integer;
begin
  Login := Trim(ProfilePage.Values[0]);
  Result := 'Введите логин до 100 символов без пробелов.';
  if (Length(Login) < 1) or (Length(Login) > 100) then Exit;
  for I := 1 to Length(Login) do
    if Login[I] <= ' ' then Exit;
  if (Length(ProfilePage.Values[1]) < 8) or (Length(ProfilePage.Values[1]) > 200) or
     (Trim(ProfilePage.Values[1]) = '') then
    Result := 'Введите пароль длиной от 8 до 200 символов.'
  else if ProfilePage.Values[1] <> ProfilePage.Values[2] then
    Result := 'Пароли не совпадают.'
  else
    Result := '';
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  ErrorText: String;
begin
  Result := True;
  if CurPageID <> ProfilePage.ID then Exit;
  ErrorText := ProfileError;
  Result := ErrorText = '';
  if not Result then MsgBox(ErrorText, mbError, MB_OK);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if ExistingCabinet then Exit;
  if WizardSilent then
    Result := 'Для первой установки запустите установщик с обычным окном и создайте профиль учителя.'
  else
    Result := ProfileError;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ExitCode: Integer;
  Created: Boolean;
begin
  if (CurStep <> ssPostInstall) or ExistingCabinet then Exit;
  Created := False;
  try
    if SetEnvironmentVariable('EGE_SETUP_LOGIN', Trim(ProfilePage.Values[0])) and
       SetEnvironmentVariable('EGE_SETUP_PASSWORD', ProfilePage.Values[1]) then
      if Exec(ExpandConstant('{app}\runtime\python.exe'),
              '-B installed_launcher.py --setup-profile',
              ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ExitCode) then
        Created := ExitCode = 0;
  finally
    SetEnvironmentVariable('EGE_SETUP_LOGIN', '');
    SetEnvironmentVariable('EGE_SETUP_PASSWORD', '');
    ProfilePage.Values[1] := '';
    ProfilePage.Values[2] := '';
  end;
  if not Created then
    RaiseException('Не удалось создать профиль учителя. Проверьте права на папку данных и повторите установку.');
end;
