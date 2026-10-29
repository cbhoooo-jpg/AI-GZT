# ============================================================
# 发布GiteeRelease.ps1 — AI智能助手 V2.0 Gitee Release 发布脚本
# 用法: $env:GITEE_TOKEN="令牌"; powershell -ExecutionPolicy Bypass -File 发布GiteeRelease.ps1 -Step All
# 说明: Gitee 单附件上限 100MB，本脚本只上传外置依赖版(21.84MB)；完整版 154MB 超限不发
# ============================================================

param(
    [ValidateSet('Release','Upload','All')]
    [string]$Step = 'All'
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# ===== 配置（Gitee 仓库 / Release 标签 / 附件路径）=====
$Repo        = 'chen-bohan3000/ai-gzt'
$Tag         = 'v2.0.0'
$ReleaseName = 'AI智能助手 V2.0'
$ExePath     = Join-Path $PSScriptRoot 'dist\AI_GZT_NoDeps_Setup_V2.0.exe'
$AssetName   = 'AI_GZT_NoDeps_Setup_V2.0.exe'
$InfoFile    = Join-Path $PSScriptRoot 'release_info_gitee.json'
$ApiBase     = "https://gitee.com/api/v5/repos/$Repo"

# ===== 令牌读取:只认环境变量 GITEE_TOKEN，缺失立即报错退出（禁止静默失败）=====
function Get-GiteeToken {
    $t = $env:GITEE_TOKEN
    if ([string]::IsNullOrWhiteSpace($t)) {
        throw "未检测到环境变量 GITEE_TOKEN。请到 Gitee「设置 → 私人令牌 → 生成新令牌」仅勾选 projects 权限，然后先执行:`n  `$env:GITEE_TOKEN='你的令牌'"
    }
    Write-Host '[OK] 已从环境变量 GITEE_TOKEN 读取令牌（不打印明文）'
    return $t.Trim()
}
# ===== Release 说明文案（V2.0 五条主线，与 GitHub 版对齐）=====
$ReleaseBody = @'
# AI智能助手 V2.0 正式版

本地优先的 AI 桌面助手，所有数据本地存储，支持离线部署本地大模型。

## 本版重点

1. **性能治理** —— 工作台点击/切换卡顿修复、会话写盘超时与并发写盘修复、venv 排除 + 8 处异步化 + repo_root 缓存
2. **SSE 断连三层防护** —— 主动断连检测 + 协议异常白名单兜底 + keep-alive，配合 uvicorn H11Protocol 定时器补丁，CMD 不再刷错误
3. **多模型交互架构** —— 9 槽位客户端注册表 + 6 态状态机编排器 + 会话隔离 + 三条硬终止
4. **Vue3 工作台** —— 全新前端工作台，多页签会话、悬浮窗 SSE 常驻复用
5. **打包瘦身 + ASR 上线** —— ffmpeg/gte-small-zh 改配置页按需下载；音轨读取与语音识别（SenseVoice-small + silero VAD）全流程打通

## 下载安装

下载下方 **AI_GZT_NoDeps_Setup_V2.0.exe**（约 21.84 MB，全外置依赖版），双击安装即可，支持 Windows 10 / 11（64 位）。

> 首次运行请在设置页点击「下载组件」获取 ffmpeg 与向量模型，并按提示下载 ASR 语音识别模型。

## 隐私说明

对话数据、知识库索引、配置文件均保存在本地，不上传任何第三方服务器。

---

**仓库地址**:https://gitee.com/chen-bohan3000/ai-gzt
'@

# ===== 步骤1:创建 Gitee Release（已存在同 tag 则复用，不重复创建）=====
# Gitee OpenAPI v5 无 draft 概念，创建即公开；故先查列表再决定是否创建
function New-GiteeRelease($token) {
    $listUrl = "$ApiBase/releases?access_token=$token&per_page=100&page=1"
    $list = @()
    try {
        $list = Invoke-RestMethod -Uri $listUrl -Method Get -TimeoutSec 20
    } catch {
        Write-Host "[警告] 拉取 Release 列表失败（可能是首次发布）: $($_.Exception.Message)"
    }
    $existing = $null
    if ($list) { $existing = $list | Where-Object { $_.tag_name -eq $Tag } | Select-Object -First 1 }
    if ($existing) {
        Write-Host "[提示] Release $Tag 已存在 (id=$($existing.id))，直接复用"
        return $existing
    }

    $body = @{
        tag_name         = $Tag
        target_commitish = 'main'
        name             = $ReleaseName
        body             = $ReleaseBody
        prerelease       = $false
    } | ConvertTo-Json -Compress
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($body)
    $url   = "$ApiBase/releases?access_token=$token"
    $r = Invoke-RestMethod -Uri $url -Method Post -ContentType 'application/json; charset=utf-8' -Body $bytes -TimeoutSec 30
    Write-Host "[OK] Release 已创建:id=$($r.id) tag=$($r.tag_name)"
    Write-Host "     页面地址: $($r.html_url)"
    return $r
}
# ===== 步骤2:上传附件到 Release（multipart/form-data，失败即 throw）=====
# Gitee OpenAPI v5: POST /repos/{owner}/{repo}/releases/{id}/attach_files
# PS 5.1 不支持 Invoke-RestMethod -Form，故用 .NET HttpClient 构造 multipart
function Upload-GiteeAsset($token, $releaseId) {
    if (-not (Test-Path $ExePath)) {
        throw "附件不存在，请先打包: $ExePath"
    }
    $fi = Get-Item $ExePath
    Write-Host ("[信息] 待上传附件: {0} ({1:N2} MB)" -f $fi.Name, ($fi.Length / 1MB))

    $url = "$ApiBase/releases/$releaseId/attach_files?access_token=$token"
    Add-Type -AssemblyName System.Net.Http
    $client = New-Object System.Net.Http.HttpClient
    $client.Timeout = [TimeSpan]::FromMinutes(30)
    $stream = $null
    try {
        $content     = New-Object System.Net.Http.MultipartFormDataContent
        $stream      = [System.IO.File]::OpenRead($ExePath)
        $fileContent = New-Object System.Net.Http.StreamContent($stream)
        $fileContent.Headers.ContentType = [System.Net.Http.Headers.MediaTypeHeaderValue]::Parse('application/octet-stream')
        $content.Add($fileContent, 'file', $AssetName)

        $resp = $client.PostAsync($url, $content).GetAwaiter().GetResult()
        $text = $resp.Content.ReadAsStringAsync().GetAwaiter().GetResult()
        if (-not $resp.IsSuccessStatusCode) {
            throw "[失败] 上传返回 HTTP $([int]$resp.StatusCode): $text"
        }
        $obj = $text | ConvertFrom-Json
        Write-Host '[OK] 附件上传成功'
        Write-Host "     下载链接: $($obj.browser_download_url)"
        return $obj
    } finally {
        if ($stream) { $stream.Dispose() }
        $client.Dispose()
    }
}

# ===== 主流程:按 -Step（Release / Upload / All）串接 =====
$token = Get-GiteeToken
$rel   = $null
$asset = $null

if ($Step -eq 'Release' -or $Step -eq 'All') {
    $rel = New-GiteeRelease $token
}

if ($Step -eq 'Upload' -or $Step -eq 'All') {
    if (-not $rel) {
        # 仅上传模式:按 tag 找回已存在的 Release
        $list = Invoke-RestMethod -Uri "$ApiBase/releases?access_token=$token&per_page=100" -Method Get -TimeoutSec 20
        $rel  = $list | Where-Object { $_.tag_name -eq $Tag } | Select-Object -First 1
        if (-not $rel) { throw "未找到 tag=$Tag 的 Release，请先执行 -Step Release" }
        Write-Host "[提示] 复用已有 Release id=$($rel.id)"
    }
    $asset = Upload-GiteeAsset $token $rel.id
}

# ===== 汇总结果 + 落盘 release_info_gitee.json =====
$summary = [ordered]@{
    tag          = $Tag
    release_name = $ReleaseName
    release_url  = if ($rel) { $rel.html_url } else { $null }
    asset_name   = if ($asset) { $AssetName } else { $null }
    download_url = if ($asset) { $asset.browser_download_url } else { $null }
    uploaded_at  = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
} | ConvertTo-Json -Depth 5

$summary | Out-File -FilePath $InfoFile -Encoding UTF8
Write-Host "[OK] 结果已写入: $InfoFile"
Write-Host $summary
Write-Host '[完成]'