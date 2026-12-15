@echo off
cd /d D:\mznx\miniapp
title DEPLOY SHOP TO VERCEL
echo Deploying shop to Vercel...
call npx vercel --prod --yes
echo.
echo Done. The line above ending in .vercel.app is your live URL.
pause
