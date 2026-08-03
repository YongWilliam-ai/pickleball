@echo off
for %%F in ("%~dp0..\.venv\Lib\site-packages\imageio_ffmpeg\binaries\ffmpeg*.exe") do "%%~fF" %*
