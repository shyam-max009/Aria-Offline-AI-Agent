@echo off
pushd "%~dp0"
if exist "venv\Scripts\pythonw.exe" (
    start "" "venv\Scripts\pythonw.exe" "launcher_popup.pyw"
) else (
    start "" pythonw "launcher_popup.pyw"
)
popd
