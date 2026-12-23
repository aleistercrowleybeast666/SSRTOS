"""Build a deterministic local VSIX with only the public, compiled assets."""
from pathlib import Path
from html import escape
import argparse
import hashlib
import json
import sdk_docs
import shutil
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[1]
OUT = HERE / "out"

def api_docs():
    api = sdk_docs.index()
    (OUT / "api.json").write_text(json.dumps(api, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8", newline="\n")
    print(f"{len(api)} API signatures")


def pack(output):
    p=json.loads((HERE/"package.json").read_text(encoding="utf-8"))
    original = (SDK / "LICENSE").read_bytes()
    helper = (SDK / "docs/licenses/esbuild-0.25.12/LICENSE").read_bytes()
    if p.get("license") != "MIT" or (HERE / "LICENSE.txt").read_bytes() != (
            original + b"\nThird-party notice for esbuild 0.25.12 generated bundle helpers\n\n" + helper):
        raise ValueError("Missing extension MIT or esbuild notice")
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
    dest=output/f"{name}-{version}.vsix"
    dest.parent.mkdir(parents=True,exist_ok=True)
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
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=SDK/"dist")
    pack(parser.parse_args().output)
