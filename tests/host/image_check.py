"""Post-link rejection scenarios. Every write is confined to a private copy."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]

def execute(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout

def main():
    verifier = ROOT / "target/debug/ss-verify"
    source = ROOT / "examples/shell"
    with tempfile.TemporaryDirectory(prefix="ss-image-") as scratch:
        project = Path(scratch)
        for name in ("hardware.toml", "system.toml"):
            shutil.copyfile(source/name, project/name)
        out = project / ".ss/build"
        shutil.copytree(source/".ss/build", out)
        elf = out / "firmware.elf"
        original = elf.read_bytes()
        execute(verifier, project)

        def reject(message):
            p = subprocess.run([verifier, project], capture_output=True, text=True)
            if p.returncode != 4 or message not in p.stderr:
                raise AssertionError((message,p.returncode,p.stderr))

        for name, cause in [("firmware.bin","BIN differs"),("firmware.hex","HEX"),
                            ("app_1/app.bin","application binary")]:
            path = out/name
            before = path.read_bytes()
            path.write_bytes(before[:-8])
            reject(cause)
            path.write_bytes(before)
        toml = project/"system.toml"
        before = toml.read_text(encoding="utf-8")
        toml.write_text(before.replace("initial=2","initial=5"),encoding="utf-8")
        reject("stale configuration")
        toml.write_text(before,encoding="utf-8")
        labels = {}
        for line in execute("arm-none-eabi-nm",elf).splitlines():
            parts = line.split()
            if len(parts)==3:
                labels[parts[2]] = int(parts[0],16)
        for label, delta, reason in [
            ("ss_arch_vectors",4,"vector reset"),
            ("ss_table_CONTROL",0,"supervisor mask"),
            ("ss_table_THREADS",1,"thread table"),
            ("ss_table_GRANTS",4,"authority"),
            ("ss_table_JOBS",4,"budget"),
            ("ss_table_REGIONS",0,"MPU region"),
            ("ss_table_ROUTES",4,"routing table"),
            ("ss_kernel_thread_exit",2,"Thumb SVC"),
        ]:
            address = labels[label]+delta
            modified = bytearray(original)
            offset = struct.unpack_from("<I",original,28)[0]
            size,count = struct.unpack_from("<HH",original,42)
            for i in range(count):
                kind,src,virt,_,length = struct.unpack_from("<5I",original,offset+i*size)
                if kind==1 and virt<=address<virt+length:
                    modified[src+address-virt] ^= 1
                    break
            else:
                raise AssertionError(label)
            elf.write_bytes(modified)
            # Keep BIN and HEX consistent with the altered ELF. The independent
            # schema and ABI checks must catch the modified table itself.
            execute("arm-none-eabi-objcopy","-O","binary",elf,out/"firmware.bin")
            execute("arm-none-eabi-objcopy","-O","ihex",elf,out/"firmware.hex")
            reject(reason)
        print("PASS SSRTOS standalone image check, original plus 12 rejections")

if __name__=="__main__":
    main()
