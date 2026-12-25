"""Use two private local SDK snapshots in isolated folders. Never enumerate probes.
This tests checkout development and installed workflows, not vendor distribution rights.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
import sdk_bundle as bundle


def need(value,reason):
    if not value:
        raise ValueError(reason)


def hashfile(file):
    return sha256(file.read_bytes()).hexdigest()


def environment(base):
    env=dict(os.environ)
    for key in ("SSRTOS_SDK","SSRTOS_CLI","SSRTOS_PROJECT_MODE","PYTHONPATH","NODE_PATH"):
        env.pop(key,None)
    env.update(SSRTOS_HOME=str(base/"用户目录 Apps"),CARGO_HOME=str(base/"空 Cargo 缓存"),
               CARGO_NET_OFFLINE="true",RUSTUP_AUTO_INSTALL="0")
    env["PATH"]=os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if not Path(p).is_relative_to(ROOT))
    return env


def call(cli,env,*args,cwd=None,reject=None):
    run=subprocess.run([cli,*args,"--json"],cwd=cwd or cli.parent,env=env,capture_output=True,timeout=420)
    if not run.stdout:
        raise RuntimeError((args[0],run.returncode,run.stderr.decode("utf8","replace")[-560:]))
    result=json.loads(run.stdout)
    if reject:
        need(not result["ok"] and run.returncode and reject in str(result),(args[0],reject,str(result)[:480]))
        return
    need(run.returncode==0 and result["ok"],(args[0],str(result)[:940]))
    return result["data"]


def make_kit(path,origin):
    if origin.is_file():
        bundle.development(path,origin.resolve())
    else:
        info=json.loads((origin/bundle.MANIFEST).read_bytes())
        for key in [*info["files"],bundle.MANIFEST]:
            dest=path/key
            dest.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(origin/key,dest)
    return path/"dist/ss.exe"


def another(kit,destination):
    # The revision is a test fixture. It deliberately carries a local label
    # and preserves the SDK executable bytes.
    shutil.copytree(kit,destination)
    changed="driver/src/lib.rs"
    path=destination/changed
    path.write_bytes(path.read_bytes()+b"\n// simulated next SDK revision\n")
    meta=destination/bundle.MANIFEST
    data=json.loads(meta.read_bytes())
    data["files"][changed]=hashfile(path)
    data["release"]="integration-test-update"
    data["origin"]="fixture"
    meta.write_bytes((json.dumps(data,sort_keys=True,separators=(",",":"))+"\n").encode())
    return changed,hashfile(meta)


def project(base,host,env,template):
    entry=base/"项目 示例"/template
    options=["new",entry,template,"--mcu","STM32F407VET6"]
    plan=call(host,env,*options,"--preview")
    need(not entry.exists() and plan["sdk"]["layout"]=="embedded","default layout or preview")
    call(host,env,*options,"--review",plan["review"])
    need((entry/"ss.cmd").is_file() and (entry/".gitignore").is_file(),"missing launcher")
    sdk=entry/"ssrtos"
    pin=json.loads((entry/"ssrtos.lock").read_bytes())
    need(pin["snapshot"]==hashfile(sdk/bundle.MANIFEST) and pin["layout"]=="embedded","snapshot")
    for name in ("LICENSE","THIRD_PARTY.md","Cargo.lock","docs/dependencies.json"):
        need(hashfile(sdk/name)==hashfile(host.parents[1]/name),name)
    need(not (entry/"LICENSE").exists(),"do not set the application's license")
    for f in (entry/"ssrtos.lock",entry/"ss.cmd",sdk/bundle.MANIFEST):
        need(str(ROOT).encode() not in f.read_bytes() and str(base).encode() not in f.read_bytes(),"nonportable path")
    return entry


def git_copy(base,project,env):
    copy=base/"Git 迁移"
    copy.mkdir()
    def git(*args):
        return subprocess.check_output(["git","-c","core.autocrlf=true","-c","core.safecrlf=false",*args],
            cwd=project,env=env,stderr=subprocess.PIPE,timeout=120)
    git("init","--quiet")
    git("add","-A")
    git("checkout-index","-a","--prefix="+copy.as_posix()+"/")
    need(call(copy/"ss.cmd",env,"sdk","status",cwd=copy)["status"]=="MATCH","Git SDK normalization")
    need(not (copy/".ss/sdk-history").exists(),"private history leaked into project commit")
    return copy


def rotation(base,host,env,project,second):
    run=lambda *args,**kw:call(host,env,*args,**kw)
    name,second_id=another(host.parents[1],second)
    owner=project/"blink.c"
    owner.write_bytes(owner.read_bytes()+b"\n/* local user application */\n")
    before=hashfile(owner)
    first_id=hashfile(project/"ssrtos"/bundle.MANIFEST)
    generator=project/"ssrtos/platform/stm32/vendor.toml"
    previous=generator.read_bytes()
    generator.write_bytes(previous+b"\n# fixture\n")
    run("generate",project,reject="SS646")
    generator.write_bytes(previous)
    run("sdk","register",second)
    need(len(run("sdk","list")["registered"])==2,"registered revision")
    unrelated=project/"cubemx/Core/Src/main.c"
    unrelated.parent.mkdir(parents=True)
    unrelated.write_text("#error CubeMX reference cannot be compiled\n","utf8")
    switch=["sdk","upgrade",project,"--from",second]
    old=run(*switch)
    need(old["can_apply"] and old["comparison"]["changed_files"]==[name],"revision delta")
    edited=project/"ssrtos"/name
    saved=edited.read_bytes()
    edited.write_bytes(saved+b"\n// local changes\n")
    local=hashfile(edited)
    run(*switch,"--apply","--review",old["review"],reject="SS617")
    refuse=run(*switch)
    need(not refuse["can_apply"] and name in refuse["modified"],"dirty policy")
    run(*switch,"--apply","--review",refuse["review"],reject="SS643")
    need(hashfile(edited)==local,"lost local edit")
    edited.write_bytes(saved)
    extra=edited.with_name("extra.rs")
    extra.write_text("// added by user\n","utf8")
    need(not run(*switch)["can_apply"],"untracked file must not disappear")
    extra.unlink()
    res=run(*switch,"--apply","--review",old["review"])
    current=run("sdk","status",project)
    need(res["applied"] and current["pin"]["snapshot"]==second_id and len(current["rollback"])==1,"rotation")
    need(hashfile(edited)==hashfile(second/name) and hashfile(owner)==before,"app preservation")
    back=["sdk","rollback",project,"--entry",res["saved_entry"]]
    preview=run(*back)
    run(*back,"--apply","--review",preview["review"])
    restored=run("sdk","status",project)
    need(restored["pin"]["snapshot"]==first_id and restored["status"]=="MATCH" and edited.read_bytes()==saved and
         hashfile(owner)==before and unrelated.exists(),"rollback lost inputs")
    shared=base/"共享 SDK"/"demo"
    run("new",shared,"minimal","--shared-sdk")
    need(not (shared/"ssrtos").exists() and run("sdk","status",shared)["layout"]=="shared","shared mode")
    upgrade=["sdk","upgrade",shared,"--from",second]
    proposal=run(*upgrade)
    run(*upgrade,"--apply","--review",proposal["review"])
    need(run("sdk","status",shared)["pin"]["snapshot"]==second_id,"shared pin")
    run("generate",shared)
    run("sdk","remove",second_id)
    need((second/name).exists(),"remove must only forget reference")
    run("generate",shared,reject="SS642")
    run("sdk","register",second)
    proposal=run("sdk","rollback",shared)
    run("sdk","rollback",shared,"--apply","--review",proposal["review"])
    run("generate",shared)
    print("PASS installed and embedded locks, edit retention, stale plan, shared upgrade, rollback and missing registration",flush=True)
    return dict(embedded="PASS",shared="PASS",rollback="PASS",update="private fixture",edits_preserved=True)

def offline(base,env,project,protected):
    launcher=project/"ss.cmd"
    run=lambda *args,**kw:call(launcher,env,*args,cwd=project,**kw)
    status=run("sdk","status")
    need(status["status"]=="MATCH" and status["compatible_cli"],"SDK match")
    run("generate")
    b=run("build")
    v=run("verify")
    need(v["verification"]["status"]=="PASS" and v["verification"]["scope"]=="artifact","verification")
    evidence=project/".ss/build"
    commands=(evidence/"commands.json").read_text("utf8").replace("\\\\","/")
    root=str(ROOT).replace("\\","/")
    need(root not in commands and "ssrtos" in commands and "旧的安装" not in commands,"original checkout in commands")
    check=json.loads((evidence/"evidence.json").read_bytes())
    selected=set(check["inputs"]["project"])
    need("ssrtos.lock" in selected and not any(k.startswith("ssrtos/") for k in selected),"embedded sdk captured as application")
    need("kernel/src/lib.rs" in check["inputs"]["sdk"] and "project-sdk.json" in check["inputs"]["sdk"],"missing SDK inputs")
    if protected:
        driver=project/"ssrtos/driver/src/lib.rs"
        original=driver.read_bytes()
        driver.write_bytes(original+b"\n// deliberate local trusted-source edit\n")
        change=run("sdk","status")
        need(change["status"]=="MODIFIED" and change["changes"]==["driver/src/lib.rs"],"source change undetected")
        run("verify",reject="SS454")
        need(run("assess")["protected_evidence"]["status"]!="PASS","stale evidence reused")
        delta=run("impact")
        need(delta["review"]=="full" and "driver/src/lib.rs" in delta["changed_sdk_inputs"],"impact missing")
        run("build")
        need(run("verify")["verification"]["status"]=="PASS" and
             run("sdk","status")["status"]=="MODIFIED","custom binary verification")
        driver.write_bytes(original)
        run("verify",reject="SS454")
    else:
        sim=run("test")
        need(sim["simulation"] and run("verify","--simulation")["verification"]["status"]=="PASS","proxy")
        run("flash")
        oldpath=project/"ssrtos"
        offline_path=project/"sdk-absent"
        oldpath.rename(offline_path)
        call(offline_path/"dist/ss.exe",env,"build",project,cwd=project,reject="SS641")
        offline_path.rename(oldpath)
    print("PASS relocated project",v["mode"],b["flash_programmed"],b["ram_reserved"],flush=True)
    return dict(mode=v["mode"],flash=b["flash_programmed"],ram=b["ram_reserved"],elf=v["elf_sha256"],
        binary=v["bin_sha256"],checked=v["verification"]["status"],theorems=v["lean_theorems"],
        qemu="not repeated" if protected else "PASS",impact_reverification="PASS" if protected else "not requested",
        flash_action="dry plan only" if not protected else "not requested",hardware="UNKNOWN")


def libraries(env,project):
    sdk=project/"ssrtos"
    def cargo(*params):
        result=subprocess.run(["cargo",*params],capture_output=True,timeout=360,env=env,cwd=sdk)
        need(not result.returncode,result.stderr.decode("utf8","replace")[-800:])
        return result.stdout
    data=json.loads(cargo("metadata","--format-version","1","--frozen","--all-features"))
    libraries=[p for p in data["packages"] if p["source"]]
    need(libraries and all(Path(p["manifest_path"]).is_relative_to(env["CARGO_HOME"]) for p in libraries),"fresh local registry")
    cargo("build","--release","--frozen","--manifest-path","service/extensions/Cargo.toml","--all-features",
          "--target=thumbv7em-none-eabihf","--target-dir=../.ss/extension-check")
    print("PASS empty-cache offline cargo metadata and all ARM extension modules",len(libraries),"locked packages",flush=True)
    return dict(frozen=True,packages=len(libraries),target="thumbv7em-none-eabihf",extensions="all")


def check(base,origin,quick):
    env=environment(base)
    kit=base/"旧的安装"
    host=make_kit(kit,origin)
    initial=hashfile(kit/bundle.MANIFEST)
    data=dict(schema=1,cli=hashfile(host),snapshot=initial,
              scope="isolated project snapshot, no board or public release")
    first=project(base,host,env,"minimal")
    data["versions"]=rotation(base,host,env,first,base/"第二份 安装")
    if quick:
        return data
    protected=project(base,host,env,"protected_app")
    relocated=base/"复刻 目录"
    (base/"项目 示例").rename(relocated)
    kit.rename(base/"原安装已移走")
    (base/"第二份 安装").rename(base/"另一份已移走")
    need(not first.exists() and not host.exists(),"did not detach SDK")
    first,protected=relocated/first.name,relocated/protected.name
    first=git_copy(base,first,env)
    data["git_copy"]="PASS"
    data["standard"]=offline(base,env,first,False)
    data["dependencies"]=libraries(env,first)
    data["protected"]=offline(base,env,protected,True)
    return data


if __name__=="__main__":
    parser=argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--input",type=Path,default=ROOT/"target/release/ss.exe")
    parser.add_argument("--out",type=Path)
    parser.add_argument("--quick",action="store_true")
    options=parser.parse_args()
    if options.out:
        need(not options.quick and not options.out.exists(),"choose an unused file for complete evidence")
    with tempfile.TemporaryDirectory(prefix="ss-sdk-") as tmp:
        evidence=check(Path(tmp),options.input.resolve(strict=True),options.quick)
    if options.out:
        with options.out.open("x",encoding="utf8",newline="\n") as handle:
            json.dump(evidence,handle,sort_keys=True,indent=2)
            handle.write("\n")
