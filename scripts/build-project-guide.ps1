#requires -Version 7.4
# Render the reviewed Markdown and local screenshots. No browser or network required.
[CmdletBinding()]
param([string]$OutputFile, [switch]$Force)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not $OutputFile) { $OutputFile = Join-Path $root 'dist/SSRTOS-Project-Start.html' }
$dest = [IO.Path]::GetFullPath($OutputFile, $PWD.Path)
if ([IO.Path]::GetExtension($dest) -ne '.html') { throw 'Expected an HTML file.' }
$docs = Join-Path $root 'docs'
$body = (ConvertFrom-Markdown -LiteralPath (Join-Path $docs 'PROJECT_START.md')).Html
$logo = Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $root 'website/mark.svg')
if ([regex]::Matches($body, '<h2 ').Count -ne 3) { throw 'Expected the three project guide sections.' }
$ids = @('folders','agent','studio')
$labels = @('目录与构建','Agent 与 CLI','SSStudio')
$parts = [regex]::Split($body, '<h2 id="[^"]*">')
$intro = $parts[0]
$nav = ''
$body = ''
foreach ($i in 0..2) {
    $nav += '<a href="#' + $ids[$i] + '"><span>0' + ($i+1) + '</span>' + $labels[$i] + '</a>'
    $body += '<section id="' + $ids[$i] + '"><h2>' + $parts[$i+1] + "</section>"
}
$images = [regex]::Matches($body, '<p><img src="(images/project-start-[a-z]+\.png)" alt="([^"]*)" /></p>')
$expected = @('assess','create','build','verify','structure','owner','drivers')
$seen = @($images | ForEach-Object { $_.Groups[1].Value -replace '^images/project-start-|\.png$', '' })
if (($seen -join ',') -ne ($expected -join ',')) { throw 'Missing or unexpected project screenshot.' }
foreach ($image in $images) {
    $file = Join-Path $docs $image.Groups[1].Value
    $encoded = [Convert]::ToBase64String([IO.File]::ReadAllBytes($file))
    $alt = $image.Groups[2].Value
    $body = $body.Replace($image.Value, ('<figure><img loading="lazy" alt="{0}" src="data:image/png;base64,{1}"><figcaption>{0}</figcaption></figure>' -f $alt,$encoded))
}
# Keep SDK references useful after moving the single file away from the source tree.
$body = $body -replace '<a href="([A-Za-z0-9_.-]+)(?:#[^"]*)?">([^<]*)</a>', '<span class="ref">$2 <code>docs/$1</code></span>'
$body = $body.Replace('<table>', '<div class="table"><table>').Replace('</table>', '</table></div>')
$body = $body -replace '<pre><code class="language-([a-z]+)">', '<div class="sample"><pre><code class="language-$1">'
$body = $body.Replace('</code></pre>', '</code></pre></div>')
$template = @'
<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>SSRTOS · 从空工程到第一份固件</title>
<style>
:root{--paper:#fff;--ink:#182b44;--sub:#51637b;--accent:#1957d3;--line:#d5dfef;--wash:#f1f6ff;--code:#12233d}
@media(prefers-color-scheme:dark){:root{--paper:#101925;--ink:#e1ebfb;--sub:#a4bad8;--accent:#90bcff;--line:#32445f;--wash:#1c2a40;--code:#091423}}
*{box-sizing:border-box}
body{margin:0;color:var(--ink);background:var(--paper);font:16px/1.85 "Segoe UI","Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
header{border-bottom:1px solid var(--line);position:sticky;top:0;background:var(--paper);z-index:2}
.bar,main{width:min(950px,92%);margin:auto}
.bar,.brand,nav,nav a,.strip{display:flex;align-items:center}
.bar{justify-content:space-between;gap:18px;min-height:66px}
a{color:var(--accent);text-decoration:none}
.brand{font-weight:750;color:var(--ink);letter-spacing:.4px;gap:10px}
.brand svg{width:32px;height:32px}
nav{align-self:stretch;gap:28px}
nav a{gap:6px;font-weight:600;font-size:14px;color:var(--sub);border-bottom:3px solid transparent}
nav span{font:12px Consolas,monospace}
nav a:hover,nav a[aria-current]{color:var(--accent);border-color:var(--accent)}
main{padding:44px 0 64px}
.kicker{color:var(--accent);font:600 13px/1.5 "Segoe UI",sans-serif;letter-spacing:1.4px}
h1,h2,h3{line-height:1.45;letter-spacing:-.03em;scroll-margin-top:84px}
h1{font-size:clamp(24px,4vw,40px);margin:9px 0}
h1+p,figcaption,.ref{color:var(--sub);font-size:14px}
p{margin:10px 0}
section{margin-top:34px;padding-top:28px;border-top:1px solid var(--line);scroll-margin-top:64px}
h2{margin:0;color:var(--accent);font-size:clamp(21px,3vw,27px)}
h3{margin:27px 0 12px;font-size:19px}
ul,ol{padding-left:1.4em}li{margin:9px 0}li::marker{color:var(--accent);font-weight:700}
code{font: .92em/1.65 Consolas,"Cascadia Mono",monospace}
:not(pre)>code{border-radius:4px;color:var(--accent);background:var(--wash);padding:.12em .34em}
.sample,blockquote{margin:14px 0;border-radius:10px}
.sample{background:var(--code);color:#e6f1ff;overflow:hidden}
pre{padding:16px 20px;margin:0;max-width:100%;overflow:auto;tab-size:4;line-height:1.6}
.strip{gap:10px;justify-content:space-between;padding:7px 17px;border-bottom:1px solid #a6bfe82e;color:#9fc3ff;font:600 12px/1.5 "Segoe UI",sans-serif;letter-spacing:.8px}
button{cursor:pointer;font:inherit;color:inherit;border:1px solid var(--line);padding:5px 12px;border-radius:6px;background:transparent}
:focus-visible{outline:3px solid #4b94ff;outline-offset:2px}
button:hover{background:#80aaff22}
.strip button{color:#e6f1ff;border-color:#536c8f}
blockquote{background:var(--wash);border-left:4px solid var(--accent);padding:12px 20px}
blockquote button{color:var(--accent);font-size:14px}
.table{overflow:auto;border:1px solid var(--line);border-radius:10px;margin:16px 0}
table{width:100%;border-spacing:0;font-size:15px;line-height:1.6}
td,th{text-align:left;padding:12px 14px;vertical-align:top}
th{background:var(--wash)}td{border-top:1px solid var(--line)}
figure{margin:20px 0}figure img{display:block;width:100%;border:1px solid var(--line);border-radius:10px;cursor:zoom-in}
figcaption{margin:6px 0;text-align:center}
dialog{padding:8px;border-radius:12px;border:1px solid var(--line);background:var(--paper);max-width:97vw;max-height:96vh}
dialog::backdrop{background:#061328c9}
dialog img{display:block;max-width:none;cursor:zoom-out}
dialog button{position:sticky;top:0;left:0;background:var(--paper);margin-bottom:6px}
footer{padding:20px 0 0;border-top:1px solid var(--line);margin-top:36px;font-size:14px}
@media(max-width:700px){
.bar{display:block;min-height:46px}.brand,nav span{display:none}nav{height:46px;gap:2px;justify-content:space-between}
nav a{font-size:13px;height:100%}section{scroll-margin-top:45px}main{padding-top:25px}
body{font-size:15px}td,th{padding:9px;font-size:14px}table{min-width:460px}pre{padding:13px;font-size:14px}
}
@media print{
header,.strip button,blockquote button,footer,dialog{display:none}
:root{--paper:white;--ink:#16233a;--accent:#163982;--line:#c6cfe0;--wash:#f7f8fd;--sub:#354b65}
main{width:100%;padding:0}body{font-size:10pt}section+section{break-before:page}
pre{white-space:pre-wrap;overflow-wrap:anywhere}.sample,.strip{color:#101923;background:#f4f7fb}
figure,.sample,tr,blockquote{break-inside:avoid}h2,h3{break-after:avoid}table{min-width:0}
}
</style>
</head>
<body id="top">
<header><div class="bar"><a class="brand" href="#top">@@LOGO@@SSRTOS</a><nav aria-label="章节">@@NAV@@</nav></div></header>
<main>
<div class="kicker">SSRTOS &nbsp; / &nbsp; PROJECT GUIDE</div>
@@INTRO@@
@@BODY@@
<footer><a href="#top">返回顶部 ↑</a></footer>
</main>
<dialog aria-label="放大查看截图"><button type="button">关闭</button><img alt=""></dialog>
<script>
const nav=[...document.querySelectorAll('nav a')]
function update(){
  const i=nav.filter(a=>document.querySelector(a.hash).getBoundingClientRect().top<=90).length-1
  nav.forEach((a,n)=>{if(n===Math.max(i,0))a.setAttribute('aria-current','location');else a.removeAttribute('aria-current')})
}
addEventListener('scroll',update,{passive:true})
update()
function copyButton(text,title){
  const btn=document.createElement('button')
  btn.type='button'
  btn.textContent=title
  btn.onclick=async()=>{
    try{
      await navigator.clipboard.writeText(text.textContent.trimEnd())
      btn.textContent='已复制'
    }catch{
      const range=document.createRange()
      range.selectNodeContents(text)
      const sel=getSelection()
      sel.removeAllRanges()
      sel.addRange(range)
      btn.textContent='已选中，按 Ctrl+C'
    }
    setTimeout(()=>btn.textContent=title,2600)
  }
  return btn
}
document.querySelectorAll('.sample').forEach(box=>{
  const line=document.createElement('div'),code=box.querySelector('code')
  const lang=code.className.substring(9)
  line.className='strip'
  line.textContent=({text:'推荐目录',powershell:'PowerShell',toml:'system.toml',c:'apps/heartbeat.c'})[lang] || lang
  line.append(copyButton(code,'复制'))
  box.prepend(line)
})
const note=document.querySelector('blockquote')
note.append(copyButton(note.querySelector('p'),'复制给 Agent'))
const modal=document.querySelector('dialog'),big=modal.querySelector('img')
document.querySelectorAll('figure img').forEach(img=>{
  img.tabIndex=0
  img.setAttribute('role','button')
  img.title='放大查看'
  img.onclick=()=>{big.src=img.src;big.alt=img.alt;modal.showModal();modal.scrollTo(0,0)}
  img.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();img.click()}}
})
modal.onclick=()=>modal.close()
</script>
</body>
</html>
'@
$html = $template.Replace('@@LOGO@@',$logo).Replace('@@NAV@@',$nav).Replace('@@INTRO@@',$intro).Replace('@@BODY@@',$body)
[void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($dest))
$mode = if ($Force) { [IO.FileMode]::Create } else { [IO.FileMode]::CreateNew }
$stream = [IO.File]::Open($dest, $mode, [IO.FileAccess]::Write)
try {
    $data = [Text.Encoding]::UTF8.GetBytes($html)
    $stream.Write($data, 0, $data.Length)
} finally { $stream.Dispose() }
Write-Output $dest
