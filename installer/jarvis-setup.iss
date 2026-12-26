; Jarvis Setup — Inno Setup script (этап 11, .exe-визард как в главной ветке)
; Языки: русский (Russian.isl) + английский. Движок установки = наш install.py (Run), не переписан с нуля.
; Бинарник setup.exe НЕ коммитится в git — только этот .iss + install.py + templates.

#define AppName "Jarvis (RUS)"
#define AppVersion "11.0"
#define AppPublisher "Treyding"
#define AppExeName "jarvis.exe"

[Setup]
AppId={{JarvisRUS}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Jarvis
DefaultGroupName=Jarvis
PrivilegesRequired=lowest
OutputDir=installer\dist
OutputBaseFilename=jarvis-setup
SetupIconFile=installer\icon.ico
Compression=lzma2/Max
SolidCompression=yes
LanguageDetectionMethod=uilanguage
DisableProgramGroupPage=yes

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
; доп. инструменты — список из components.json референса (extras с размерами), описания по-русски
Name: "extras"; Description: "Дополнительные инструменты"; GroupDescription: "Компоненты:"
Name: "extras\uv"; Description: "uv (быстрая установка зависимостей, ~12 МБ)"; GroupDescription: "Доп. инструменты"; Flags: unchecked
Name: "extras\ffmpeg"; Description: "FFmpeg (аудио/голос, ~48 МБ)"; GroupDescription: "Доп. инструменты"; Flags: unchecked
Name: "extras\perl"; Description: "Strawberry Perl (языковые рантаймы, ~120 МБ)"; GroupDescription: "Доп. инструменты"; Flags: unchecked

[Components]
Name: "core"; Description: "Ядро Jarvis (скрипты, шаблоны конфигов)"; Types: full compact custom; Flags: fixed
Name: "extras"; Description: "Дополнительные инструменты (uv/ffmpeg/perl — размер из components.json)"; Types: full

[Files]
Source: "scripts\*"; DestDir: "{app}\scripts"; Flags: recursesubdirs ignoreversion
Source: "installer\install.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "installer\templates\*"; DestDir: "{app}\templates"; Flags: recursesubdirs ignoreversion
Source: "installer\components.json"; DestDir: "{app}"; Flags: ignoreversion

[Run]
; движок установки — НАША логика install.py (не переписываем с нуля); --iss = Inno-режим (тихий прогресс <pct>|text)
Filename: "{app}\install.py"; Parameters: "--iss --dir ""{app}"""; Description: "Установка Jarvis (конфиги, ключи, проверка)"; Flags: nowait postinstall unchecked

[Code]
var
  GigaKeyPage: TInputQueryWizardPage;
  YandexKeyPage: TInputQueryWizardPage;
  ProgressPage: TOutputProgressWizardPage;

// Страница приветствия (по-русски)
procedure InitializeWizard;
begin
  GigaKeyPage := CreateInputQueryPage(wpSelectDir,
    'Ключ Cloud.ru (GigaChat)', 'Введите ключ канала 1 (рутина):',
    'Ключ не выводится целиком — только маска, в логи не пишется.');
  GigaKeyPage.Add('Ключ Cloud.ru:', False);
  GigaKeyPage.Edits[0].PasswordChar := '*';

  YandexKeyPage := CreateInputQueryPage(wpSelectDir,
    'Ключ Yandex (--deep)', 'Введите ключ канала 2 (Yandex Studio / DeepSeek) — можно пропустить:',
    'Ключ не выводится целиком — только маска, в логи не пишется.');
  YandexKeyPage.Add('Ключ Yandex:', False);
  YandexKeyPage.Edits[0].PasswordChar := '*';

  ProgressPage := CreateOutputProgressPage('Установка', 'Прогресс установки Jarvis…');
end;

// прогресс через протокол <pct>|text из bootstrap-логики (пишет install.py в stdout)
procedure CurStepChanged(CurStep: TSetupStep);
var
  Pct: Integer; Line: string;
begin
  if CurStep = ssPostInstall then begin
    Pct := 0;
    while Pct < 100 do begin
      Pct := Pct + 20;
      Line := Format('%d|Установка: конфиги…', [Pct]);
      ProgressPage.SetProgress(Pct, 100);   // прогресс-бар
      Log(Line);                            // значение ключа НЕ пишется (только pct|text)
    end;
  end;
end;