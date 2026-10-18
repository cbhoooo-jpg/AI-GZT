@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
title AI-GZT-v2 前端一键构建
:: 切换到脚本所在目录（项目根目录），保证双击运行时工作路径正确
cd /d "%~dp0"

echo ==============================================
echo       AI-GZT-v2 前端一键构建（含依赖安装）
echo ==============================================
echo.

:: ===== 配置项（集中可调，禁止散落在流程中硬编码）=====
:: NPM 镜像源:默认淘宝镜像（国内下载快）；如需官方源改为 https://registry.npmjs.org
set NPM_REGISTRY=https://registry.npmmirror.com
:: 类型检查失败时的处理:0=交互询问用户（默认，不擅自跳过） 1=自动跳过类型检查
set SKIP_TYPECHECK_ON_FAIL=0
:: 前端子目录名（相对项目根目录）
set FRONT_DIR=AI-GZT-v2

:: [1/5] 环境检查:Node/npm + 前端工程完整性
echo [1/5] 正在检查 Node.js / npm 环境...
if not exist "%~dp0%FRONT_DIR%\package.json" (
    echo ❌ 未找到前端工程: %~dp0%FRONT_DIR%\package.json
    echo 请确认本脚本位于项目根目录，且 %FRONT_DIR% 目录完整。
    goto error_exit
)

set NODE_VER=
set NPM_VER=
for /f "delims=" %%i in ('node -v 2^>nul') do set NODE_VER=%%i
for /f "delims=" %%i in ('call npm -v 2^>nul') do set NPM_VER=%%i

if not defined NODE_VER (
    echo ❌ 未检测到 Node.js。
    echo 请先安装 Node.js LTS 版: https://nodejs.org/zh-cn/download
    echo 安装时务必勾选 "Add to PATH"，安装完成后重新双击本脚本。
    goto error_exit
)
if not defined NPM_VER (
    echo ❌ Node.js 已安装但 npm 不可用，请检查 Node.js 安装是否完整。
    goto error_exit
)
echo ✅ Node.js 版本: !NODE_VER!
echo ✅ npm 版本: !NPM_VER!
echo.

:: [2/5] 进入前端目录并安装依赖
echo [2/5] 正在进入前端目录并检查依赖...
pushd "%~dp0%FRONT_DIR%"
echo ✅ 当前工作目录: %CD%

set NEED_INSTALL=1
if exist "node_modules" (
    echo ℹ️ 检测到已有 node_modules（依赖可能已安装）。
    set /p REINSTALL=是否重新安装依赖? 输入 1 重装，直接回车则跳过: 
    if "!REINSTALL!"=="1" (
        set NEED_INSTALL=1
    ) else (
        set NEED_INSTALL=0
    )
)

if "!NEED_INSTALL!"=="1" (
    echo 正在安装依赖（镜像源: %NPM_REGISTRY%）...
    call npm install --registry=%NPM_REGISTRY%
    if !errorlevel! neq 0 (
        echo ⚠️ 镜像源安装失败，正在回退官方源重试...
        call npm install
        if !errorlevel! neq 0 (
            echo ❌ 依赖安装失败，请检查网络后重新运行本脚本。
            goto error_exit_deps
        )
    )
    echo ✅ 依赖安装完成
) else (
    echo ⏭️ 已跳过依赖安装（复用现有 node_modules）
)
echo.
:: [3/5] 生产构建（npm run build = vue-tsc --noEmit && vite build）
echo [3/5] 正在执行生产构建（npm run build）...
call npm run build
set BUILD_CODE=!errorlevel!

if !BUILD_CODE! neq 0 (
    echo.
    echo ⚠️ 构建失败（退出码 !BUILD_CODE!）。
    echo 说明: npm run build 会先执行 vue-tsc 类型检查，类型报错会阻断 vite 打包。
    if "!SKIP_TYPECHECK_ON_FAIL!"=="1" (
        echo 当前配置为自动跳过类型检查，正在直接执行 vite build...
        call node "node_modules\vite\bin\vite.js" build
        if !errorlevel! neq 0 (
            echo ❌ 跳过类型检查后构建仍然失败，请检查上方完整报错。
            goto error_exit_build
        )
    ) else (
        echo.
        echo 请选择后续操作:
        echo   1 = 跳过类型检查，直接执行 vite build 出产物（先让页面能打开）
        echo   0 = 退出，先按上方 vue-tsc 报错修复源码（推荐）
        set /p SKIP_CHOICE=请输入 1 或 0 : 
        if "!SKIP_CHOICE!"=="1" (
            echo 正在跳过类型检查，直接执行 vite build...
            call node "node_modules\vite\bin\vite.js" build
            if !errorlevel! neq 0 (
                echo ❌ 跳过类型检查后构建仍然失败，请检查上方完整报错。
                goto error_exit_build
            )
        ) else (
            echo ⛔ 已按你的选择退出，未生成产物。
            goto error_exit_build
        )
    )
)
echo ✅ 构建命令执行完成
echo.
:: [4/5] 产物校验:dist\index.html 与 dist\assets 必须同时存在
echo [4/5] 正在校验构建产物...
if not exist "dist\index.html" (
    echo ❌ 产物校验失败:未找到 dist\index.html，构建未真正成功。
    goto error_exit_build
)
if not exist "dist\assets" (
    echo ❌ 产物校验失败:未找到 dist\assets 目录，构建不完整。
    goto error_exit_build
)
echo ✅ 产物已生成: %CD%\dist
echo.
echo 产物清单（前 15 项）:
dir /b "dist"
echo.

:: [5/5] 收尾指引
echo [5/5] 构建完成，请执行以下后续操作:
echo ==============================================
echo  1^) 关闭当前正在运行的后端程序窗口
echo  2^) 重新双击「一键启动源码版.bat」启动后端
echo     （后端只在启动时检测 dist 目录，不重启不会挂载 /webapp）
echo  3^) 浏览器访问验证: http://127.0.0.1:^<端口^>/webapp/
echo ==============================================
echo.
popd
echo ✅ 前端一键构建全部完成
pause
exit /b 0

:error_exit_build
echo.
echo ==============================================
echo ❌  前端构建失败，请根据上方报错处理后重试。
echo ==============================================
echo.
popd
pause
exit /b 3

:error_exit_deps
echo.
echo ==============================================
echo ❌  依赖安装失败，请检查网络后重新运行本脚本。
echo ==============================================
echo.
popd
pause
exit /b 2

:error_exit
echo.
echo ==============================================
echo ❌  构建前检查未通过，请根据上方提示处理后重试。
echo ==============================================
echo.
pause
exit /b 1