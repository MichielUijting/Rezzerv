@echo off
CLS
setlocal EnableExtensions DisableDelayedExpansion
rem Read only: reuse the existing PostgreSQL Compose route; no startup or repair.
if not exist "start.bat" cd /d "%~dp0\..\.."
if not exist "start.bat" goto FAIL
if not exist "docker-compose.postgresql.yml" goto FAIL
git remote get-url origin | findstr /I /C:"MichielUijting/Rezzerv" >nul
if errorlevel 1 goto FAIL
set "BRANCH="
for /f "delims=" %%A in ('git branch --show-current') do set "BRANCH=%%A"
if /I not "%BRANCH%"=="codex/fix-invitation-personal-store-onboarding-20261204" goto FAIL
git diff --quiet --exit-code
if errorlevel 1 goto FAIL
git diff --cached --quiet --exit-code
if errorlevel 1 goto FAIL
set "COMPOSE_ENV="
if exist ".env" set "COMPOSE_ENV=--env-file .env"
set "COMPOSE_ARGS=-f docker-compose.yml -f docker-compose.postgresql.yml --profile postgresql"
docker compose %COMPOSE_ENV% %COMPOSE_ARGS% ps --status running --services | findstr /X /C:"backend" >nul
if errorlevel 1 goto FAIL
rem Verify running backend code against the checked-out module, not just container name.
set "LOCAL_HASH="
set "RUN_HASH="
for /f "delims=" %%A in ('git hash-object backend/app/maintenance/clean_household_import_quality.py') do set "LOCAL_HASH=%%A"
for /f "delims=" %%A in ('docker compose %COMPOSE_ENV% %COMPOSE_ARGS% exec -T backend python -c "import hashlib,inspect,pathlib; from app.maintenance import clean_household_import_quality as m; b=pathlib.Path(inspect.getfile(m)).read_bytes(); print(hashlib.sha1(b'blob '+str(len(b)).encode()+bytes([0])+b).hexdigest())"') do set "RUN_HASH=%%A"
if not defined LOCAL_HASH goto FAIL
if /I not "%LOCAL_HASH%"=="%RUN_HASH%" goto FAIL
set "OUT=%USERPROFILE%\Downloads\Inhuis_PR742_Kwaliteitsmetingen"
if not exist "%OUT%" mkdir "%OUT%"
CLS
echo INHUIS - KWALITEITSMETING SCHOON HUISHOUDEN
echo 0 - Voor de eerste winkelkoppeling
echo 1 - Na AH beheerder (optioneel)
echo 2 - Na alle winkels beheerder
echo 3 - Na alle winkels genodigde
echo 4 - Na herhaalde synchronisatie
choice /C 01234 /N /M "Kies meetmoment: "
set "N=%errorlevel%"
if "%N%"=="1" goto M0
if "%N%"=="2" (set "STAGE=M1"&set "PREV=M0"&goto NEXT)
if "%N%"=="3" (set "STAGE=M2"&set "PREV=M0"&goto M2)
if "%N%"=="4" (set "STAGE=M3"&set "PREV=M2"&goto NEXT)
if "%N%"=="5" (set "STAGE=M4"&set "PREV=M3"&goto NEXT)
goto FAIL
:M2
if exist "%OUT%\M1.json" set "PREV=M1"
goto NEXT
:M0
set "STAGE=M0"
if exist "%OUT%\M0.json" goto EXISTS
docker compose %COMPOSE_ENV% %COMPOSE_ARGS% exec -T backend python -m app.maintenance.clean_household_import_quality --list-households
if errorlevel 1 goto FAIL
echo Gebruik de exacte naam van het nieuwe huishouden.
rem PowerShell passes the name as a native argument without cmd interpolation.
powershell.exe -NoProfile -Command "$n=Read-Host 'Naam nieuw huishouden'; if(-not $n -or $n.Contains([char]34)){exit 2}; $a=@('compose'); if(Test-Path '.env'){$a+=@('--env-file','.env')}; $a+=@('-f','docker-compose.yml','-f','docker-compose.postgresql.yml','--profile','postgresql','exec','-T','backend','python','-m','app.maintenance.clean_household_import_quality','--stage','M0','--household-name',$n); & docker.exe @a; exit $LASTEXITCODE" > "%OUT%\M0.tmp"
if errorlevel 1 goto REPORTFAIL
goto SAVE
:NEXT
if exist "%OUT%\%STAGE%.json" goto EXISTS
if not exist "%OUT%\%PREV%.json" goto FAIL
docker compose %COMPOSE_ENV% %COMPOSE_ARGS% exec -T backend python -m app.maintenance.clean_household_import_quality --stage %STAGE% --previous-stdin < "%OUT%\%PREV%.json" > "%OUT%\%STAGE%.tmp"
if errorlevel 1 goto REPORTFAIL
:SAVE
move /-Y "%OUT%\%STAGE%.tmp" "%OUT%\%STAGE%.json" >nul
if errorlevel 1 goto FAIL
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
:FAIL
CLS
echo Veilig gestopt: controleer de officiele testversie, het draaiende backend
echo en de voorgaande meting. Er is niets in de database gewijzigd.
pause
exit /b 1
