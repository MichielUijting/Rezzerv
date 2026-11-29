@echo off
CLS
setlocal EnableExtensions EnableDelayedExpansion
rem PR732: ONLY read the existing running PostgreSQL backend. Never start, stop,
rem migrate, repair, reinstall, reset, create containers, or modify user data.
cd /d "%~dp0\..\.."
if errorlevel 1 goto BAD_ROOT
if not exist "start.bat" goto BAD_ROOT
if not exist "docker-compose.postgresql.yml" goto BAD_ROOT
if not exist "backend\app\maintenance\pr732_independent_stock_audit.py" goto BAD_ROOT

git remote get-url origin 2>nul | findstr /I /C:"MichielUijting/Rezzerv" >nul
if errorlevel 1 goto BAD_ROOT
set "LOCAL_BRANCH="
for /f "delims=" %%A in ('git branch --show-current 2^>nul') do set "LOCAL_BRANCH=%%A"
if /I not "!LOCAL_BRANCH!"=="codex/store-onboarding-visual-fix-20261125" goto BAD_BRANCH
set "LOCAL_SHA="
for /f "delims=" %%A in ('git rev-parse HEAD 2^>nul') do set "LOCAL_SHA=%%A"
if not defined LOCAL_SHA goto BAD_ROOT

if not exist "%USERPROFILE%\Downloads" mkdir "%USERPROFILE%\Downloads" >nul 2>&1
set "REPORT=%USERPROFILE%\Downloads\Inhuis_PR732_Readonly_Voorraadcontrole.json"
set "COMPOSE_ENV="
if exist ".env" set "COMPOSE_ENV=--env-file .env"
set "COMPOSE_ARGS=-f docker-compose.yml -f docker-compose.postgresql.yml --profile postgresql"

docker info >nul 2>&1
if errorlevel 1 goto NO_BACKEND
docker compose %COMPOSE_ENV% %COMPOSE_ARGS% ps --status running --services 2>nul | findstr /X /C:"backend" >nul
if errorlevel 1 goto NO_BACKEND

CLS
echo ============================================================
echo INHUIS - KIES UW HUISHOUDEN VOOR READ-ONLY CONTROLE
echo ============================================================
echo.
rem Count only valid numbered records; no data is written or changed.
set "HOUSEHOLD_COUNT=0"
for /f "tokens=1 delims=." %%N in ('docker compose %COMPOSE_ENV% %COMPOSE_ARGS% exec -T backend python -m app.maintenance.pr732_independent_stock_audit --list-households 2^>nul') do (
  echo %%N | findstr /R /X "[1-9][0-9]*" >nul
  if not errorlevel 1 set /a HOUSEHOLD_COUNT+=1 >nul
)
if "!HOUSEHOLD_COUNT!"=="0" goto NO_HOUSEHOLDS
set "SELECTED="
if "!HOUSEHOLD_COUNT!"=="1" (
  set "SELECTED=1"
  echo Er is precies een historisch huishouden gevonden. Dit wordt automatisch geselecteerd.
) else (
  echo Er zijn !HOUSEHOLD_COUNT! historische huishoudens. Kies er een:
  docker compose %COMPOSE_ENV% %COMPOSE_ARGS% exec -T backend python -m app.maintenance.pr732_independent_stock_audit --list-households
  if errorlevel 1 goto NO_HOUSEHOLDS
  echo.
  set /p "SELECTED=Typ het nummer van uw huishouden en druk Enter: "
)
if not defined SELECTED goto BAD_SELECTION
echo(!SELECTED! | findstr /R "^[1-9][0-9]*$" >nul
if errorlevel 1 goto BAD_SELECTION
if !SELECTED! GTR !HOUSEHOLD_COUNT! goto BAD_SELECTION

rem Running backend supplies its own DATABASE_URL. This command contains no
rem SQL writes; the Python diagnostic sets the PostgreSQL transaction READ ONLY.
docker compose %COMPOSE_ENV% %COMPOSE_ARGS% exec -T backend python -m app.maintenance.pr732_independent_stock_audit "--household-index=!SELECTED!" > "%REPORT%"
set "RESULT=!errorlevel!"
CLS
echo ============================================================
echo INHUIS - PR732 ONAFHANKELIJKE DATABASECONTROLE
echo ============================================================
echo Repository-SHA: !LOCAL_SHA!
echo Rapport: %REPORT%
if not "!RESULT!"=="0" (
  echo NIET GESLAAGD: leescontrole kon niet volledig worden uitgevoerd.
  echo Mogelijke blokkade of reden staat in het rapport.
  echo Er is niets in de database gewijzigd.
  pause
  exit /b 1
)
echo Read-only rapport gegenereerd. Dit is een controle, geen PO-acceptatie.
echo Controleer in het rapport de uitzonderingen en onbewezen gegevens.
echo Er zijn geen bonnen, artikelen, instellingen of voorraad gewijzigd.
pause
exit /b 0

:BAD_BRANCH
CLS
echo VEILIG GESTOPT: niet de vereiste PR732-branch.
echo Huidige branch: !LOCAL_BRANCH!
echo Verwacht: codex/store-onboarding-visual-fix-20261125
echo De database is niet geopend.
pause
exit /b 1

:NO_BACKEND
CLS
echo VEILIG GESTOPT: de bestaande PostgreSQL backend draait niet.
echo Dit controlebestand start of wijzigt de Docker-omgeving niet.
echo Open eerst de officieel gevalideerde Inhuis testversie.
pause
exit /b 1

:BAD_SELECTION
CLS
echo VEILIG GESTOPT: ongeldige huishoudkeuze. De database is niet gewijzigd.
pause
exit /b 1

:NO_HOUSEHOLDS
CLS
echo VEILIG GESTOPT: er is geen geschikte huishoudlijst gevonden.
echo De database is niet gewijzigd.
pause
exit /b 1

:BAD_ROOT
CLS
echo VEILIG GESTOPT: officiele Rezzerv-repository of benodigde bron ontbreekt.
echo De database is niet geopend en er zijn geen wijzigingen uitgevoerd.
pause
exit /b 1
