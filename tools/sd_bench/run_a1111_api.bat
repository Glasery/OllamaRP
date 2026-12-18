@echo off
rem Starts the user's AUTOMATIC1111 with the API switched on (--api), without
rem editing anything in the Stable Diffusion folder: the arguments are set here,
rem webui-user.bat is not used.
set SD_DIR=D:\stable-diffusion\stable-diffusion-webui
set COMMANDLINE_ARGS=--medvram --xformers --api
cd /d "%SD_DIR%"
call "%SD_DIR%\webui.bat"
