"""Build a deterministic local VSIX with only the public, compiled assets."""
from pathlib import Path
from html import escape
import hashlib
import json
import re
import shutil
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[1]
OUT = HERE / "out"

def api_docs():
    api = {}
    hints = {}
    for line in (SDK/"docs/API.md").read_text(encoding="utf-8").splitlines():
        if not line.startswith("|ss_"):
            continue
        left, *right = line.strip("|").split("|")
        names = left.split(" / ")
        first = names[0].split("(")[0]
        for name in names:
            key = name.split("(")[0]
            if not key.startswith("ss_"):
                key = first.rsplit("_", 1)[0] + "_" + key
            hints[key] = " · ".join(right)
    for filename in sorted((SDK/"sdk/c/include").glob("ss_*.h")):
        raw = re.sub(r"/\*.*?\*/", "", filename.read_text(encoding="utf-8"), flags=re.S)
        for result, name, args in re.findall(r"(?m)^([A-Za-z_]\w*\s*\*?)\s*(ss_\w+)\s*\(([^;{}]*)\);", raw):
            signature = " ".join((result.strip()+" "+name+"("+args+");").split())
            summary = hints.get(name, "SSRTOS C ABI · 请核对对象归属、权限与超时条件。")
            api[name] = dict(file=filename.relative_to(SDK).as_posix(),signature=signature,summary=summary)
    raw = (SDK/"sdk/rust/src/lib.rs").read_text(encoding="utf-8")
    module = ""
    for match in re.finditer(r"(?m)^pub mod (\w+) \{|^(\s*)pub fn (\w+)([^\{]+)\{|^\}", raw):
        if match[1]:
            module = match[1]+"::"
        elif match[3]:
            if len(match[2].replace("\n", "")) > 4:
                continue
            key="ss::"+module+match[3]
            api[key] = dict(file="sdk/rust/src/lib.rs",signature=" ".join(match[0].strip()[:-1].split()),
                            summary="SSRTOS Rust SDK · "+key+"。返回 Result 的调用应处理错误。")
        else:
            module = ""
    assert "ss_kernel_time_sleep" in api and "ss::app::read" in api
    (OUT/"api.json").write_text(json.dumps(api,ensure_ascii=False,indent=2)+"\n",encoding="utf-8",newline="\n")
    print(f"{len(api)} API signatures")

def pack():
    p=json.loads((HERE/"package.json").read_text(encoding="utf-8"))
    version=p["version"]
    name=p["name"]
    publisher=p["publisher"]
    assets={
        "Microsoft.VisualStudio.Code.Manifest":"package.json",
        "Microsoft.VisualStudio.Services.Content.Details":"README.md",
        "Microsoft.VisualStudio.Services.Content.License":"LICENSE.txt",
        "Microsoft.VisualStudio.Services.Icons.Default":"media/logo.png"
    }
    references="".join(f'<Asset Type="{k}" Path="extension/{v}" Addressable="true"/>' for k,v in assets.items())
    manifest=f'''<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}"/>
    <DisplayName>{escape(p['displayName'])}</DisplayName>
    <Description xml:space="preserve">{escape(p['description'])}</Description>
    <Categories>{','.join(p['categories'])}</Categories>
    <Tags>SSRTOS,embedded,Rust,STM32,RTOS</Tags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{p['engines']['vscode']}"/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace"/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value=""/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value=""/>
      <Property Id="Microsoft.VisualStudio.Code.LocalizedLanguages" Value=""/>
    </Properties>
    <License>extension/LICENSE.txt</License><Icon>extension/media/logo.png</Icon>
  </Metadata>
  <Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
  <Dependencies/><Assets>{references}</Assets>
</PackageManifest>
'''
    types=dict(vsixmanifest="text/xml",json="application/json",txt="text/plain",css="text/css",
               js="application/javascript",png="image/png",html="text/html",md="text/markdown")
    mime=('<?xml version="1.0" encoding="utf-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'+
          "".join(f'<Default Extension="{key}" ContentType="{value}"/>' for key,value in types.items())+"</Types>\n")
    src=list(assets.values())+["out/extension.js","out/api.json","out/hardware.schema.json","out/system.schema.json","out/driver.schema.json",
        "out/web/studio.css","out/web/index.html","out/web/studio.js","snippets/ssrtos.json",
        "syntaxes/ssrtos.tmLanguage.json","language-configuration.json"]
    data={"[Content_Types].xml":mime.encode(),"extension.vsixmanifest":manifest.encode()}
    for filename in src:
        data["extension/"+filename]=(HERE/filename).read_bytes()
    dest=SDK/"dist"/f"{name}-{version}.vsix"
    dest.parent.mkdir(exist_ok=True)
    with ZipFile(dest,"w") as archive:
        for filename,body in sorted(data.items()):
            entry=ZipInfo(filename,date_time=(2025,1,1,0,0,0))
            entry.compress_type=ZIP_DEFLATED
            entry.external_attr=0o644<<16
            archive.writestr(entry,body)
    with ZipFile(dest) as check:
        assert check.testzip() is None and set(check.namelist())==set(data)
    print(dest,hashlib.sha256(dest.read_bytes()).hexdigest())

if __name__=="__main__":
    (HERE/"media").mkdir(exist_ok=True)
    shutil.copyfile(SDK/"tools/studio/out/logo.png",HERE/"media/logo.png")
    for file in ["hardware.schema.json","system.schema.json","driver.schema.json"]:
        shutil.copyfile(SDK/"sdk/schema"/file,OUT/file)
    (OUT/"web").mkdir(exist_ok=True)
    for file in ["studio.css","studio.js","index.html"]:
        shutil.copyfile(SDK/"tools/studio/out/web"/file,OUT/"web"/file)
    api_docs()
    pack()
