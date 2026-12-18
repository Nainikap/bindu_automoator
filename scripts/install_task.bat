@echo off
rem Register the "Bindu" Task Scheduler task (start at log on). No admin rights needed.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_task.ps1" %*
