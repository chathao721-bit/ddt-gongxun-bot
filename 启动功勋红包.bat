@echo off
rem 5-level merit red packet auto bot launcher (ASCII only, safe for cmd)
cd /d "%~dp0"
set "PY=C:\Users\zuo\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if not exist "%PY%" set "PY=python"
start "GongxunRedpacketBot" "%PY%" -X utf8 src\ddt_gongxun_redpacket_gui.py
