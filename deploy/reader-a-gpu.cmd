@echo off
rem Starts reader A on the graphics card, for the application in Docker. Leave this window open.
rem Setup, once: see "Use the graphics card" in README.md.
cd /d "%~dp0.."
if not exist models\reader-a.gguf goto missing
if not exist models\reader-a-eyes.gguf goto missing
llama-server --model models\reader-a.gguf --mmproj models\reader-a-eyes.gguf --host 127.0.0.1 --port 8118 --ctx-size 16384 --parallel 1 --n-gpu-layers 99 --special
pause
exit /b
:missing
echo The model files are not in the models folder. See "Use the graphics card" in README.md.
pause
