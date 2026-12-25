"""Compile generated polling control flow against simulated vendor headers."""
from pathlib import Path
import subprocess
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
SOURCE=ROOT/"tools/cli/src/vendor"


def main():
    with tempfile.TemporaryDirectory(prefix="ss-vendor-registers-")as temporary:
        path=Path(temporary)
        for mode,files in [("i2c",["i2c_v2"]),("spi",["spi_v3","spi"])]:
            unit="".join((SOURCE/(f+".c.in")).read_text("utf8")for f in files)
            code="".join(unit.replace("@HAL@",hal).replace("@TYPE@",mode.upper()+suffix)
                         .replace("@API@",api) for hal,suffix,api in
                         [("1","_HandleTypeDef","Hal"),("0","_TypeDef","Ll")])
            (path/("generated_"+mode+".inc")).write_text(code,"utf8")
            exe=path/(mode+".exe")
            subprocess.run(["gcc","-std=c11","-Werror","-Wshadow","-Wall","-I",ROOT/"sdk/c/include",
                            "-I",path,HERE/("vendor_"+mode+"_host.c"),"-o",exe],check=True,timeout=25)
            subprocess.run([exe],check=True,timeout=3)
            print("PASS",mode,"polling, control order, bounds and fault latch (host)")


if __name__=="__main__":
    main()
