@echo off
rem ht_core derlemesi (MSVC). Ciktilar: c\build\
rem   ht_core_d.dll : double  (Python ile kare kare esleme testi)
rem   ht_core_f.dll : float   (mikrodenetleyiciye en yakin surum)
rem   ht_bench.exe  : float, sure olcumu
setlocal
set "VCVARS="
for %%P in (
  "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
  "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
) do if exist %%P if not defined VCVARS set "VCVARS=%%~P"
if not defined VCVARS (echo vcvars64.bat bulunamadi & exit /b 1)
call "%VCVARS%" >nul || exit /b 1

cd /d "%~dp0"
if not exist build mkdir build
set "FLAGS=/nologo /O2 /fp:precise /W4 /wd4204"

cl %FLAGS% /DHT_DOUBLE /LD ht_core.c /Fobuild\ht_core_d.obj /Fe:build\ht_core_d.dll /link /DEF:ht_core.def || exit /b 1
cl %FLAGS% /LD ht_core.c /Fobuild\ht_core_f.obj /Fe:build\ht_core_f.dll /link /DEF:ht_core.def || exit /b 1
cl %FLAGS% /DHT_DOUBLE /DHT_N=32 /LD ht_core.c /Fobuild\ht_core_d32.obj /Fe:build\ht_core_d32.dll /link /DEF:ht_core.def || exit /b 1
cl %FLAGS% /DHT_N=32 /LD ht_core.c /Fobuild\ht_core_f32.obj /Fe:build\ht_core_f32.dll /link /DEF:ht_core.def || exit /b 1
if exist ht_bench.c cl %FLAGS% ht_bench.c ht_core.c /Fobuild\ /Fe:build\ht_bench.exe || exit /b 1
echo cekirdek derlemesi tamam

rem Kart programinin PC (ana bilgisayar) surumu: port\ht_testdata.h gerekir
if exist port\ht_testdata.h cl %FLAGS% /DHT_HOST /I. /Iport port\ht_mcu_bench.c port\main_host.c ht_core.c /Fobuild\ /Fe:build\ht_mcu_bench_host.exe || exit /b 1
if exist port\ht_testdata.h echo kart programi (PC surumu) derlendi

rem Kart HIL programinin PC (loopback) surumu: 32x32, float
cl %FLAGS% /DHT_HOST /DHT_N=32 /I. /Iport /LD port\ht_hil.c ht_core.c /Fobuild\ /Fe:build\ht_hil_host.dll /link /DEF:port\ht_hil.def || exit /b 1
echo HIL (PC loopback) derlendi
