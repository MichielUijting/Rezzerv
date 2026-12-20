@echo off
CLS
setlocal EnableExtensions DisableDelayedExpansion
rem Read only: reuse the existing PostgreSQL Compose route; no startup or repair.
cd /d "%USERPROFILE%\Rezzerv_CODEX_WORK"
if errorlevel 1 goto FAIL
if not exist "start.bat" goto FAIL
if not exist "docker-compose.postgresql.yml" goto FAIL
git remote get-url origin | findstr /I /C:"MichielUijting/Rezzerv" >nul
if errorlevel 1 goto FAIL
set "BRANCH="
for /f "delims=" %%A in ('git branch --show-current') do set "BRANCH=%%A"
if /I not "%BRANCH%"=="codex/retailer-import-quality-diagnosis-20261208" goto FAIL
git diff --quiet --exit-code
if errorlevel 1 goto FAIL
git diff --cached --quiet --exit-code
if errorlevel 1 goto FAIL
set "COMPOSE_ENV="
if exist ".env" set "COMPOSE_ENV=--env-file .env"
set "COMPOSE_ARGS=-f docker-compose.yml -f docker-compose.postgresql.yml --profile postgresql"
docker compose %COMPOSE_ENV% %COMPOSE_ARGS% ps --status running --services | findstr /X /C:"backend" >nul
if errorlevel 1 goto FAIL
rem Verify candidate and running backend files, not just container name.
set "LOCAL_SHA="
for /f "delims=" %%A in ('git rev-parse HEAD') do set "LOCAL_SHA=%%A"
if not defined LOCAL_SHA goto FAIL
if not "%~1"=="" if /I not "%LOCAL_SHA%"=="%~1" goto FAIL
set "REMOTE_SHA="
for /f "tokens=1,2" %%A in ('git ls-remote --heads origin "refs/heads/%BRANCH%"') do if "%%B"=="refs/heads/%BRANCH%" set "REMOTE_SHA=%%A"
if not defined REMOTE_SHA goto FAIL
if /I not "%LOCAL_SHA%"=="%REMOTE_SHA%" goto FAIL
for %%F in (VERSION.txt app/maintenance/clean_household_import_quality.py app/maintenance/pr732_independent_stock_audit.py app/maintenance/ah_pdf_comparison.py app/services/historical_onboarding_repair_audit.py app/services/historical_household_stock_source.py app/services/store_onboarding_progress_service.py app/services/retailer_import_quality.py app/services/receipt_service.py) do (
    call :VERIFY_FILE %%F
    if errorlevel 1 goto FAIL
)
set "OUT=%USERPROFILE%\Downloads\Inhuis_PR745_Kwaliteitsmetingen\%LOCAL_SHA%"
if not exist "%OUT%" mkdir "%OUT%"
if not exist "%OUT%" goto FAIL
CLS
echo INHUIS - KWALITEITSMETING
echo A - Diagnose bestaand huishouden, zonder onboarding of wijzigingen
echo 0 - Nulmeting, daarna automatisch AH-meetmoment observeren
echo 1 - AH-meetmoment observeren als M0 al bestaat
echo 2 - Na alle winkels beheerder
echo 3 - Na alle winkels genodigde
echo 4 - Na herhaalde synchronisatie
choice /C 01234A /N /M "Kies meetmoment: "
set "N=%errorlevel%"
if "%N%"=="1" goto M0
if "%N%"=="2" (set "STAGE=M1"&set "PREV=M0"&goto NEXT)
if "%N%"=="3" (set "STAGE=M2"&set "PREV=M0"&goto M2)
if "%N%"=="4" (set "STAGE=M3"&set "PREV=M2"&goto NEXT)
if "%N%"=="5" (set "STAGE=M4"&set "PREV=M3"&goto NEXT)
if "%N%"=="6" (set "STAGE=A"&goto SELECTHOME)
goto FAIL
:M2
if exist "%OUT%\M1.json" set "PREV=M1"
goto NEXT
:M0
set "STAGE=M0"
:SELECTHOME
if exist "%OUT%\%STAGE%.json" goto EXISTS
rem Resolve a numbered choice from the actual read-only list, never interpolate a name into cmd.
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $a=@('compose'); if(Test-Path '.env'){$a+=@('--env-file','.env')}; $a+=@('-f','docker-compose.yml','-f','docker-compose.postgresql.yml','--profile','postgresql','exec','-T','backend','python','-m','app.maintenance.clean_household_import_quality'); $raw=& docker.exe @a --list-households; if($LASTEXITCODE -ne 0){exit 2}; $homes=@(($raw -join [Environment]::NewLine | ConvertFrom-Json).households); if($homes.Count -eq 0){exit 2}; for($i=0;$i -lt $homes.Count;$i++){Write-Host ('{0}. {1}' -f ($i+1),$homes[$i].naam)}; $n=0; if(-not [int]::TryParse((Read-Host 'Nummer van het te meten huishouden'),[ref]$n) -or $n -lt 1 -or $n -gt $homes.Count){exit 2}; $id=[string]$homes[$n-1].id; if($id -notmatch '^[A-Za-z0-9_-]+$' -or $id -eq '0'){exit 2}; $raw=& docker.exe @a --stage $env:STAGE --household-id $id; $code=$LASTEXITCODE; [IO.File]::WriteAllLines((Join-Path $env:OUT ($env:STAGE+'.tmp')),[string[]]$raw,[Text.Encoding]::ASCII); exit $code"
if errorlevel 1 goto REPORTFAIL
goto SAVE
:NEXT
if exist "%OUT%\%STAGE%.json" goto EXISTS
if not exist "%OUT%\%PREV%.json" goto FAIL
set "WATCH="
if "%STAGE%"=="M1" set "WATCH=--watch-m1"
if "%STAGE%"=="M1" (
    CLS
    echo M0 is opgeslagen. Ga in Inhuis verder met de normale winkelonboarding.
    echo Deze controle kijkt automatisch mee zonder de winkelstappen te onderbreken.
)
docker compose %COMPOSE_ENV% %COMPOSE_ARGS% exec -T backend python -m app.maintenance.clean_household_import_quality --stage %STAGE% --previous-stdin %WATCH% < "%OUT%\%PREV%.json" > "%OUT%\%STAGE%.tmp"
if errorlevel 1 goto REPORTFAIL
:SAVE
move /-Y "%OUT%\%STAGE%.tmp" "%OUT%\%STAGE%.json" >nul
if errorlevel 1 goto FAIL
if "%STAGE%"=="M0" (set "STAGE=M1"&set "PREV=M0"&goto NEXT)
CLS
echo Meting %STAGE% opgeslagen. Dit is bewijs, geen automatische goedkeuring.
echo Rapport: %OUT%\%STAGE%.json
echo Geen databasegegevens gewijzigd.
pause
exit /b 0
:REPORTFAIL
CLS
echo Meting niet geslaagd. Zie %OUT%\%STAGE%.tmp
echo Eerder bewijs blijft behouden. Geen databasegegevens gewijzigd.
pause
exit /b 1
:EXISTS
CLS
echo Dit meetmoment bestaat al. Het eerdere bewijs wordt niet overschreven.
pause
exit /b 1
:VERIFY_FILE
set "LOCAL_HASH="
set "RUN_HASH="
for /f "delims=" %%A in ('git rev-parse HEAD:backend/%~1') do set "LOCAL_HASH=%%A"
for /f "delims=" %%A in ('docker compose %COMPOSE_ENV% %COMPOSE_ARGS% exec -T backend python -c "import hashlib,pathlib,sys; b=pathlib.Path(sys.argv[1]).read_bytes().replace(bytes([13,10]),bytes([10])); print(hashlib.sha1(b'blob '+str(len(b)).encode()+bytes([0])+b).hexdigest())" "%~1"') do set "RUN_HASH=%%A"
if not defined LOCAL_HASH exit /b 1
if /I not "%LOCAL_HASH%"=="%RUN_HASH%" exit /b 1
exit /b 0

:FAIL
CLS
echo Veilig gestopt: controleer de officiele testversie, het draaiende backend
echo en de voorgaande meting. Er is niets in de database gewijzigd.
pause
exit /b 1
